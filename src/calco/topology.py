"""Topología de lazos y regla de contacto.

Idea central: no se siguen los bordes del trazo. Se etiquetan las regiones SIN tinta. Cada región
encerrada por un anillo de trazo es un "lazo". Su frontera es exactamente el borde del trazo que
tocó la pieza:

- Lazo de profundidad impar (pieza): la región es el interior del anillo exterior → su borde es el
  borde INTERIOR del trazo exterior.
- Lazo de profundidad par (agujero trazado por dentro): el material de la pieza es la región que
  RODEA al anillo del agujero → el borde de esa región allí es el borde EXTERIOR del anillo.

Por eso la pieza es literalmente la región sin tinta del lazo exterior, con los agujeros que
deja la tinta de los anillos interiores. Una sola operación cumple la regla para exteriores y agujeros.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

ROLE_PIECE = "pieza"
ROLE_HOLE = "agujero"
ROLE_IGNORED = "ignorado"
ROLE_CALIB = "calibracion"
ROLE_MARKER = "marcador"
ROLE_OUTSIDE = "fuera"

ROLES_USER = (ROLE_PIECE, ROLE_HOLE, ROLE_IGNORED)


@dataclass
class Loop:
    id: int
    label: int
    ref: tuple[float, float]  # punto interior representativo (x, y), el más alejado de la tinta
    area_px: float
    bbox: tuple[int, int, int, int]  # x0, y0, x1, y1 (incluyente)
    ring: int  # componente de tinta que lo encierra
    depth: int
    parent: int | None  # id del lazo que rodea al anillo (o None si es de primer nivel)
    inscribed_px: float
    role: str = ROLE_PIECE
    auto_role: str = ROLE_PIECE
    reason: str = ""
    user_set: bool = False
    touches_sibling: bool = False
    listed: bool = True
    warnings: list[str] = field(default_factory=list)

    @property
    def eq_diam_px(self) -> float:
        return float(np.sqrt(4.0 * self.area_px / np.pi))


@dataclass
class Topology:
    shape: tuple[int, int]
    nonink_labels: np.ndarray
    ink_labels: np.ndarray
    background: set
    loops: list[Loop]
    by_label: dict
    ink: np.ndarray | None = None
    ink_stats: np.ndarray | None = None  # x, y, ancho, alto, área de cada componente de tinta
    pore_fill: np.ndarray | None = None  # píxeles rellenados por el cierre anti-poros (resolución completa)

    def loop_at(self, x: float, y: float) -> Loop | None:
        h, w = self.shape
        xi, yi = int(round(x)), int(round(y))
        if not (0 <= xi < w and 0 <= yi < h):
            return None
        lab = int(self.nonink_labels[yi, xi])
        if lab in self.by_label:
            return self.by_label[lab]
        # El clic cayó sobre tinta: buscar el lazo más cercano en una vecindad pequeña.
        r = 6
        y0, y1, x0, x1 = max(0, yi - r), min(h, yi + r + 1), max(0, xi - r), min(w, xi + r + 1)
        win = self.nonink_labels[y0:y1, x0:x1]
        best, bd = None, 1e9
        for lab in np.unique(win):
            if int(lab) in self.by_label:
                ys, xs = np.nonzero(win == lab)
                d = float(np.min((ys + y0 - yi) ** 2 + (xs + x0 - xi) ** 2))
                if d < bd:
                    bd, best = d, self.by_label[int(lab)]
        return best

    def get(self, loop_id: int) -> Loop | None:
        for lp in self.loops:
            if lp.id == loop_id:
                return lp
        return None


def _first_index(labels: np.ndarray, stats: np.ndarray) -> np.ndarray:
    """Índice plano (orden ráster) de la primera aparición de cada etiqueta: el píxel más alto a la
    izquierda. Se busca solo en la fila superior de su caja envolvente."""
    n = len(stats)
    W = labels.shape[1]
    out = np.full(n, -1, np.int64)
    for r in range(1, n):
        x, y, w = int(stats[r, 0]), int(stats[r, 1]), int(stats[r, 2])
        row = labels[y, x:x + w]
        k = int(np.argmax(row == r))
        out[r] = y * W + x + k
    return out


def build(ink: np.ndarray, width_px: float, min_piece_diam_px: float | None = None) -> Topology:
    h, w = ink.shape
    nonink = (~ink).astype(np.uint8)
    n_r, lab_r, st_r, _ = cv2.connectedComponentsWithStats(nonink, connectivity=4)
    n_k, lab_k, st_k, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)

    border = np.concatenate([lab_r[0, :], lab_r[-1, :], lab_r[:, 0], lab_r[:, -1]])
    background = set(int(v) for v in np.unique(border) if v != 0)
    # Una imagen sin papel en el borde (todo tinta en el marco) no deja fondo: tratamos 0 como tinta.

    first_r = _first_index(lab_r, st_r)
    first_k = _first_index(lab_k, st_k)
    flat_r = lab_r.ravel()
    flat_k = lab_k.ravel()

    # Anillo que encierra a cada región y región exterior de cada anillo.
    enc = np.zeros(n_r, np.int64)
    for r in range(1, n_r):
        i = first_r[r]
        if i < 0 or int(r) in background:
            continue
        above = i - w
        enc[r] = flat_k[above] if above >= 0 else 0
    par = np.zeros(n_k, np.int64)  # etiqueta de región exterior (0 = fuera de la imagen)
    for k in range(1, n_k):
        i = first_k[k]
        above = i - w
        par[k] = flat_r[above] if above >= 0 else 0

    dt = cv2.distanceTransform(nonink, cv2.DIST_L2, 5)

    loops: list[Loop] = []
    by_label: dict[int, Loop] = {}
    for r in range(1, n_r):
        if r in background or enc[r] == 0:
            continue
        x, y, bw, bh, area = (int(v) for v in st_r[r])
        sub = np.where(lab_r[y:y + bh, x:x + bw] == r, dt[y:y + bh, x:x + bw], -1.0)
        k = int(np.argmax(sub))
        py, px = divmod(k, bw)
        bbox = (x, y, x + bw - 1, y + bh - 1)
        lp = Loop(id=len(loops) + 1, label=r, ref=(float(px + x), float(py + y)), area_px=float(area), bbox=bbox,
                  ring=int(enc[r]), depth=0, parent=None, inscribed_px=float(sub.flat[k]))
        loops.append(lp)
        by_label[r] = lp

    # Profundidad: región → anillo que la encierra → región exterior de ese anillo → ...
    depth_cache: dict[int, int] = {}

    def depth_of(r: int, guard: int = 0) -> int:
        if r in background or r == 0:
            return 0
        if r in depth_cache:
            return depth_cache[r]
        if guard > 200:
            return 1
        outer = int(par[int(enc[r])])
        d = depth_of(outer, guard + 1) + 1
        depth_cache[r] = d
        return d

    for lp in loops:
        lp.depth = depth_of(lp.label)
        outer = int(par[lp.ring])
        lp.parent = by_label[outer].id if outer in by_label else None

    # Hermanos que comparten anillo (trazos que se tocan): si un lazo queda rodeado casi por completo
    # por un hermano mayor, es un agujero de ese hermano.
    groups: dict[int, list[Loop]] = {}
    for lp in loops:
        groups.setdefault(lp.ring, []).append(lp)
    rad = int(max(3, np.ceil(1.6 * max(width_px, 1.0)) + 2))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rad + 1, 2 * rad + 1))
    for _ring, members in groups.items():
        if len(members) < 2:
            continue
        members.sort(key=lambda l: -l.area_px)
        for small in members[1:]:
            # Lazos diminutos (huecos en el grano del grafito) no pueden ser agujeros de nadie: se saltan,
            # y así una foto de 12 MP con miles de ellos no se vuelve lenta.
            if small.inscribed_px < max(1.2, 0.6 * width_px) or small.eq_diam_px < 2.5 * max(width_px, 1.0):
                continue
            x0, y0, x1, y1 = small.bbox
            X0, Y0, X1, Y1 = max(0, x0 - rad - 1), max(0, y0 - rad - 1), min(w, x1 + rad + 2), min(h, y1 + rad + 2)
            sub = lab_r[Y0:Y1, X0:X1]
            m = (sub == small.label).astype(np.uint8)
            band = cv2.dilate(m, ker).astype(bool) & (sub != small.label) & (sub != 0)
            if band.sum() < 10:
                continue
            labs, cnt = np.unique(sub[band], return_counts=True)
            k = int(np.argmax(cnt))
            frac = cnt[k] / cnt.sum()
            dom = int(labs[k])
            if frac >= 0.7 and dom in by_label and by_label[dom] is not small and by_label[dom].area_px > small.area_px:
                big = by_label[dom]
                small.parent = big.id
                small.depth = big.depth + 1
                small.touches_sibling = True
                small.warnings.append("El trazo de este lazo toca otro trazo: en la zona de contacto el borde es ambiguo.")

    # Roles por defecto
    w_ = max(1.0, width_px)
    min_piece = min_piece_diam_px if min_piece_diam_px else 6.0 * w_
    for lp in loops:
        odd = lp.depth % 2 == 1
        if lp.inscribed_px < max(1.2, 0.6 * w_):
            lp.auto_role, lp.reason, lp.listed = ROLE_IGNORED, "franja entre trazos dobles", False
        elif odd and lp.eq_diam_px < min_piece:
            lp.auto_role, lp.reason = ROLE_IGNORED, "demasiado pequeño para ser pieza"
            lp.listed = lp.eq_diam_px >= 3.0 * w_
        elif not odd and lp.eq_diam_px < 2.5 * w_:
            lp.auto_role, lp.reason, lp.listed = ROLE_IGNORED, "lazo diminuto (texto o mancha)", False
        else:
            lp.auto_role = ROLE_PIECE if odd else ROLE_HOLE
        lp.role = lp.auto_role

    _detect_grid(loops)
    return Topology(shape=(h, w), nonink_labels=lab_r, ink_labels=lab_k, background=background, loops=loops, by_label=by_label,
                    ink_stats=st_k)


def _detect_grid(loops: list[Loop]) -> None:
    """Muchas celdas casi idénticas → papel cuadriculado: no son piezas."""
    cand = [l for l in loops if l.auto_role == ROLE_PIECE]
    if len(cand) < 25:
        return
    areas = np.array([l.area_px for l in cand])
    med = np.median(areas)
    similar = [l for l in cand if abs(l.area_px - med) <= 0.25 * med]
    if len(similar) >= 25 and len(similar) >= 0.6 * len(cand):
        for l in similar:
            x0, y0, x1, y1 = l.bbox
            rect = (x1 - x0 + 1) * (y1 - y0 + 1)
            if l.area_px / max(rect, 1) > 0.75:
                l.auto_role = l.role = ROLE_IGNORED
                l.reason = "celda de cuadrícula"
                l.listed = False


def ink_label_near(topo: Topology, p, r: float) -> int:
    """Componente de tinta más cercano al punto p (x, y) dentro de un radio r; 0 si no hay."""
    h, w = topo.shape
    x, y = float(p[0]), float(p[1])
    R = int(np.ceil(r))
    x0, y0 = max(0, int(x) - R), max(0, int(y) - R)
    x1, y1 = min(w, int(x) + R + 1), min(h, int(y) + R + 1)
    if x1 <= x0 or y1 <= y0:
        return 0
    win = topo.ink_labels[y0:y1, x0:x1]
    ys, xs = np.nonzero(win)
    if ys.size == 0:
        return 0
    k = int(np.argmin((xs + x0 - x) ** 2 + (ys + y0 - y) ** 2))
    return int(win[ys[k], xs[k]])


def apply_overrides(topo: Topology, overrides: list[tuple[float, float, str]]) -> None:
    """Aplica las clasificaciones del usuario (guardadas como punto + rol, estables entre recálculos)."""
    for lp in topo.loops:
        lp.role = lp.auto_role if lp.role not in (ROLE_CALIB, ROLE_MARKER, ROLE_OUTSIDE) else lp.role
        lp.user_set = False
    for x, y, role in overrides:
        lp = topo.loop_at(x, y)
        if lp is None or lp.role in (ROLE_CALIB,):
            continue
        if role in (ROLE_PIECE, ROLE_HOLE) and (lp.inscribed_px < 1.0 or lp.area_px < 12):
            continue  # el punto cayó en un lazo diminuto (cambió la sensibilidad): no es la pieza que se marcó
        lp.role = role
        lp.user_set = True
        lp.listed = True


def exclude_by_polygons(topo: Topology, polys_px: list[np.ndarray], role: str, reason: str) -> list[Loop]:
    """Marca como no-pieza los lazos cuyo punto interior cae dentro de alguno de los polígonos."""
    hit = []
    for lp in topo.loops:
        for poly in polys_px:
            if cv2.pointPolygonTest(poly.astype(np.float32).reshape(-1, 1, 2), lp.ref, False) >= 0:
                lp.role = lp.auto_role = role
                lp.reason = reason
                lp.listed = False
                hit.append(lp)
                break
    return hit


def exclude_outside(topo: Topology, inside_poly_px: np.ndarray, reason: str) -> None:
    poly = inside_poly_px.astype(np.float32).reshape(-1, 1, 2)
    for lp in topo.loops:
        if cv2.pointPolygonTest(poly, lp.ref, False) < 0:
            lp.role = lp.auto_role = ROLE_OUTSIDE
            lp.reason = reason
            lp.listed = False


@dataclass
class PieceMask:
    loop: Loop
    outer: np.ndarray  # contorno de píxeles (N,2) x,y en coordenadas de imagen
    holes: list[np.ndarray]
    hole_loops: list[list[int]]  # ids de lazos-agujero que justifican cada agujero


def piece_masks(topo: Topology) -> list[PieceMask]:
    """Contornos en píxeles de cada pieza (región sin tinta + agujeros justificados por lazos-agujero)."""
    out = []
    holes_of: dict[int, list[Loop]] = {}
    for lp in topo.loops:
        if lp.role == ROLE_HOLE and lp.parent is not None:
            holes_of.setdefault(lp.parent, []).append(lp)
    h, w = topo.shape
    for lp in topo.loops:
        if lp.role != ROLE_PIECE:
            continue
        x0, y0, x1, y1 = lp.bbox
        X0, Y0, X1, Y1 = max(0, x0 - 2), max(0, y0 - 2), min(w, x1 + 3), min(h, y1 + 3)
        m = (topo.nonink_labels[Y0:Y1, X0:X1] == lp.label).astype(np.uint8)
        cnts, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        if not cnts:
            continue
        hier = hier[0]
        outers = [i for i in range(len(cnts)) if hier[i][3] < 0]
        oi = max(outers, key=lambda i: len(cnts[i]))
        off = np.array([X0, Y0], float)
        outer = cnts[oi].reshape(-1, 2).astype(float) + off
        holes, hole_ids = [], []
        cand_holes = holes_of.get(lp.id, [])
        for i in range(len(cnts)):
            if hier[i][3] != oi:
                continue
            c = cnts[i].reshape(-1, 2).astype(float) + off
            if len(c) < 4:
                continue
            poly = c.astype(np.float32).reshape(-1, 1, 2)
            ids = [hl.id for hl in cand_holes if cv2.pointPolygonTest(poly, hl.ref, False) >= 0]
            if ids:
                holes.append(c)
                hole_ids.append(ids)
        out.append(PieceMask(loop=lp, outer=outer, holes=holes, hole_loops=hole_ids))
    return out
