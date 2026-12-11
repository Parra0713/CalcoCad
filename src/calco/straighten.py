"""Enderezado automático al exportar.

Cada pieza se gira alrededor de su centroide para que quede "derecha" en el SVG/DXF. El criterio se
adapta a la forma, en este orden:

1. Aristas rectas: se buscan tramos rectos del contorno (exterior y agujeros), se ajusta cada uno por
   mínimos cuadrados totales y se agrupan sus direcciones módulo 90°. El grupo con más longitud manda
   (con empate, el que pide el giro más pequeño): esos lados quedan exactamente horizontales o
   verticales. Sirve para rectángulos, polígonos, piezas en "L", ranuras, una moneda con un plano, etc.
   En un triángulo o un hexágono gana el lado (o la familia de lados) más largo.
2. Círculo: no tiene orientación; no se gira.
3. Formas curvas alargadas (elipse, óvalo, gota, silueta orgánica): eje principal de inercia
   horizontal o vertical; si la inercia no decide, el rectángulo de área mínima.
4. Sin dirección dominante: no se gira.

El giro es una rotación rígida (no cambia medidas). Se aplica solo a lo que se exporta: la vista sobre
la foto sigue en la posición original para poder verificar el calco.

Modos: "auto" (giro mínimo, |giro| ≤ 45°, conserva cómo se dibujó la pieza), "horizontal" (además,
lado largo horizontal) y "no".

Convención del ángulo: coordenadas de pieza en mm con Y hacia abajo; un giro positivo se ve en
sentido horario.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient

from . import curves
from .i18n import Msg, msg

MODES = ("auto", "horizontal", "no")
# translation keys
MODE_LABELS = {"auto": "straighten.mode.auto", "horizontal": "straighten.mode.horizontal", "no": "straighten.mode.no"}
METHOD_LABELS = {
    "rectas": "straighten.method.edges",
    "circulo": "straighten.method.circle",
    "eje_principal": "straighten.method.principal_axis",
    "rectangulo_minimo": "straighten.method.min_rect",
    "ninguno": "straighten.method.none",
    "desactivado": "straighten.method.off",
}


def mode_label(mode: str):
    return msg(MODE_LABELS[mode]) if mode in MODE_LABELS else mode


@dataclass
class Orientation:
    angle_deg: float = 0.0  # giro aplicado (Y abajo; positivo = horario en pantalla)
    method: str = "ninguno"
    support: float = 0.0  # fracción del perímetro (rectas) o anisotropía (curvas) que respalda la decisión
    center: tuple[float, float] = (0.0, 0.0)
    edges: list[dict] = field(default_factory=list)  # tramos rectos usados (ángulo y largo), para el informe

    @property
    def text(self) -> Msg:
        m = msg(METHOD_LABELS[self.method]) if self.method in METHOD_LABELS else self.method
        if abs(self.angle_deg) < 0.005:
            return msg("straighten.text.none", method=m)
        direction = msg("straighten.dir.cw") if self.angle_deg > 0 else msg("straighten.dir.ccw")
        return msg("straighten.text.rotated", deg=f"{abs(self.angle_deg):.2f}", dir=direction, method=m)

    def as_dict(self) -> dict:
        return {"giro_deg": round(self.angle_deg, 3), "metodo": self.method, "texto": self.text,
                "respaldo": round(self.support, 3)}


def _wrap90(a):
    """Ángulo (grados) llevado a (-45, 45]."""
    return -((-np.asarray(a, float) + 45.0) % 90.0 - 45.0)


def _wrap180(a):
    return -((-np.asarray(a, float) + 90.0) % 180.0 - 90.0)


def _polys(polygons) -> list[Polygon]:
    return [g for g in polygons if isinstance(g, Polygon) and not g.is_empty and g.area > 1e-6]


# ------------------------------------------------------------------------------------- aristas rectas
def _straight_edges(R: np.ndarray, step: float, size: float, tol: float) -> list[tuple[float, float, float]]:
    """Tramos rectos de un anillo cerrado remuestreado a paso `step`. Devuelve (ángulo°, largo, rms)."""
    n = len(R)
    h = float(np.clip(0.1 * size, 1.5, 8.0))
    k = max(2, int(round(h / step)))
    if n < 2 * k + 3:
        return []
    # Copia suavizada (media móvil de ~0.5 mm) solo para decidir qué es recto; el ajuste usa R.
    m = max(1, int(round(0.25 / step)))
    ker = np.ones(2 * m + 1) / (2 * m + 1)
    Rs = np.stack([np.convolve(np.r_[R[-m:, i], R[:, i], R[:m, i]], ker, "valid") for i in range(2)], axis=1)
    prev = np.roll(Rs, k, axis=0)
    nxt = np.roll(Rs, -k, axis=0)
    chord = nxt - prev
    cl = np.linalg.norm(chord, axis=1)
    cl = np.maximum(cl, 1e-9)
    # flecha: distancia del punto central a la cuerda que une R[i-k] y R[i+k]
    sag = np.abs(chord[:, 0] * (Rs[:, 1] - prev[:, 1]) - chord[:, 1] * (Rs[:, 0] - prev[:, 0])) / cl
    straight = (sag < tol) & (cl > 1.6 * k * step)  # sin esquina ni retroceso dentro de la ventana
    if straight.all():  # anillo "recto" en todo su largo: no es una forma cerrada útil
        return []
    if not straight.any():
        return []
    # recorrer tramos contiguos (circular)
    start = int(np.argmin(straight))  # empezar en un punto no recto
    order = (np.arange(n) + start) % n
    s = straight[order]
    out = []
    i = 0
    min_len = max(2.0, min(8.0, 0.08 * size))
    while i < n:
        if not s[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and s[j + 1]:
            j += 1
        idx = order[np.arange(i - k, j + k + 1) % n]
        Q = R[idx]
        c = Q.mean(axis=0)
        _, sv, vt = np.linalg.svd(Q - c, full_matrices=False)
        d = vt[0]
        t = (Q - c) @ d
        length = float(t.max() - t.min())
        rms = float(sv[1] / math.sqrt(len(Q)))
        if length >= min_len and rms <= max(tol, 0.0015 * length):
            out.append((math.degrees(math.atan2(d[1], d[0])), length, rms))
        i = j + 1
    return out


def _dominant_direction(edges: list[tuple[float, float, float]]) -> tuple[float, float, list[int]]:
    """Dirección (mod 90°) con más longitud de lados rectos. Devuelve (ángulo, longitud, índices)."""
    a = _wrap90([e[0] for e in edges])
    w = np.array([e[1] for e in edges])
    best = None
    for j in range(len(edges)):
        near = np.abs(_wrap90(a - a[j])) < 2.0
        sup = float(w[near].sum())
        # media circular en el dominio 4θ (periodo 90°) de los lados que apoyan
        th = np.radians(4 * a[near])
        mean = math.degrees(math.atan2((w[near] * np.sin(th)).sum(), (w[near] * np.cos(th)).sum())) / 4.0
        cand = (sup, -abs(mean), mean, np.flatnonzero(near).tolist())
        if best is None or cand[0] > best[0] * 1.1 or (cand[0] >= best[0] / 1.1 and cand[1] > best[1]):
            best = cand
    return best[2], best[0], best[3]


# ------------------------------------------------------------------------------------- formas curvas
def _moments(polys: list[Polygon]):
    """Centroide y momentos de segundo orden centrales del área (agujeros restan)."""
    A = Sx = Sy = Sxx = Syy = Sxy = 0.0
    for g in polys:
        g = orient(g, 1.0)  # exterior antihorario (área +), agujeros horarios (área −)
        for ring in [g.exterior] + list(g.interiors):
            P = np.asarray(ring.coords)
            x0, y0, x1, y1 = P[:-1, 0], P[:-1, 1], P[1:, 0], P[1:, 1]
            cr = x0 * y1 - x1 * y0
            A += cr.sum() / 2
            Sx += ((x0 + x1) * cr).sum() / 6
            Sy += ((y0 + y1) * cr).sum() / 6
            Sxx += ((x0 * x0 + x0 * x1 + x1 * x1) * cr).sum() / 12
            Syy += ((y0 * y0 + y0 * y1 + y1 * y1) * cr).sum() / 12
            Sxy += ((x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * cr).sum() / 24
    if abs(A) < 1e-9:
        return None
    cx, cy = Sx / A, Sy / A
    ixx = Sxx / A - cx * cx
    iyy = Syy / A - cy * cy
    ixy = Sxy / A - cx * cy
    return (cx, cy), np.array([[ixx, ixy], [ixy, iyy]])


# ------------------------------------------------------------------------------------- análisis
def analyze(polygons, mode: str = "auto") -> Orientation:
    polys = _polys(polygons)
    if not polys:
        return Orientation(method="ninguno")
    geom = MultiPolygon(polys) if len(polys) > 1 else polys[0]
    c = geom.centroid
    center = (float(c.x), float(c.y))
    if mode == "no":
        return Orientation(0.0, "desactivado", 0.0, center)
    x0, y0, x1, y1 = geom.bounds
    size = max(x1 - x0, y1 - y0, 1e-3)
    tol = 0.05  # flecha admitida en la ventana (mm): el contorno ya viene suavizado

    rings = []
    for g in polys:
        rings.append(np.asarray(g.exterior.coords)[:-1])
        rings += [np.asarray(r.coords)[:-1] for r in g.interiors]
    edges = []
    perim = 0.0
    for P in rings:
        L = curves.ring_length(P)
        if L < 1e-3:
            continue
        perim += L
        step = float(np.clip(L / 3000.0, 0.03, 0.25))
        R = curves.resample(P, step)
        if len(R) < 8:
            continue
        edges += _straight_edges(R, step, size, tol)
    ext_perim = sum(curves.ring_length(np.asarray(g.exterior.coords)[:-1]) for g in polys)

    o = None
    if edges:
        ang, sup, used = _dominant_direction(edges)
        total_straight = sum(e[1] for e in edges)
        if sup >= max(3.0, 0.08 * ext_perim) or (sup >= 0.5 * total_straight and sup >= 0.04 * ext_perim):
            info = [{"angulo_deg": round(float(edges[i][0]), 3), "largo_mm": round(float(edges[i][1]), 2)} for i in used]
            o = Orientation(-ang, "rectas", sup / max(perim, 1e-9), center, info)
    if o is None:
        ext = np.asarray(max(polys, key=lambda g: g.area).exterior.coords)[:-1]
        if len(ext) >= 8:
            cc, r, dev = curves.fit_circle(curves.resample(ext, max(curves.ring_length(ext) / 720.0, 0.02)))
            if r > 0 and dev / r < 0.015:
                o = Orientation(0.0, "circulo", 1.0 - dev / r, center)
    if o is None:
        mom = _moments(polys)
        if mom is not None:
            (cx, cy), I = mom
            ev, evec = np.linalg.eigh(I)
            ratio = float(ev[1] / max(ev[0], 1e-12))
            if ratio >= 1.15:
                v = evec[:, 1]
                ang = float(_wrap90(math.degrees(math.atan2(v[1], v[0]))))
                o = Orientation(-ang, "eje_principal", ratio, center)
    if o is None:
        # Formas "cuadradas" sin lados rectos (lados abombados, squircle): la orientación que minimiza el
        # área de la caja. Solo si el área de la caja depende de verdad del giro (≥3 %).
        H = np.asarray(geom.convex_hull.exterior.coords)[:-1] if isinstance(geom.convex_hull, Polygon) else None
        if H is not None and len(H) >= 3:
            th = np.radians(np.arange(0.0, 90.0, 0.5))
            ct, st = np.cos(th), np.sin(th)
            X = H[:, 0:1] * ct - H[:, 1:2] * st
            Y = H[:, 0:1] * st + H[:, 1:2] * ct
            areas = (X.max(0) - X.min(0)) * (Y.max(0) - Y.min(0))
            if (areas.max() - areas.min()) / areas.max() >= 0.03:
                mrr = shapely.minimum_rotated_rectangle(geom)
                Q = np.asarray(mrr.exterior.coords)[:4]
                e = Q[1] - Q[0]
                ang = float(_wrap90(math.degrees(math.atan2(e[1], e[0]))))
                o = Orientation(-ang, "rectangulo_minimo", float(areas.max() / areas.min()), center)
    if o is None:
        o = Orientation(0.0, "ninguno", 0.0, center)

    o.angle_deg = float(_wrap90(o.angle_deg))
    if mode == "horizontal" and o.method != "circulo":
        r = affinity.rotate(geom, o.angle_deg, origin=center)
        bx0, by0, bx1, by1 = r.bounds
        if (by1 - by0) > (bx1 - bx0) * 1.02:
            o.angle_deg += -90.0 if o.angle_deg > 0 else 90.0
    o.angle_deg = float(_wrap180(o.angle_deg))
    if abs(o.angle_deg) < 0.01:
        o.angle_deg = 0.0
    return o


# ------------------------------------------------------------------------------------- aplicar
def _rot(center, angle_deg):
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    c = np.asarray(center, float)
    M = np.array([[ca, -sa], [sa, ca]])

    def f(p):
        return (np.asarray(p, float) - c) @ M.T + c

    return f


def _move(fp, angle_deg: float, center, dx: float = 0.0, dy: float = 0.0):
    f = _rot(center, angle_deg)
    t = np.array([dx, dy])

    def P(p):
        return f(p) + t

    def G(g):
        if g is None:
            return None
        g = affinity.rotate(g, angle_deg, origin=tuple(center))
        return affinity.translate(g, dx, dy) if (dx or dy) else g

    paths = []
    for rings in fp.paths:
        new_rings = []
        for segs in rings:
            ns = []
            for s in segs:
                if s[0] == "L":
                    ns.append(("L", P(s[1]), P(s[2])))
                elif s[0] == "A":  # una rotación conserva el sentido de giro y el radio
                    ns.append(("A", P(s[1]), P(s[2]), P(s[3]), s[4], s[5]))
                else:
                    ns.append(("C", P(s[1]), P(s[2]), P(s[3]), P(s[4])))
            new_rings.append(ns)
        paths.append(new_rings)
    return replace(fp, polygons=[G(g) for g in fp.polygons], paths=paths, contact=G(fp.contact),
                   inserted=[G(g) for g in fp.inserted])


def _overlaps(pieces) -> bool:
    geoms = []
    for fp in pieces:
        ps = _polys(fp.polygons)
        geoms.append(shapely.union_all(ps) if ps else None)
    for i in range(len(geoms)):
        for j in range(i + 1, len(geoms)):
            if geoms[i] is not None and geoms[j] is not None and geoms[i].distance(geoms[j]) < 1.0:
                return True
    return False


def straighten(pieces: list, mode: str = "auto") -> tuple[list, list[Orientation], bool]:
    """Gira cada pieza según su forma. Si al girar dos piezas se tocan, las reacomoda en fila.

    Devuelve (piezas giradas, orientaciones, reacomodadas)."""
    if mode not in MODES:
        mode = "auto"
    orients = [analyze(fp.polygons, mode) for fp in pieces]
    if mode == "no":
        return list(pieces), orients, False
    out = [(_move(fp, o.angle_deg, o.center) if o.angle_deg else fp) for fp, o in zip(pieces, orients)]
    relaid = False
    if len(out) > 1 and _overlaps(out) and not _overlaps(pieces):
        # Fila de izquierda a derecha (en el orden en que estaban), alineadas arriba y separadas 5 mm.
        relaid = True
        order = sorted(range(len(out)), key=lambda i: (out[i].bounds or (0, 0, 0, 0))[0])
        top = min((out[i].bounds or (0, 0, 0, 0))[1] for i in order)
        cursor = min((out[i].bounds or (0, 0, 0, 0))[0] for i in order)
        for i in order:
            b = out[i].bounds
            if b is None:
                continue
            dx, dy = cursor - b[0], top - b[1]
            out[i] = _move(out[i], 0.0, (0.0, 0.0), dx, dy)
            cursor += (b[2] - b[0]) + 5.0
    return out, orients, relaid
