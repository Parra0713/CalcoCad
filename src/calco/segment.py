"""Segmentación del trazo, grosor estimado y cierre de huecos (el lápiz se levanta)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import cv2
import numpy as np
from skimage.morphology import skeletonize

_NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def thresholds(sensitivity: float) -> tuple[float, float]:
    """Sensibilidad en [0, 1] → (umbral bajo, umbral alto) sobre Dn. Ambos se mueven juntos."""
    s = float(np.clip(sensitivity, 0.0, 1.0))
    high = 0.72 - 0.42 * s  # s=0.5 → 0.51
    low = 0.42 * high  # s=0.5 → 0.21
    return low, high


def hysteresis(Dn: np.ndarray, low: float, high: float) -> np.ndarray:
    """Conserva los píxeles sobre `low` que estén conectados a algún píxel sobre `high`."""
    lowm = (Dn >= low).astype(np.uint8)
    n, lab = cv2.connectedComponents(lowm, connectivity=8)
    if n <= 1:
        return np.zeros(Dn.shape, bool)
    keep = np.zeros(n, bool)
    keep[np.unique(lab[Dn >= high])] = True
    keep[0] = False
    return keep[lab]


def remove_small(ink: np.ndarray, min_area: float) -> np.ndarray:
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    if n <= 1:
        return ink
    keep = stats[:, cv2.CC_STAT_AREA] >= min_area
    keep[0] = False
    return keep[lab]


@dataclass
class StrokeWidth:
    median_px: float
    p25_px: float
    p75_px: float
    p95_px: float
    n: int

    @property
    def spread_px(self) -> float:
        return self.p75_px - self.p25_px


def stroke_width(ink: np.ndarray, skel: np.ndarray | None = None) -> StrokeWidth:
    """Grosor = 2·distancia al borde sobre el esqueleto (corrigiendo la discretización)."""
    if not ink.any():
        return StrokeWidth(2.0, 2.0, 2.0, 2.0, 0)
    if skel is None:
        skel = skeletonize(ink)
    dt = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 5)
    vals = dt[skel]
    vals = vals[vals >= 1.0]
    if vals.size < 20:
        return StrokeWidth(2.0, 2.0, 2.0, 2.0, int(vals.size))
    w = 2.0 * vals - 1.0
    p25, med, p75, p95 = np.percentile(w, [25, 50, 75, 95])
    return StrokeWidth(float(max(med, 1.0)), float(max(p25, 1.0)), float(max(p75, 1.0)), float(max(p95, 1.0)), int(w.size))


@dataclass
class Bridge:
    p1: tuple[float, float]  # (x, y)
    p2: tuple[float, float]
    kind: str  # "auto" | "manual" | "auto-cuerpo"
    width: float = 0.0  # grosor local del trazo (px de la resolución donde se calculó); 0 = mediana


@dataclass
class GapResult:
    ink: np.ndarray
    bridges: list[Bridge]
    open_ends: list[tuple[float, float, int]]  # (x, y, componente) extremos que quedaron sin pareja
    skeleton: np.ndarray = field(repr=False, default=None)
    open_dirs: list[tuple[float, float]] = field(default_factory=list)  # dirección hacia fuera de cada extremo suelto
    comp_diag: dict = field(default_factory=dict)  # componente del esqueleto → diagonal de su caja (px)


_CYC = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]


def _neighbors_count(skel: np.ndarray) -> np.ndarray:
    """Número de cruce (transiciones 0→1 alrededor del píxel). 1 = extremo, 2 = línea, ≥3 = bifurcación.
    A diferencia de contar vecinos, no confunde las esquinas en escalera con bifurcaciones.
    Only skeleton pixels are evaluated (the skeleton is sparse); every other pixel is 0."""
    sk = np.pad(skel.astype(np.uint8), 1)
    cn = np.zeros(skel.shape, np.int16)
    ys, xs = np.nonzero(skel.astype(bool))
    if ys.size:
        nb = [sk[ys + 1 + dy, xs + 1 + dx] for dy, dx in _CYC]
        c = np.zeros(ys.size, np.int16)
        for i in range(8):
            c += (nb[i] == 0) & (nb[(i + 1) % 8] == 1)
        cn[ys, xs] = c
    return cn


def _trace_branch(skel: np.ndarray, nbc: np.ndarray, start: tuple[int, int], max_len: int):
    """Recorre el esqueleto desde un extremo hasta una bifurcación (número de cruce ≥ 3).
    Devuelve la lista de píxeles y si terminó en bifurcación."""
    h, w = skel.shape
    path = [start]
    visited = {start}
    prev = None
    cur = start
    for _ in range(max_len):
        if cur != start and nbc[cur] >= 3:
            return path, True
        y, x = cur
        cands = [(y + dy, x + dx) for dy, dx in _NB8
                 if 0 <= y + dy < h and 0 <= x + dx < w and skel[y + dy, x + dx] and (y + dy, x + dx) not in visited]
        if prev is not None and len(cands) > 1:
            f = [c for c in cands if max(abs(c[0] - prev[0]), abs(c[1] - prev[1])) > 1]
            if f:
                cands = f
        if len(cands) > 1:
            four = [c for c in cands if abs(c[0] - y) + abs(c[1] - x) == 1]
            cands = four[:1] or cands[:1]
        if not cands:
            return path, False
        for dy, dx in _NB8:
            visited.add((y + dy, x + dx))  # no volver a la vecindad ya recorrida
        prev, cur = cur, cands[0]
        path.append(cur)
    return path, False


def _prune_spurs(skel: np.ndarray, dt: np.ndarray, max_len: int) -> np.ndarray:
    """Elimina ramitas del esqueleto que nacen de las esquinas del trazo (artefactos del grafito).
    Una ramita es artefacto si cabe dentro del disco máximo de su bifurcación (largo ≤ 1.5·r + 2);
    así un tramo corto real (entre un hueco y una esquina) no se borra."""
    skel = skel.copy()
    for _ in range(3):
        nbc = _neighbors_count(skel)
        ys, xs = np.nonzero(skel & (nbc == 1))
        removed = False
        for y, x in zip(ys, xs):
            if not skel[y, x]:
                continue
            path, hit_junction = _trace_branch(skel, nbc, (int(y), int(x)), max_len)
            if not hit_junction:
                continue
            jy, jx = path[-1]
            if len(path) - 1 <= 1.5 * float(dt[jy, jx]) + 2:
                for p in path[:-1]:
                    skel[p] = False
                removed = True
        if not removed:
            break
    return skel


def _recenter(ink: np.ndarray, p: np.ndarray, d: np.ndarray, w: float):
    """Centra un punto en la sección transversal del trazo (perpendicular a `d`) y mide el grosor ahí."""
    n = np.array([-d[1], d[0]])
    t = np.arange(-2.5 * w - 2, 2.5 * w + 2.01, 0.5)
    q = p[None, :] + t[:, None] * n[None, :]
    xi = np.clip(np.round(q[:, 0]).astype(int), 0, ink.shape[1] - 1)
    yi = np.clip(np.round(q[:, 1]).astype(int), 0, ink.shape[0] - 1)
    v = ink[yi, xi] > 0
    k0 = int(np.argmin(np.abs(t)))
    if not v[k0]:
        cand = np.nonzero(v)[0]
        if cand.size == 0:
            return p, w
        k0 = int(cand[np.argmin(np.abs(t[cand]))])
    a = k0
    while a > 0 and v[a - 1]:
        a -= 1
    b = k0
    while b < len(t) - 1 and v[b + 1]:
        b += 1
    mid = 0.5 * (t[a] + t[b])
    width = (t[b] - t[a]) + 1.0
    return p + mid * n, float(max(1.0, width))


def _endpoint_dirs(skel: np.ndarray, nbc: np.ndarray, back: int, ink: np.ndarray, back_pt: int, w: float):
    """Extremos del esqueleto: posición, dirección hacia fuera, punto 'de apoyo' retrasado y
    centrado en la sección del trazo, y grosor local en ese punto."""
    ys, xs = np.nonzero(skel & (nbc == 1))
    out = []
    for y, x in zip(ys, xs):
        path, hit = _trace_branch(skel, nbc, (int(y), int(x)), back)
        if len(path) < 3:
            continue
        # rama corta que nace de una bifurcación: un pelito del grafito o el trazo de una letra
        short_spur = bool(hit and len(path) < 0.9 * back)
        py, px = path[-1]
        d = np.array([x - px, y - py], float)
        nrm = np.linalg.norm(d)
        if nrm < 1e-6:
            continue
        d = d / nrm
        by, bx = path[min(back_pt, len(path) - 1)]
        bp, wloc = _recenter(ink, np.array([bx, by], float), d, w)
        if wloc > 2.0 * w + 2:  # sección mal orientada (rama en esquina): no recentrar
            bp, wloc = np.array([bx, by], float), w
        out.append((float(x), float(y), d, len(path), (float(bp[0]), float(bp[1])), wloc, short_spur))
    return out


def _geodesic_close(skel: np.ndarray, a: tuple[int, int], b: tuple[int, int], limit: int) -> bool:
    """¿Se llega de a a b por el esqueleto en menos de `limit` pasos?"""
    h, w = skel.shape
    seen = {a}
    q = deque([(a, 0)])
    while q:
        (y, x), d = q.popleft()
        if (y, x) == b:
            return True
        if d >= limit:
            continue
        for dy, dx in _NB8:
            yy, xx = y + dy, x + dx
            if 0 <= yy < h and 0 <= xx < w and skel[yy, xx] and (yy, xx) not in seen:
                seen.add((yy, xx))
                q.append(((yy, xx), d + 1))
    return False


def close_gaps(ink: np.ndarray, width_px: float, max_gap_px: float, manual: list[Bridge] | None = None) -> GapResult:
    """Une extremos de trazo cercanos y con dirección compatible. Devuelve los puentes trazados."""
    ink = ink.copy()
    skel = skeletonize(ink)
    w = max(1.0, width_px)
    dt = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 5)
    skel = _prune_spurs(skel, dt, max_len=int(max(6, round(3.0 * w))))
    nbc = _neighbors_count(skel)
    ends = _endpoint_dirs(skel, nbc, back=int(max(8, round(4 * w))), ink=ink, back_pt=int(max(3, round(2.0 * w))), w=w)
    _, comp, cst, _ = cv2.connectedComponentsWithStats(skel.astype(np.uint8), connectivity=8)

    bridges: list[Bridge] = []
    cand = []
    pts = np.array([(e[0], e[1]) for e in ends]) if ends else np.zeros((0, 2))
    from scipy.spatial import cKDTree

    pairs = cKDTree(pts).query_pairs(max_gap_px) if len(pts) > 1 else set()
    for i, j in sorted(pairs):
        v = pts[j] - pts[i]
        d = float(np.hypot(*v))
        if d > max_gap_px or d < 1e-6:
            continue
        u = v / d
        ci = float(np.dot(ends[i][2], u))
        cj = float(np.dot(ends[j][2], -u))
        short = d <= 2.0 * w
        if not short and (ci < 0.35 or cj < 0.35):
            # ¿hueco en una esquina? las dos puntas apuntan a un mismo punto por delante de ambas
            A = np.array([[ends[i][2][0], -ends[j][2][0]], [ends[i][2][1], -ends[j][2][1]]])
            if abs(np.linalg.det(A)) < 1e-6:
                continue
            ts = np.linalg.solve(A, pts[j] - pts[i])
            lim = 1.5 * d + 2 * w
            if not (0 <= ts[0] <= lim and 0 <= ts[1] <= lim and ci > -0.2 and cj > -0.2):
                continue
            ci, cj = max(ci, 0.35), max(cj, 0.35)
        ya, xa = int(ends[i][1]), int(ends[i][0])
        yb, xb = int(ends[j][1]), int(ends[j][0])
        if comp[ya, xa] == comp[yb, xb] and _geodesic_close(skel, (ya, xa), (yb, xb), int(3 * d + 6)):
            continue  # gancho del mismo trazo, no es un hueco
        score = d * (2.5 - ci - cj)
        cand.append((score, i, j))
    cand.sort()
    used = set()
    for _, i, j in cand:
        if i in used or j in used:
            continue
        used.update((i, j))
        # El puente va entre los puntos de apoyo (centrados en el trazo), no entre las puntas del
        # esqueleto, que en un corte oblicuo quedan en una esquina del trazo.
        bridges.append(Bridge((ends[i][0], ends[i][1]), (ends[j][0], ends[j][1]), "auto", max(ends[i][5], ends[j][5])))

    # Extremos sueltos: rayo en su dirección hasta otro trazo (cierre en "T").
    ink_u8 = ink.astype(np.uint8)
    lim = 0.6 * max_gap_px
    for k, e in enumerate(ends):
        if k in used:
            continue
        x0, y0, dvec, _, bpt, wloc, _spur = e
        hit = None
        start = int(max(2, round(1.5 * w)))
        for t in range(start, int(lim) + 1):
            x = int(round(x0 + dvec[0] * t))
            y = int(round(y0 + dvec[1] * t))
            if not (0 <= x < ink.shape[1] and 0 <= y < ink.shape[0]):
                break
            if ink_u8[y, x]:
                # el impacto debe pertenecer a otro tramo (no a la propia punta)
                if not _geodesic_close(skel, (int(y0), int(x0)), _nearest_skel(skel, x, y), int(3 * t + 6)):
                    hit = (float(x), float(y))
                break
        if hit is not None:
            used.add(k)
            bridges.append(Bridge((x0, y0), hit, "auto-cuerpo", wloc))

    for m in manual or []:
        bridges.append(m)
        # los extremos que une una unión manual ya no están sueltos
        for q in (m.p1, m.p2):
            for k, e in enumerate(ends):
                if k not in used and (e[0] - q[0]) ** 2 + (e[1] - q[1]) ** 2 <= (2.0 * w + 2.0) ** 2:
                    used.add(k)

    _draw(ink_u8, bridges, 1.0, w)

    # Extremos que siguen sueltos y parecen el fin de un trazo de verdad (no un pelito): se ofrecen para unir.
    loose = [k for k, e in enumerate(ends) if k not in used and not e[6]]
    fork = set()
    for a_i in range(len(loose)):
        for b_i in range(a_i + 1, len(loose)):
            ea, eb = ends[loose[a_i]], ends[loose[b_i]]
            d = float(np.hypot(ea[0] - eb[0], ea[1] - eb[1]))
            if d <= 3.0 * w and _geodesic_close(skel, (int(ea[1]), int(ea[0])), (int(eb[1]), int(eb[0])), int(3 * d + 6)):
                fork.update((loose[a_i], loose[b_i]))  # dos puntas de una misma horquilla: no es un hueco
    keep = [k for k in loose if k not in fork]
    open_ends = [(ends[k][0], ends[k][1], int(comp[int(ends[k][1]), int(ends[k][0])])) for k in keep]
    open_dirs = [(float(ends[k][2][0]), float(ends[k][2][1])) for k in keep]
    diag = {c: float(np.hypot(cst[c, 2], cst[c, 3])) for c in {o[2] for o in open_ends}}
    return GapResult(ink=ink_u8.astype(bool), bridges=bridges, open_ends=open_ends, skeleton=skel, comp_diag=diag,
                     open_dirs=open_dirs)


def _nearest_skel(skel: np.ndarray, x: int, y: int, r: int = 6) -> tuple[int, int]:
    h, w = skel.shape
    y0, y1, x0, x1 = max(0, y - r), min(h, y + r + 1), max(0, x - r), min(w, x + r + 1)
    ys, xs = np.nonzero(skel[y0:y1, x0:x1])
    if ys.size == 0:
        return (y, x)
    d = (ys + y0 - y) ** 2 + (xs + x0 - x) ** 2
    k = int(np.argmin(d))
    return (int(ys[k] + y0), int(xs[k] + x0))


def _tip_pixels(sub: np.ndarray, lab: np.ndarray, p: np.ndarray, r: float) -> np.ndarray:
    """Píxeles de tinta del mismo trazo a menos de r del punto p (coordenadas locales)."""
    ys, xs = np.nonzero(sub)
    if ys.size == 0:
        return np.zeros((0, 2), np.float32)
    d2 = (xs - p[0]) ** 2 + (ys - p[1]) ** 2
    k = int(np.argmin(d2))
    if d2[k] > (r + 2) ** 2:
        return np.zeros((0, 2), np.float32)
    comp = lab[ys[k], xs[k]]
    sel = (d2 <= r * r) & (lab[ys, xs] == comp)
    return np.stack([xs[sel], ys[sel]], 1).astype(np.float32)


def _draw(ink_u8: np.ndarray, bridges: list[Bridge], scale: float, width_px: float) -> None:
    """Cierra cada hueco rellenando la envolvente convexa de las dos puntas del trazo. En un trazo recto
    reproduce exactamente sus dos bordes; en uno curvo el borde cóncavo queda como cuerda (error de
    flecha (hueco+w)²/8R, centésimas de mm en la práctica). Si no hay puntas claras, una franja recta."""
    h, w = ink_u8.shape
    for b in bridges:
        bw = (b.width * scale) if b.width > 0 else width_px
        bw = max(1.0, bw)
        p1 = np.array([(b.p1[0] + 0.5) * scale - 0.5, (b.p1[1] + 0.5) * scale - 0.5])
        p2 = np.array([(b.p2[0] + 0.5) * scale - 0.5, (b.p2[1] + 0.5) * scale - 0.5])
        pad = int(2.5 * bw + 3)
        x0 = int(max(0, min(p1[0], p2[0]) - pad))
        x1 = int(min(w, max(p1[0], p2[0]) + pad + 1))
        y0 = int(max(0, min(p1[1], p2[1]) - pad))
        y1 = int(min(h, max(p1[1], p2[1]) + pad + 1))
        if x1 <= x0 or y1 <= y0:
            continue
        sub = ink_u8[y0:y1, x0:x1]
        _, lab = cv2.connectedComponents(sub, connectivity=8)
        off = np.array([x0, y0], float)
        t1 = _tip_pixels(sub, lab, p1 - off, 1.3 * bw)
        t2 = _tip_pixels(sub, lab, p2 - off, 1.3 * bw)
        done = False
        if len(t1) >= 2 and len(t2) >= 2:
            hull = cv2.convexHull(np.vstack([t1, t2]))
            dist = float(np.linalg.norm(p2 - p1))
            if cv2.contourArea(hull) <= 1.8 * bw * (dist + 3.5 * bw) + 4:
                cv2.fillConvexPoly(sub, np.round(hull).astype(np.int32), 1)
                done = True
        if not done:
            SH = 4
            cv2.line(ink_u8, tuple(np.round(p1 * (1 << SH)).astype(int)), tuple(np.round(p2 * (1 << SH)).astype(int)),
                     1, int(max(1, round(bw))), cv2.LINE_8, shift=SH)


def draw_bridges(ink: np.ndarray, bridges: list[Bridge], scale: float, width_px: float) -> np.ndarray:
    """Dibuja puentes calculados en otra resolución (vista previa → completa)."""
    out = ink.astype(np.uint8).copy()
    _draw(out, bridges, scale, width_px)
    return out.astype(bool)
