"""Sesión de trabajo: pipeline por etapas con caché.

Cada etapa se cachea por la tupla de parámetros que la afectan. Mover un deslizador recalcula solo
desde la etapa afectada. La vista previa trabaja sobre una copia reducida (lado mayor ≈ 1600 px);
calibrar y exportar usa la resolución completa.

Todas las coordenadas que entran o salen de la sesión (clics, overlays) están en píxeles de la
imagen COMPLETA (centro de píxel en enteros).
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass, field, replace

import cv2
import numpy as np
from scipy.spatial import cKDTree

from . import curves, segment, topology
from .calib import core as calcore
from .geometry import FinalPiece, GeomParams, InsertedHole, build_piece, literal_piece
from .imaging import LoadedImage
from .normalize import normalize
from .segment import Bridge

PREVIEW_LONG = 1300


@dataclass
class Params:
    sensitivity: float = 0.5
    ignore_color: bool = False
    gap_factor: float = 8.0
    min_piece_mm: float = 2.0
    smoothing_mm: float = 0.15
    mode: str = "replica"
    literal_edge: str = "eje"
    wall_mm: float = 2.0
    holgura_mm: float = 0.0
    join: str = "mitre"
    bias_enabled: bool = False
    corner_angle_deg: float = 30.0
    sharpen_corners: bool = True
    bezier_tol_mm: float = 0.05
    output: str = "bezier"
    snap_enabled: bool = False
    snap_tol_mm: float = 0.08
    ref_size_mm: float = 20.0
    square_convention: str = "eje"  # eje | interior | exterior
    paper_size: str = "auto"  # auto | carta | a4 | a3 | personalizado
    paper_custom_mm: tuple = (0.0, 0.0)
    dxf_style: str = "polilinea"
    straighten: str = "auto"  # auto (giro mínimo) | horizontal (lado largo horizontal) | no


class LRU:
    def __init__(self, n=4):
        self.n = n
        self.d = OrderedDict()

    def get(self, k):
        if k in self.d:
            self.d.move_to_end(k)
            return self.d[k]
        return None

    def put(self, k, v):
        self.d[k] = v
        self.d.move_to_end(k)
        while len(self.d) > self.n:
            self.d.popitem(last=False)
        return v

    def clear(self):
        self.d.clear()


class _ZoneTest:
    """Prueba punto-en-polígono para la zona de trabajo (px completos)."""

    def __init__(self, poly: np.ndarray):
        self.poly = np.asarray(poly, np.float32).reshape(-1, 1, 2)

    def contains_points(self, pts: np.ndarray) -> np.ndarray:
        return np.array([cv2.pointPolygonTest(self.poly, (float(x), float(y)), False) >= 0 for x, y in pts], bool)


def _drop_border_ink(ink: np.ndarray) -> np.ndarray:
    """Quita la tinta grande que toca el borde de la imagen (mesa, sombra, borde del papel): una pieza
    debe estar completa dentro de la foto."""
    h, w = ink.shape
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    if n <= 1:
        return ink
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    big = [int(k) for k in edge if k and (st[k, 2] > 0.3 * w or st[k, 3] > 0.3 * h)]
    if not big:
        return ink
    drop = np.zeros(n, bool)
    drop[big] = True
    return ink & ~drop[lab]


def grain_sigma_for(width_px: float) -> float:
    """Sigma del suavizado anti-grano para un trazo de `width_px` px: ~15 % del grosor, entre 0.6 y 3 px.
    Con un trazo bien resuelto (≥ 4 px) el suavizado casi no cambia su ancho a media altura, pero cierra
    los poros del grano que lo atraviesan."""
    return float(np.clip(0.15 * width_px, 0.6, 3.0))


def to_full(pts, s: float) -> np.ndarray:
    return (np.asarray(pts, float) + 0.5) / s - 0.5


def to_res(pts, s: float) -> np.ndarray:
    return (np.asarray(pts, float) + 0.5) * s - 0.5


@dataclass
class PieceResult:
    final: FinalPiece
    contact_px: list[np.ndarray]  # anillos de contacto (completa, px)
    loop: topology.Loop
    rebuilt_px: list[np.ndarray] = field(default_factory=list)  # tramos reconstruidos (huecos del lápiz)


@dataclass
class Result:
    res: str
    topo: topology.Topology
    gaps: segment.GapResult
    pieces: list[PieceResult]
    timings: dict
    warnings: list[str] = field(default_factory=list)
    open_groups: list[dict] = field(default_factory=list)


class Session:
    def __init__(self, img: LoadedImage, sid: str = ""):
        self.id = sid
        self.img = img
        self.lock = threading.RLock()
        h, w = img.gray.shape
        self.full_shape = (h, w)
        f = min(1.0, PREVIEW_LONG / max(h, w))
        self.f = f
        if f < 1.0:
            size = (max(1, int(round(w * f))), max(1, int(round(h * f))))
            self.prev_gray = cv2.resize(img.gray, size, interpolation=cv2.INTER_AREA)
            self.prev_rgb = cv2.resize(img.rgb, size, interpolation=cv2.INTER_AREA)
            # el factor real puede diferir ligeramente por el redondeo del tamaño
            self.f = size[0] / w
        else:
            self.prev_gray, self.prev_rgb = img.gray, img.rgb
        self.params = Params()
        self.overrides: list[tuple[float, float, str]] = []
        self.manual_bridges: list[Bridge] = []
        self.inserted: list[InsertedHole] = []
        self._hole_seq = 0
        self.calib: calcore.Calibration | None = None
        self.calib_log: list[dict] = []
        self.calib_locked = False  # True cuando el usuario eligió un nivel manual
        self.l2_candidate: dict | None = None
        self.markers: dict | None = None
        self.paper: dict | None = None
        self.square: dict | None = None
        from . import profile as _prof

        prof = _prof.load()
        self.bias_profile_mm: float = float(prof.get("sesgo_mm", 0.0))
        self._c = {k: LRU(3) for k in ("norm", "ink", "width", "gaps", "topo", "pieces")}
        self.params = replace(self.params, bias_enabled=bool(prof.get("activo", False)))
        self._w_hint: float | None = None
        self._paper_quad = "pendiente"
        self.square_ref = None
        self.square_stroke = None
        self.square_candidates: list[dict] = []
        self.last_result: Result | None = None

    # ------------------------------------------------------------------ resoluciones
    def scale(self, res: str) -> float:
        return 1.0 if res == "full" else self.f

    def gray(self, res: str) -> np.ndarray:
        return self.img.gray if res == "full" else self.prev_gray

    def rgb(self, res: str) -> np.ndarray:
        return self.img.rgb if res == "full" else self.prev_rgb

    # ------------------------------------------------------------------ etapas
    def w_hint_prev(self) -> float:
        """Grosor aproximado (px de vista previa) de una pasada de sondeo con parámetros por defecto."""
        if self._w_hint is None:
            n0 = normalize(self.prev_gray, self.prev_rgb)
            low, high = segment.thresholds(0.5)
            ink = segment.hysteresis(n0.Dn, low, high)
            ink = segment.remove_small(ink, 12)
            self._w_hint = segment.stroke_width(ink).median_px
        return self._w_hint

    def norm(self, res: str):
        key = (res, self.params.ignore_color)
        v = self._c["norm"].get(key)
        if v is None:
            s = self.scale(res)
            hint = self.w_hint_prev() / self.f * s
            v = self._c["norm"].put(key, normalize(self.gray(res), self.rgb(res), stroke_px=hint, ignore_color=self.params.ignore_color))
        return v

    def ink(self, res: str) -> np.ndarray:
        sg = self.grain_sigma(res)
        key = (res, self.params.ignore_color, round(self.params.sensitivity, 4), round(sg, 3))
        v = self._c["ink"].get(key)
        if v is None:
            nm = self.norm(res)
            low, high = segment.thresholds(self.params.sensitivity)
            Dn = nm.Dn
            if sg > 0:
                # A resolución completa el grafito se ve granulado: el trazo queda lleno de poros que
                # conectan el interior de la pieza con el papel y el lazo "se fuga". La vista previa no lo
                # sufre porque la reducción promedia el grano; aquí se hace lo mismo con un suavizado
                # proporcional al grosor del trazo. Solo afecta a QUÉ es tinta (la topología): el borde de
                # contacto se sigue ubicando con el Dn original en curves.refine_edge.
                Dn = cv2.GaussianBlur(Dn, (0, 0), sg)
            ink = segment.hysteresis(Dn, low, high)
            s = self.scale(res)
            w = self.w_hint_prev() / self.f * s
            ink = segment.remove_small(ink, max(6.0, 1.5 * w * w))
            v = self._c["ink"].put(key, ink)
        return v

    def grain_sigma(self, res: str) -> float:
        """Suavizado (px) contra el grano del grafito al segmentar. 0 en la vista previa (la reducción
        INTER_AREA ya promedia el grano) y cuando la vista previa es la imagen completa."""
        if res != "full" or self.f >= 0.95:
            return 0.0
        return grain_sigma_for(self.width().median_px)

    def width(self) -> segment.StrokeWidth:
        """Grosor del trazo en px de la imagen completa. Si la vista previa está muy reducida (trazos de
        1-2 px, mal medibles), se mide a resolución completa en recortes alrededor del trazo."""
        # El grosor se mide una vez (sensibilidad por defecto): no depende del deslizador y así mover la
        # sensibilidad no paga la medición a resolución completa.
        zkey = id(self.calib) if self.calib is not None and self.calib.work_zone_px is not None else 0
        key = (self.params.ignore_color, zkey)
        v = self._c["width"].get(key)
        if v is not None:
            return v
        sens = self.params.sensitivity
        self.params = replace(self.params, sensitivity=0.5)
        try:
            ink_p = _drop_border_ink(self.zoned_ink("preview"))
        finally:
            self.params = replace(self.params, sensitivity=sens)
        sw = segment.stroke_width(ink_p)
        k = 1.0 / self.f
        v = segment.StrokeWidth(sw.median_px * k, sw.p25_px * k, sw.p75_px * k, sw.p95_px * k, sw.n)
        if sw.median_px < 5.0 and self.f < 0.95:
            vf = self._width_full_crops(ink_p)
            if vf is not None:
                v = vf
        return self._c["width"].put(key, v)

    def _width_full_crops(self, ink_p: np.ndarray, n_crops: int = 10, R: int = 120):
        """Mide el grosor a resolución completa en recortes centrados en trazos largos y delgados
        (no en marcadores, texto ni manchas)."""
        from skimage.morphology import skeletonize

        n, lab, st, _ = cv2.connectedComponentsWithStats(ink_p.astype(np.uint8), connectivity=8)
        if n <= 1:
            return None
        sk = skeletonize(ink_p)
        sklen = np.bincount(lab[sk], minlength=n)
        area = st[:, cv2.CC_STAT_AREA]
        good = (sklen >= 40) & (area <= 4.0 * np.maximum(sklen, 1))
        good[0] = False
        ys, xs = np.nonzero(sk & good[lab])
        if ys.size < 20:
            return None
        rng = np.random.default_rng(0)
        order = rng.permutation(ys.size)
        H, W = self.full_shape
        low, high = segment.thresholds(0.5)
        vals, used = [], []
        for i in order:
            cx, cy = to_full([(xs[i], ys[i])], self.f)[0]
            if any(abs(cx - u[0]) < 2 * R and abs(cy - u[1]) < 2 * R for u in used):
                continue
            used.append((cx, cy))
            x0, y0 = int(max(0, cx - R)), int(max(0, cy - R))
            crop = self.img.gray[y0:min(H, y0 + 2 * R), x0:min(W, x0 + 2 * R)]
            if crop.size < 1000:
                continue
            nm = normalize(crop, None)
            lx, ly = cx - x0, cy - y0
            # El grano del grafito llena el trazo de poros y el grosor medido sale a la mitad. Se mide
            # con el mismo suavizado anti-grano que usará la segmentación, ajustado en dos pasadas.
            vv = None
            sg = 1.0
            for _ in range(2):
                vv = self._crop_width_samples(cv2.GaussianBlur(nm.Dn, (0, 0), sg), low, high, lx, ly, skeletonize)
                if vv is None or vv.size < 10:
                    break
                sg = grain_sigma_for(float(np.median(np.maximum(2.0 * vv - 1.0, 1.0))))
            if vv is None:
                continue
            vals.append(vv)
            if len(used) >= n_crops:
                break
        if not vals:
            return None
        allv = np.concatenate(vals)
        if allv.size < 30:
            return None
        w = np.maximum(2.0 * allv - 1.0, 1.0)
        p25, med, p75, p95 = np.percentile(w, [25, 50, 75, 95])
        return segment.StrokeWidth(float(max(med, 1.0)), float(max(p25, 1.0)), float(max(p75, 1.0)), float(max(p95, 1.0)), int(w.size))

    @staticmethod
    def _crop_width_samples(Dn, low, high, lx, ly, skeletonize):
        """Distancias al borde sobre el esqueleto del trazo más cercano a (lx, ly) en un recorte."""
        ink = segment.hysteresis(Dn, low, high)
        nn, lb = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
        yy, xx = np.nonzero(ink)
        if yy.size == 0:
            return None
        k = int(np.argmin((xx - lx) ** 2 + (yy - ly) ** 2))
        if (xx[k] - lx) ** 2 + (yy[k] - ly) ** 2 > 100:
            return None
        comp = lb == lb[yy[k], xx[k]]
        # poros cerrados dentro del trazo (grano del grafito): se rellenan para no medir la mitad del grosor
        holes = (~comp).astype(np.uint8)
        nh, lh, sth, _ = cv2.connectedComponentsWithStats(holes, connectivity=4)
        if nh > 1:
            h_, w_ = comp.shape
            edge = np.unique(np.concatenate([lh[0], lh[-1], lh[:, 0], lh[:, -1]]))
            small = sth[:, cv2.CC_STAT_AREA] < 0.01 * h_ * w_
            small[edge] = False
            small[0] = False
            comp = comp | small[lh]
        skc = skeletonize(comp)
        skc[:4, :] = skc[-4:, :] = False
        skc[:, :4] = skc[:, -4:] = False
        dt = cv2.distanceTransform(comp.astype(np.uint8), cv2.DIST_L2, 5)
        vv = dt[skc]
        return vv[vv >= 0.5]

    def _bridges_key(self):
        return tuple((round(b.p1[0], 1), round(b.p1[1], 1), round(b.p2[0], 1), round(b.p2[1], 1)) for b in self.manual_bridges)

    def zoned_ink(self, res: str) -> np.ndarray:
        ink = self.ink(res)
        zm = self.zone_mask(res)
        if zm is not None:
            ink = ink & zm
        return ink

    def gaps(self, res: str) -> segment.GapResult:
        key = (res, self.params.ignore_color, round(self.params.sensitivity, 4), self.params.gap_factor, self._bridges_key(),
               id(self.calib) if self.calib is not None and self.calib.work_zone_px is not None else 0)
        v = self._c["gaps"].get(key)
        if v is not None:
            return v
        wfull = self.width().median_px
        if res == "preview":
            s = self.f
            manual = [Bridge(tuple(to_res([b.p1], s)[0]), tuple(to_res([b.p2], s)[0]), "manual") for b in self.manual_bridges]
            v = segment.close_gaps(self.zoned_ink("preview"), wfull * s, self.params.gap_factor * wfull * s, manual)
        else:
            gp = self.gaps("preview")
            auto = [b for b in gp.bridges if b.kind != "manual"]
            # puentes de la vista previa llevados a la resolución completa + manuales (ya en completa)
            ink = segment.draw_bridges(self.zoned_ink("full"), auto, 1.0 / self.f, wfull)
            ink = segment.draw_bridges(ink, self.manual_bridges, 1.0, wfull)
            v = segment.GapResult(ink=ink, bridges=[Bridge(tuple(to_full([b.p1], self.f)[0]), tuple(to_full([b.p2], self.f)[0]), b.kind, b.width / self.f) for b in auto] + list(self.manual_bridges),
                                  open_ends=[(*to_full([e[:2]], self.f)[0], e[2]) for e in gp.open_ends], skeleton=None,
                                  comp_diag={c: d / self.f for c, d in gp.comp_diag.items()}, open_dirs=list(gp.open_dirs))
        return self._c["gaps"].put(key, v)

    def paper_quad(self) -> np.ndarray | None:
        """Contorno de la hoja si se ve completa sobre un fondo más oscuro (px completos)."""
        if isinstance(self._paper_quad, str):
            from .calib import paper

            q = paper.detect_quad(self.img.gray)
            if q is not None:
                rq, _ = paper.refine_quad(self.img.gray, q)
                q = rq if rq is not None else q
            self._paper_quad = q
        return self._paper_quad

    def zone_mask(self, res: str) -> np.ndarray | None:
        """Zona donde pueden estar las piezas: la zona de trabajo de la plantilla (más 3 mm de margen) o
        la hoja detectada (sin su borde). Fuera de ella la tinta no cuenta: así ni los marcadores, ni la
        regla impresa, ni el borde del papel contra la mesa se confunden con piezas."""
        s = self.scale(res)
        h, w = self.gray(res).shape
        poly, margin = None, 0.0
        if self.calib is not None and self.calib.work_zone_px is not None:
            poly = self.calib.work_zone_px
            # plantilla: se tolera calcar hasta 3 mm fuera del recuadro; hoja: ya viene recortada del borde
            margin = 3.0 / max(self.calib.mm_per_px(), 1e-9) if self.calib.level == "marcadores" else 0.0
        else:
            q = self.paper_quad()
            if q is not None:
                c = q.mean(0)
                poly = c + (q - c) * 0.985
        if poly is None:
            return None
        m = np.zeros((h, w), np.uint8)
        pr = to_res(poly, s)
        cv2.fillPoly(m, [np.round(pr * 16).astype(np.int32)], 1, lineType=cv2.LINE_8, shift=4)
        if margin > 0:
            r = int(round(margin * s))
            if r > 0:
                m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        return m.astype(bool)

    def mm_per_px_full(self) -> float | None:
        return self.calib.mm_per_px() if self.calib else None

    def topo(self, res: str) -> topology.Topology:
        cal_key = id(self.calib) if self.calib else 0
        key = (res, self.params.ignore_color, round(self.params.sensitivity, 4), self.params.gap_factor,
               self._bridges_key(), self.params.min_piece_mm, cal_key, tuple(self.overrides))
        v = self._c["topo"].get(key)
        if v is not None:
            return v
        s = self.scale(res)
        w = self.width().median_px * s
        min_d = None
        mpp = self.mm_per_px_full()
        if mpp:
            min_d = max(6.0 * w, self.params.min_piece_mm / mpp * s)
        ink = _drop_border_ink(self.gaps(res).ink)
        fill = None
        if res == "full" and self.f < 1.0:
            ink, fill = self._preview_barrier(ink)
        t = topology.build(ink, w, min_d)
        if res == "full" and self.f < 1.0:
            fixed = self._repair_full_gaps(t, ink, w, min_d)
            if fixed is not None:
                ink, t = fixed
        t.ink = ink
        t.pore_fill = fill
        self._apply_exclusions(t, s)
        topology.apply_overrides(t, [(*to_res([(x, y)], s)[0], r) for x, y, r in self.overrides])
        return self._c["topo"].put(key, t)

    def _preview_barrier(self, ink_full: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        """Lo que el usuario ve en la vista previa es lo que se exporta. A resolución completa el grafito
        puede verse poroso (escaneos de 600+ dpi) y un poro que atraviesa el trazo une el interior de la
        pieza con el papel: el lazo "se fuga" y la pieza desaparece del resultado final.

        1. Alrededor de los trazos de cada lazo útil de la vista previa (pieza, agujero, cuadro, también
           los marcados a mano) se hace un cierre morfológico pequeño (≈ medio píxel de la vista previa).
           Rellena poros y cortes de 1-2 px sin mover los bordes del trazo. Ese relleno cuenta como trazo
           (no como "reconstruido").
        2. Si aun así algún lazo se fuga, solo para ese trazo se dibuja su EJE (esqueleto de la vista
           previa) como línea de 1 px, únicamente donde hay trazo cerca. Eso sí cuenta como reconstruido.

        Devuelve (tinta, máscara del relleno del paso 1)."""
        from skimage.morphology import skeletonize

        tp = self.topo("preview")
        useful = [lp for lp in tp.loops
                  if lp.role in (topology.ROLE_PIECE, topology.ROLE_HOLE, topology.ROLE_CALIB) and lp.ring > 0]
        if not useful:
            return ink_full, None
        H, W = ink_full.shape
        rings = sorted({lp.ring for lp in useful})
        lut = np.zeros(int(tp.ink_labels.max()) + 1, bool)
        lut[rings] = True
        ring_mask = lut[tp.ink_labels]
        if tp.ink is not None:
            ring_mask &= tp.ink
        # 1. cierre local
        rc = int(np.ceil(0.5 / self.f)) + 1
        zone = cv2.resize(ring_mask.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
        kz = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rc + 1, 2 * rc + 1))
        ys, xs = np.nonzero(ring_mask)
        X0 = int(max(0, xs.min() / self.f - 3 * rc)); X1 = int(min(W, (xs.max() + 1) / self.f + 3 * rc))
        Y0 = int(max(0, ys.min() / self.f - 3 * rc)); Y1 = int(min(H, (ys.max() + 1) / self.f + 3 * rc))
        sub = ink_full[Y0:Y1, X0:X1].astype(np.uint8)
        zsub = cv2.dilate(zone[Y0:Y1, X0:X1], kz).astype(bool)
        closed = cv2.morphologyEx(sub, cv2.MORPH_CLOSE, kz).astype(bool)
        fill = np.zeros((H, W), bool)
        fill[Y0:Y1, X0:X1] = closed & ~sub.astype(bool) & zsub
        out = ink_full | fill

        # 2. ¿algún lazo se sigue fugando al fondo?
        _, lab = cv2.connectedComponents((~out).astype(np.uint8), connectivity=4)
        bg = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])).tolist())
        leaking = set()
        for lp in useful:
            rx, ry = to_full([lp.ref], self.f)[0]
            xi, yi = int(np.clip(round(rx), 0, W - 1)), int(np.clip(round(ry), 0, H - 1))
            if out[yi, xi] or int(lab[yi, xi]) in bg:
                leaking.add(lp.ring)
        if not leaking:
            return out, fill
        lut2 = np.zeros_like(lut)
        lut2[sorted(leaking)] = True
        sk = skeletonize(lut2[tp.ink_labels] & ring_mask)
        ys, xs = np.nonzero(sk)
        on = set(zip(ys.tolist(), xs.tolist()))
        segs = [((x, y), (x + dx, y + dy)) for y, x in on for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1))
                if (y + dy, x + dx) in on]
        if not segs:
            return out, fill
        barrier = np.zeros((H, W), np.uint8)
        SH = 3
        P = to_full(np.array(segs, float).reshape(-1, 2), self.f).reshape(-1, 2, 2)
        cv2.polylines(barrier, list(np.round(P * (1 << SH)).astype(np.int32)), False, 1, 1, cv2.LINE_8, shift=SH)
        near = max(3, int(np.ceil(0.6 / self.f)))
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * near + 1, 2 * near + 1))
        allowed = cv2.dilate(out[Y0:Y1, X0:X1].astype(np.uint8), k).astype(bool)
        out[Y0:Y1, X0:X1] |= barrier[Y0:Y1, X0:X1].astype(bool) & allowed
        return out, fill

    def _repair_full_gaps(self, t_full, ink_full, w, min_d):
        """Un hueco de 1-2 px puede desaparecer al reducir la imagen: la vista previa ve el lazo cerrado
        pero a resolución completa queda abierto. Se cierra localmente (recorte alrededor del lazo de la
        vista previa) con el mismo criterio de unión de extremos."""
        tp = self.topo("preview")
        repaired = False
        ink = ink_full.copy()
        H, W = ink.shape
        for lp in tp.loops:
            if lp.role not in (topology.ROLE_PIECE, topology.ROLE_HOLE, topology.ROLE_CALIB):
                continue
            ref = to_full([lp.ref], self.f)[0]
            lab = int(t_full.nonink_labels[int(round(ref[1])), int(round(ref[0]))])
            area_prev = lp.area_px / self.f ** 2
            if lab in t_full.by_label and t_full.by_label[lab].area_px < 3.0 * area_prev:
                continue  # el lazo existe también a resolución completa
            x0, y0, x1, y1 = lp.bbox
            m = 4 * w + 4
            X0, Y0 = int(max(0, (x0 - 1) / self.f - m)), int(max(0, (y0 - 1) / self.f - m))
            X1, Y1 = int(min(W, (x1 + 2) / self.f + m)), int(min(H, (y1 + 2) / self.f + m))
            sub = ink[Y0:Y1, X0:X1]
            g = segment.close_gaps(sub, w, self.params.gap_factor * w)
            if g.bridges:
                ink[Y0:Y1, X0:X1] |= g.ink
                repaired = True
        if not repaired:
            return None
        t = topology.build(ink, w, min_d)
        return ink, t

    def _apply_exclusions(self, t: topology.Topology, s: float) -> None:
        cal = self.calib
        if cal is None:
            return
        if cal.work_zone_px is not None:
            topology.exclude_outside(t, to_res(cal.work_zone_px, s), "fuera de la zona de trabajo de la plantilla")
        if cal.exclude_px:
            topology.exclude_by_polygons(t, [to_res(p, s) for p in cal.exclude_px], topology.ROLE_MARKER, "marcador / elemento impreso")
        main = None
        if cal.calib_loop_ref is not None:
            main = t.loop_at(*to_res([cal.calib_loop_ref], s)[0])
            if main is not None:
                main.role = main.auto_role = topology.ROLE_CALIB
                main.reason = "cuadro de calibración"
                main.listed = True
        if cal.calib_stroke_px is not None:
            # Todos los lazos que encierra el mismo trazo del cuadro (si el cuadro se cruza con otro o con
            # una línea, su interior queda partido en varios lazos) tampoco son piezas.
            w = self.width().median_px * s
            lab = topology.ink_label_near(t, to_res([cal.calib_stroke_px], s)[0], 2.0 * w + 3)
            if lab:
                bx, by, bw, bh = (int(v) for v in t.ink_stats[lab][:4])
                m = 2 * w + 2
                for lp in t.loops:
                    x0, y0, x1, y1 = lp.bbox
                    if (lp.ring == lab and lp.depth % 2 == 1 and lp is not main and x0 >= bx - m and y0 >= by - m
                            and x1 <= bx + bw + m and y1 <= by + bh + m):
                        lp.role = lp.auto_role = topology.ROLE_CALIB
                        lp.reason = "parte del cuadro de referencia"
                        lp.listed = False

    # ------------------------------------------------------------------ geometría
    def geom_params(self) -> GeomParams:
        p = self.params
        mpp = self.mm_per_px_full() or 0.1
        w_mm = self.width().median_px * mpp
        return GeomParams(smoothing_mm=p.smoothing_mm, mode=p.mode, literal_edge=p.literal_edge, wall_mm=p.wall_mm,
                          holgura_mm=p.holgura_mm if p.mode != "literal" else 0.0, join=p.join,
                          bias_mm=self.bias_profile_mm if (p.bias_enabled and p.mode != "literal") else 0.0,
                          corner_angle_deg=p.corner_angle_deg, sharpen_corners=p.sharpen_corners,
                          bezier_tol_mm=p.bezier_tol_mm, output=p.output, snap_enabled=p.snap_enabled,
                          snap_tol_mm=p.snap_tol_mm, stroke_w_mm=w_mm)

    def _gparams_for(self, res: str) -> GeomParams:
        g = self.geom_params()
        g.preview = res != "full"
        g.px_mm = (self.mm_per_px_full() or 0.1) / self.scale(res)
        return g

    def compute(self, res: str = "preview") -> Result:
        with self.lock:
            return self._compute(res)

    def _compute(self, res: str) -> Result:
        t0 = time.perf_counter()
        tm = {}
        nm = self.norm(res)
        tm["normalizacion"] = time.perf_counter() - t0
        t1 = time.perf_counter()
        gp = self.gaps(res)
        tm["segmentacion"] = time.perf_counter() - t1
        t1 = time.perf_counter()
        topo = self.topo(res)
        tm["topologia"] = time.perf_counter() - t1
        if self.calib is None:
            res_obj = Result(res=res, topo=topo, gaps=gp, pieces=[], timings=tm,
                             warnings=["Sin calibración: elige un nivel de calibración para obtener milímetros."])
            res_obj.open_groups = self._open_groups(gp, topo, res)
            self.last_result = res_obj
            return res_obj
        t1 = time.perf_counter()
        s = self.scale(res)
        gparams = self._gparams_for(res)
        key = (res, id(topo), repr(gparams), id(self.calib), tuple((h.id, h.c1, h.c2, h.size_mm) for h in self.inserted))
        cached = self._c["pieces"].get(key)
        if cached is None:
            cached = self._build_pieces(res, topo, nm, gparams, s)
            self._c["pieces"].put(key, cached)
        pieces = cached
        tm["geometria"] = time.perf_counter() - t1
        tm["total"] = time.perf_counter() - t0
        out = Result(res=res, topo=topo, gaps=gp, pieces=pieces, timings=tm)
        out.open_groups = self._open_groups(gp, topo, res)
        self.last_result = out
        return out

    def _ring_px(self, pts_res: np.ndarray, s: float) -> np.ndarray:
        return to_full(pts_res, s) if s != 1.0 else pts_res

    def _build_pieces(self, res, topo, nm, gparams: GeomParams, s: float) -> list[PieceResult]:
        cal = self.calib
        to_mm = cal.px_to_mm
        out: list[PieceResult] = []
        if gparams.mode == "literal":
            return self._build_literal(res, topo, nm, gparams, s)
        masks = topology.piece_masks(topo)
        self.gaps(res)
        w_res = self.width().median_px * s
        added = topo.ink & ~self.zoned_ink(res)  # píxeles que pusieron los puentes
        if getattr(topo, "pore_fill", None) is not None:
            added &= ~topo.pore_fill  # poros del grano rellenados: son trazo, no reconstrucción
        zone_path = _ZoneTest(self.calib.work_zone_px) if (self.calib is not None and self.calib.work_zone_px is not None
                                                           and self.calib.level == "marcadores") else None
        if added.any():
            added = cv2.dilate(added.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
        for i, pm in enumerate(masks, start=1):
            outer = curves.refine_edge(pm.outer, nm.Dn, topo.nonink_labels, pm.loop.label)
            holes = [curves.refine_edge(h, nm.Dn, topo.nonink_labels, pm.loop.label) for h in pm.holes]
            rings_res = [outer] + holes
            outer_px = self._ring_px(outer, s)
            holes_px = [self._ring_px(h, s) for h in holes]
            try:
                gmasks = []
                for rr in rings_res:
                    mb = self._added_mask(rr, added, w_res)
                    mt = curves.thin_backing_mask(rr, topo.ink, topo.nonink_labels, pm.loop.label, w_res)
                    gmasks.append(mb if mt is None else (mt if mb is None else (mb | mt)))
                fp = build_piece(i, pm.loop.id, to_mm(outer_px), [to_mm(h) for h in holes_px], gparams, self.inserted, to_mm,
                                 name=f"pieza_{i}", gap_masks=gmasks)
            except Exception as e:  # una pieza problemática no debe tumbar las demás
                fp = FinalPiece(i, pm.loop.id, f"pieza_{i}", [], [], None,
                                warnings=[f"No se pudo construir el contorno de esta pieza ({type(e).__name__}: {e})."])
            fp.warnings.extend(pm.loop.warnings)
            if zone_path is not None:
                outside = ~zone_path.contains_points(outer_px[:: max(1, len(outer_px) // 400)])
                if outside.any():
                    fp.warnings.append("El trazo de esta pieza toca la franja de marcadores o sale de la zona de trabajo: "
                                       "revisa ese tramo (los marcadores no cuentan como trazo).")
            rebuilt = []
            for rpx, gm in zip([outer_px] + holes_px, gmasks):
                if gm is not None and gm.any():
                    idx = np.nonzero(gm)[0]
                    for run in np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1):
                        if len(run) >= 2:
                            rebuilt.append(rpx[run])
            out.append(PieceResult(final=fp, contact_px=[outer_px] + holes_px, loop=pm.loop, rebuilt_px=rebuilt))
        return out

    @staticmethod
    def _added_mask(ring_res: np.ndarray, added: np.ndarray, w_res: float) -> np.ndarray | None:
        """Puntos del anillo que tocan tinta puesta por un puente (y un margen a cada lado)."""
        if not added.any():
            return None
        xi = np.clip(np.round(ring_res[:, 0]).astype(int), 0, added.shape[1] - 1)
        yi = np.clip(np.round(ring_res[:, 1]).astype(int), 0, added.shape[0] - 1)
        m = added[yi, xi]
        if not m.any():
            return None
        g = int(np.ceil(0.4 * w_res)) + 1
        k = np.ones(2 * g + 1)
        mm = np.convolve(np.concatenate([m[-g:], m, m[:g]]).astype(float), k, mode="same")[g:-g] > 0
        return mm

    def _build_literal(self, res, topo, nm, gparams, s) -> list[PieceResult]:
        out = []
        edge = gparams.literal_edge
        for lp in topo.loops:
            if lp.role not in (topology.ROLE_PIECE, topology.ROLE_HOLE):
                continue
            inner = self._loop_inner(topo, nm, lp)
            rings = []
            if edge in ("interior", "eje"):
                rings_in = inner
            if edge in ("exterior", "eje"):
                outer = self._ring_outer(topo, nm, lp.ring)
            if edge == "interior":
                rings = rings_in
            elif edge == "exterior":
                rings = [outer] if outer is not None else []
            else:
                if outer is not None and rings_in:
                    tree = cKDTree(outer)
                    _, j = tree.query(rings_in[0])
                    rings = [(rings_in[0] + outer[j]) / 2.0]
            rings_px = [self._ring_px(r, s) for r in rings if r is not None and len(r) > 8]
            if not rings_px:
                continue
            fp = literal_piece(len(out) + 1, lp.id, [self.calib.px_to_mm(r) for r in rings_px], gparams, name=f"trazo_{len(out) + 1}")
            out.append(PieceResult(final=fp, contact_px=rings_px, loop=lp))
        return out

    def _loop_inner(self, topo, nm, lp) -> list[np.ndarray]:
        h, w = topo.shape
        x0, y0, x1, y1 = lp.bbox
        X0, Y0, X1, Y1 = max(0, x0 - 2), max(0, y0 - 2), min(w, x1 + 3), min(h, y1 + 3)
        m = (topo.nonink_labels[Y0:Y1, X0:X1] == lp.label).astype(np.uint8)
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not cnts:
            return []
        c = max(cnts, key=len).reshape(-1, 2).astype(float) + [X0, Y0]
        return [curves.refine_edge(c, nm.Dn, topo.nonink_labels, lp.label)]

    def _ring_outer(self, topo, nm, ring_label: int):
        m = (topo.ink_labels == ring_label).astype(np.uint8)
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not cnts:
            return None
        c = max(cnts, key=len).reshape(-1, 2).astype(float)
        return curves.refine_edge(c, nm.Dn, topo.ink_labels, ring_label, region_is_ink=True)

    def _open_groups(self, gp: segment.GapResult, topo: topology.Topology, res: str) -> list[dict]:
        """Trazos abiertos: extremos sin pareja agrupados por componente. Se proponen para unir."""
        s = self.scale(res)
        groups: dict[int, list] = {}
        if res == "full":
            ends = [(x, y, c) for x, y, c in gp.open_ends]
        else:
            ends = [(*to_full([(x, y)], s)[0], c) for x, y, c in gp.open_ends]
        w = self.width().median_px
        # Un trazo que sale por el borde de la foto (canto de la hoja contra la mesa, sombra) no es el
        # contorno de una pieza: una pieza tiene que estar completa dentro de la imagen.
        H, W = self.full_shape
        mb = max(3.0, 2.0 * w)
        border_comps = {c for x, y, c in ends if x < mb or y < mb or x > W - 1 - mb or y > H - 1 - mb}
        keep = [k for k, e in enumerate(ends) if e[2] not in border_comps]
        ends = [ends[k] for k in keep]
        if len(gp.open_dirs) == len(gp.open_ends):
            gp = replace(gp, open_dirs=[gp.open_dirs[k] for k in keep])
        for x, y, c in ends:
            groups.setdefault(c, []).append((float(x), float(y)))
        mpp = self.mm_per_px_full()
        min_extent = max(20.0 * w, (5.0 / mpp) if mpp else 0.0)
        diag = gp.comp_diag if res == "full" else {c: v / s for c, v in gp.comp_diag.items()}
        out = []
        reported = set()
        for c, pts in groups.items():
            if len(pts) < 2:
                continue
            ext = diag.get(c, 0.0)
            if ext < min_extent:
                continue  # texto, cotas o garabatos: no parecen el contorno de una pieza
            P = np.array(pts)
            d = np.linalg.norm(P[:, None] - P[None], axis=2)
            np.fill_diagonal(d, np.inf)
            i, j = np.unravel_index(np.argmin(d), d.shape)
            if d[i, j] > 0.35 * ext:
                continue
            out.append({"extremos": P.tolist(), "par": [P[i].tolist(), P[j].tolist()], "distancia_px": float(d[i, j])})
            reported.add(c)
        out.extend(self._open_fragment_groups(ends, gp.open_dirs, diag, reported, w, min_extent, topo, s))
        return out

    def _open_fragment_groups(self, ends, dirs, diag, reported, w, min_extent, topo, s) -> list[dict]:
        """Contornos partidos en VARIOS fragmentos (trazo débil o punteado). Cada fragmento por sí solo es
        corto o casi recto y no se reconoce como "contorno abierto"; aquí se encadenan los fragmentos
        cuyos extremos se apuntan entre sí, y si la cadena tiene tamaño de pieza se marca en rojo con el
        hueco más corto como unión propuesta. Los extremos que ya cerraron un lazo no cuentan."""
        if len(ends) < 2 or len(dirs) != len(ends):
            return []
        idx = [k for k, e in enumerate(ends) if e[2] not in reported and diag.get(e[2], 0.0) >= 4.0 * w]
        if len(idx) < 2:
            return []
        P = np.array([ends[k][:2] for k in idx], float)
        U = np.array([dirs[k] for k in idx], float)
        C = np.array([ends[k][2] for k in idx])
        parent = {int(c): int(c) for c in C}

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        links = []
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                if C[a] == C[b]:
                    continue
                v = P[b] - P[a]
                d = float(np.hypot(*v))
                if d < 1e-6:
                    continue
                lim = 0.35 * max(diag.get(int(C[a]), 0.0), diag.get(int(C[b]), 0.0))
                if d > lim:
                    continue
                u = v / d
                ca, cb = float(np.dot(U[a], u)), float(np.dot(U[b], -u))
                if ca < 0.3 or cb < 0.3:
                    continue
                links.append((d * (2.5 - ca - cb), d, a, b))
        links.sort()
        used = set()
        best: dict[int, tuple] = {}
        for _, d, a, b in links:
            if a in used or b in used:
                continue
            used.update((a, b))
            ra, rb = find(int(C[a])), find(int(C[b]))
            parent[ra] = rb
        for _, d, a, b in links:
            if a not in used or b not in used:
                continue
            r = find(int(C[a]))
            if r not in best or d < best[r][0]:
                best[r] = (d, a, b)
        out = []
        for r, (d, a, b) in best.items():
            members = [k for k in range(len(idx)) if find(int(C[k])) == r]
            Q = P[members]
            ext = float(np.hypot(*(Q.max(0) - Q.min(0))))
            if ext < min_extent:
                continue
            # si el hueco ya está dentro de un lazo cerrado (p. ej. un garabato dentro de la pieza), no se ofrece
            mid = to_res([(P[a] + P[b]) / 2.0], s)[0]
            lp = topo.loop_at(*mid)
            if lp is not None and lp.role in (topology.ROLE_PIECE, topology.ROLE_HOLE, topology.ROLE_CALIB):
                continue
            out.append({"extremos": Q.tolist(), "par": [P[a].tolist(), P[b].tolist()], "distancia_px": float(d)})
        return out

    # ------------------------------------------------------------------ acciones del usuario
    def set_params(self, **kw) -> None:
        with self.lock:
            cur = asdict(self.params)
            for k, v in kw.items():
                if k in cur and v is not None:
                    if isinstance(cur[k], bool):
                        v = bool(v)
                    elif isinstance(cur[k], float):
                        v = float(v)
                    elif isinstance(cur[k], tuple):
                        v = tuple(v)
                    cur[k] = v
            self.params = replace(self.params, **cur)

    def set_role(self, x: float, y: float, role: str) -> None:
        with self.lock:
            if role == "auto":
                self.overrides = [o for o in self.overrides if not self._same_loop(o, x, y)]
                return
            self.overrides = [o for o in self.overrides if not self._same_loop(o, x, y)] + [(float(x), float(y), role)]

    def _same_loop(self, o, x, y) -> bool:
        t = self.topo("preview")
        a = t.loop_at(*to_res([(o[0], o[1])], self.f)[0])
        b = t.loop_at(*to_res([(x, y)], self.f)[0])
        return a is not None and a is b

    def add_bridge(self, p1, p2) -> None:
        with self.lock:
            self.manual_bridges.append(Bridge((float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1])), "manual"))

    def close_around(self, x: float, y: float) -> dict:
        """"Esta es una pieza" sobre un punto que no está dentro de ningún lazo cerrado (el contorno quedó
        abierto: trazo débil, punteado o con huecos largos). Busca los trazos que rodean el punto y une
        sus extremos sueltos, del hueco más corto al más largo, hasta que el punto quede encerrado. Las
        uniones se guardan como uniones manuales (se ven y se pueden quitar). Coordenadas en px completos.

        Si el clic cae sobre el trazo (piezas delgadas en la vista previa), se prueban los puntos de papel
        más cercanos alrededor y se elige el contorno cerrado más pequeño."""
        with self.lock:
            f = self.f
            t = self.topo("preview")
            p = to_res([(x, y)], f)[0]
            lp = t.loop_at(*p)
            if lp is not None and int(t.nonink_labels[int(round(p[1])), int(round(p[0]))]) in t.by_label:
                return {"ok": True, "uniones": 0, "motivo": "el punto ya está dentro de un contorno cerrado"}
            ink = t.ink if t.ink is not None else self.gaps("preview").ink
            H, W = ink.shape
            w = max(1.0, self.width().median_px * f)
            px, py = int(round(p[0])), int(round(p[1]))
            if not (0 <= px < W and 0 <= py < H):
                return {"ok": False, "uniones": 0, "motivo": "el punto está fuera de la imagen"}
            starts = [(px, py)]
            if ink[py, px]:
                starts = []
                for a in np.linspace(0, 2 * np.pi, 8, endpoint=False):
                    for r in range(1, int(4 * w + 4)):
                        xx, yy = int(round(px + np.cos(a) * r)), int(round(py + np.sin(a) * r))
                        if not (0 <= xx < W and 0 <= yy < H):
                            break
                        if not ink[yy, xx]:
                            starts.append((xx, yy))
                            break
            best = None
            last = "no hay trazos alrededor del punto"
            for sx, sy in starts:
                lp2 = t.loop_at(sx, sy)
                if lp2 is not None and int(t.nonink_labels[sy, sx]) in t.by_label:
                    plan = ([], float(lp2.area_px), (sx, sy), (0, 0))
                else:
                    plan = self._plan_close(ink, sx, sy, w)
                if isinstance(plan, str):
                    last = plan
                    continue
                if best is None or plan[1] < best[1]:
                    best = plan
            if best is None:
                if not starts:
                    last = "haz clic dentro del calco de la pieza"
                return {"ok": False, "uniones": 0, "motivo": last}
            chosen, _area, (sx, sy), (X0, Y0) = best
            for b in chosen:
                p1 = to_full([(b.p1[0] + X0, b.p1[1] + Y0)], f)[0]
                p2 = to_full([(b.p2[0] + X0, b.p2[1] + Y0)], f)[0]
                self.manual_bridges.append(Bridge((float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1])), "manual"))
            fx, fy = to_full([(sx, sy)], f)[0]
            self.overrides.append((float(fx), float(fy), topology.ROLE_PIECE))
            msg = f"contorno cerrado con {len(chosen)} unión(es)" if chosen else "marcada como pieza"
            return {"ok": True, "uniones": len(chosen), "motivo": msg}

    @staticmethod
    def _plan_close(ink: np.ndarray, px: int, py: int, w: float):
        """Uniones (en coordenadas de un recorte) que encierran el punto (px, py) de la vista previa.
        Devuelve (uniones, área encerrada, punto, origen del recorte) o un texto con el motivo del fallo."""
        H, W = ink.shape
        n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
        rmax = int(0.6 * max(H, W))
        hits, dist = [], {}
        for a in np.linspace(0, 2 * np.pi, 72, endpoint=False):
            dx, dy = np.cos(a), np.sin(a)
            for r in range(1, rmax):
                xx, yy = int(round(px + dx * r)), int(round(py + dy * r))
                if not (0 <= xx < W and 0 <= yy < H):
                    break
                if ink[yy, xx]:
                    c = int(lab[yy, xx])
                    hits.append(c)
                    dist[c] = min(dist.get(c, np.inf), r)
                    break
        if not hits:
            return "no hay trazos alrededor del punto"
        cnt = np.bincount(hits, minlength=n)
        near = [c for c in range(1, n) if cnt[c] >= 2 and np.hypot(st[c, 2], st[c, 3]) >= 4 * w]
        if not near:
            return "los trazos alrededor del punto son demasiado pequeños"
        return Session._plan_close_with(ink, lab, st, near, px, py, w)

    @staticmethod
    def _plan_close_with(ink, lab, st, comps, px, py, w):
        H, W = ink.shape
        x0 = min(st[c, 0] for c in comps)
        y0 = min(st[c, 1] for c in comps)
        x1 = max(st[c, 0] + st[c, 2] for c in comps)
        y1 = max(st[c, 1] + st[c, 3] for c in comps)
        m = int(4 * w + 6)
        X0, Y0, X1, Y1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
        if not (X0 <= px < X1 and Y0 <= py < Y1):
            return "el punto no está rodeado por un trazo"
        sub = np.isin(lab[Y0:Y1, X0:X1], comps)
        # extremos sueltos de esos trazos (sin pelitos ni horquillas)
        g = segment.close_gaps(sub, w, 1.0)
        E = np.array([(e[0], e[1]) for e in g.open_ends], float).reshape(-1, 2)
        Ec = [e[2] for e in g.open_ends]
        dirs = list(g.open_dirs)
        if len(E) < 2:
            return "no se encontraron extremos de trazo que unir"
        # Unir un fragmento consigo mismo (cerrar una "C") solo si es el único fragmento con extremos
        # sueltos. Si hay varios, esa cuerda recortaría la pieza: hay que unir fragmentos entre sí.
        single = len(set(Ec)) == 1
        diag = float(np.hypot(X1 - X0, Y1 - Y0))
        cand = []
        for i in range(len(E)):
            for j in range(i + 1, len(E)):
                if Ec[i] == Ec[j] and not single:
                    continue
                v = E[j] - E[i]
                d = float(np.hypot(*v))
                if d < 1e-6 or d > 0.6 * diag:
                    continue
                u = v / d
                ci = float(np.dot(dirs[i], u))
                cj = float(np.dot(dirs[j], -u))
                if ci < -0.3 or cj < -0.3:
                    continue  # extremos que se dan la espalda
                cand.append((d * (2.5 - ci - cj), i, j))
        cand.sort()
        lx, ly = px - X0, py - Y0
        cur = g.ink.astype(np.uint8).copy()
        used, chosen = set(), []
        for _, i, j in cand:
            if i in used or j in used:
                continue
            b = Bridge((float(E[i][0]), float(E[i][1])), (float(E[j][0]), float(E[j][1])), "manual")
            trial = cur.copy()
            segment._draw(trial, [b], 1.0, w)
            if trial[ly, lx]:
                continue  # la unión pasaría por encima del punto marcado
            used.update((i, j))
            chosen.append(b)
            cur = trial
            _, rl, rst, _ = cv2.connectedComponentsWithStats((cur == 0).astype(np.uint8), connectivity=4)
            r = rl[ly, lx]
            border = np.concatenate([rl[0], rl[-1], rl[:, 0], rl[:, -1]])
            if r not in border:
                return chosen, float(rst[r, cv2.CC_STAT_AREA]), (px, py), (X0, Y0)
        return "no se pudo cerrar el contorno: usa la herramienta Unir en los huecos marcados en rojo"

    def remove_bridges(self) -> None:
        with self.lock:
            self.manual_bridges = []

    def add_hole(self, kind: str, c1, size_mm: float, c2=None) -> InsertedHole:
        with self.lock:
            self._hole_seq += 1
            h = InsertedHole(kind=kind, c1=(float(c1[0]), float(c1[1])), size_mm=float(size_mm),
                             c2=(float(c2[0]), float(c2[1])) if c2 is not None else None, id=self._hole_seq)
            self.inserted.append(h)
            return h

    def remove_hole(self, hid: int) -> None:
        with self.lock:
            self.inserted = [h for h in self.inserted if h.id != hid]

    def set_calibration(self, cal: calcore.Calibration | None, locked: bool = True) -> None:
        with self.lock:
            # el cuadro dibujado detectado antes sigue sin ser pieza aunque se calibre por otro medio
            if cal is not None and cal.calib_loop_ref is None and getattr(self, "square_ref", None) is not None:
                cal.calib_loop_ref = self.square_ref
                cal.calib_stroke_px = self.square_stroke
            self.calib = cal
            self.calib_locked = locked
            for k in ("topo", "pieces"):
                self._c[k].clear()

    def auto_calibrate(self) -> calcore.Calibration | None:
        """Cascada automática (niveles 0 y 1). Aunque gane otro nivel, busca el cuadro dibujado para
        excluirlo de las piezas y usarlo como verificación cruzada de la escala."""
        from .calib import auto, square

        with self.lock:
            self.calib = None
            self.square_candidates = []
            for k in ("topo", "pieces"):
                self._c[k].clear()
            cal, log = auto.run(self.img, self, self.params)
            if cal is not None and cal.level != "auto":
                self.calib = cal  # para que la búsqueda del cuadro ya excluya lo de fuera de la zona
                for k in ("topo", "pieces"):
                    self._c[k].clear()
                try:
                    sq = square.auto_calibrate(self)
                except Exception:
                    sq = None
                if sq is not None and sq.confidence >= 0.5:
                    cal.calib_loop_ref = sq.calib_loop_ref
                    cal.calib_stroke_px = sq.calib_stroke_px
                    self.square_ref = sq.calib_loop_ref
                    self.square_stroke = sq.calib_stroke_px
                    conv = self.params.square_convention
                    quad = np.array(sq.details["cuadros"][conv])
                    mm = cal.px_to_mm(quad)
                    side = float(np.mean([np.linalg.norm(mm[(i + 1) % 4] - mm[i]) for i in range(4)]))
                    cal.details["verificacion_cuadro_mm"] = round(side, 3)
                    cal.details["verificacion_cuadro_nominal_mm"] = self.params.ref_size_mm
            self.calib_log = log
            if cal is not None and cal.level in ("auto", "clic") and cal.calib_loop_ref is not None:
                self.square_ref = cal.calib_loop_ref
                self.square_stroke = cal.calib_stroke_px
            self.calib = cal
            self.calib_locked = False
            for k in ("topo", "pieces"):
                self._c[k].clear()
            return cal

    # ------------------------------------------------------------------ calibración manual
    def calib_click(self, x: float, y: float) -> dict | None:
        """Nivel 2: el usuario hizo clic sobre el trazo del cuadro. Busca el marco que pasa por ahí."""
        from .calib import square

        with self.lock:
            sens = min(0.9, self.params.sensitivity + 0.2)
            res = square.measure_square(self.img.gray, (x, y), sensitivity=sens, w_hint=self.width().median_px)
            if res is None:
                res = square.measure_square(self.img.gray, (x, y), sensitivity=min(0.95, sens + 0.15),
                                            w_hint=self.width().median_px)
            self.l2_candidate = res
            return res

    def calib_confirm_click(self) -> calcore.Calibration | None:
        from .calib import square

        if self.l2_candidate is None:
            return None
        cal = square.calibrate_from_measure(self, self.l2_candidate, "clic")
        cal.confidence = float(np.clip(self.l2_candidate["score"], 0.5, 0.95))
        self.set_calibration(cal)
        return cal

    def calib_corners(self, pts) -> calcore.Calibration:
        """Nivel 3: 4 esquinas marcadas (sobre el eje del trazo, ya ajustadas con snap)."""
        from .calib import square

        q = np.asarray(pts, float).reshape(4, 2)
        q_axis = square._order_quad(q)
        conv = self.params.square_convention
        w = self.width().median_px
        if conv == "interior":
            q = square.offset_quad(square._order_quad(q), w / 2)
        elif conv == "exterior":
            q = square.offset_quad(square._order_quad(q), -w / 2)
        roi = square._roi_from_session(self)
        cal = square.from_quad(q, self.params.ref_size_mm, "esquinas", self.img.gray.shape, roi_px=roi, sigma_corner_px=0.5)
        cal.confidence = 0.8
        cal.details["convencion"] = conv
        # el lazo cuyo interior contiene el centro del cuadro es el cuadro de calibración
        cal.calib_loop_ref = tuple(q.mean(0))
        cal.calib_stroke_px = tuple((q_axis[0] + q_axis[1]) / 2)
        self.square_ref, self.square_stroke = cal.calib_loop_ref, cal.calib_stroke_px
        self.set_calibration(cal)
        return cal

    def calib_two_points(self, p1, p2, dist_mm: float) -> calcore.Calibration:
        from .calib.core import from_two_points

        cal = from_two_points(p1, p2, dist_mm, self.img.gray.shape)
        self.set_calibration(cal)
        return cal

    def calib_dpi(self, dpi: float) -> calcore.Calibration:
        from .calib.core import from_dpi

        cal = from_dpi(dpi, self.img.gray.shape, confirmed=True)
        self.set_calibration(cal)
        return cal

    def calib_paper(self, size_key: str, custom=None) -> calcore.Calibration | None:
        from .calib import paper

        self.set_params(paper_size=size_key, paper_custom_mm=tuple(custom) if custom else (0.0, 0.0))
        cal = paper.calibrate(self.img.gray, size_key, custom)
        if cal is not None:
            cal.pending = False
            self.set_calibration(cal)
        return cal

    def piece_at(self, x: float, y: float) -> PieceResult | None:
        """Pieza (resolución completa) que contiene el punto de imagen (x, y)."""
        r = self.compute("full")
        lp = r.topo.loop_at(x, y)
        for pr in r.pieces:
            if lp is not None and pr.loop.id == lp.id:
                return pr
        return None

    def measure_pencil_bias(self, x: float, y: float, kind: str, dims: list[float]) -> dict:
        """Calibra el sesgo del lápiz con un objeto de medida conocida calcado en esta imagen."""
        from . import profile as _prof

        pr = self.piece_at(x, y)
        if pr is None or pr.final.contact is None:
            raise ValueError("Haz clic dentro del contorno del objeto de referencia.")
        m = _prof.measure_bias(pr.final.contact, kind, dims)
        data = _prof.add_measurement(m)
        self.bias_profile_mm = float(data["sesgo_mm"])
        self.set_params(bias_enabled=True)
        return {"medicion": m, "perfil": data}

    def reset_pencil_bias(self) -> dict:
        from . import profile as _prof

        data = _prof.reset()
        self.bias_profile_mm = 0.0
        self.set_params(bias_enabled=False)
        return data

    def measure(self, p1, p2) -> dict:
        if self.calib is None:
            return {"mm": None, "px": float(np.linalg.norm(np.subtract(p2, p1)))}
        m = self.calib.px_to_mm(np.array([p1, p2], float))
        d = float(np.linalg.norm(m[1] - m[0]))
        return {"mm": d, "px": float(np.linalg.norm(np.subtract(p2, p1))), "incertidumbre_mm": self.calib.uncertainty_mm(d)}
