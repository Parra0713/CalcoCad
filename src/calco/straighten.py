"""Automatic straightening on export.

Each part is rotated around its centroid so it sits "straight" in the SVG/DXF. The criterion adapts
to the shape, in this order:

1. Straight edges: straight sections of the outline (outer and holes) are found, each is fitted by
   total least squares and their directions are grouped modulo 90°. The group with the most length
   wins (on a tie, the one asking for the smallest rotation): those sides end up exactly horizontal
   or vertical. Works for rectangles, polygons, L-shaped parts, slots, a coin with a flat, etc.
   On a triangle or a hexagon the longest side (or family of sides) wins.
2. Circle: it has no orientation; it is not rotated.
3. Elongated curved shapes (ellipse, oval, drop, organic outline): principal axis of inertia
   horizontal or vertical; if the inertia does not decide, the minimum-area rectangle.
4. No dominant direction: not rotated.

The rotation is rigid (measurements do not change). It is applied only to what is exported: the view
over the photo stays in the original position so the tracing can be checked.

Modes: "auto" (smallest rotation, |rotation| ≤ 45°, keeps how the part was drawn), "horizontal" (also
long side horizontal) and "no".

Angle convention: part coordinates in mm with Y pointing down; a positive rotation looks
clockwise.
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
    "straight_edges": "straighten.method.edges",
    "circle": "straighten.method.circle",
    "principal_axis": "straighten.method.principal_axis",
    "min_rect": "straighten.method.min_rect",
    "none": "straighten.method.none",
    "off": "straighten.method.off",
}


def mode_label(mode: str):
    return msg(MODE_LABELS[mode]) if mode in MODE_LABELS else mode


@dataclass
class Orientation:
    angle_deg: float = 0.0  # rotation applied (Y down; positive = clockwise on screen)
    method: str = "none"
    support: float = 0.0  # fraction of the perimeter (lines) or anisotropy (curves) that supports the decision
    center: tuple[float, float] = (0.0, 0.0)
    edges: list[dict] = field(default_factory=list)  # straight sections used (angle and length), for the report

    @property
    def text(self) -> Msg:
        m = msg(METHOD_LABELS[self.method]) if self.method in METHOD_LABELS else self.method
        if abs(self.angle_deg) < 0.005:
            return msg("straighten.text.none", method=m)
        direction = msg("straighten.dir.cw") if self.angle_deg > 0 else msg("straighten.dir.ccw")
        return msg("straighten.text.rotated", deg=f"{abs(self.angle_deg):.2f}", dir=direction, method=m)

    def as_dict(self) -> dict:
        return {"rotation_deg": round(self.angle_deg, 3), "method": self.method, "text": self.text,
                "backing": round(self.support, 3)}


def _wrap90(a):
    """Angle (degrees) brought into (-45, 45]."""
    return -((-np.asarray(a, float) + 45.0) % 90.0 - 45.0)


def _wrap180(a):
    return -((-np.asarray(a, float) + 90.0) % 180.0 - 90.0)


def _polys(polygons) -> list[Polygon]:
    return [g for g in polygons if isinstance(g, Polygon) and not g.is_empty and g.area > 1e-6]


# ------------------------------------------------------------------------------------- straight edges
def _straight_edges(R: np.ndarray, step: float, size: float, tol: float) -> list[tuple[float, float, float]]:
    """Straight sections of a closed ring resampled at step `step`. Returns (angle°, length, rms)."""
    n = len(R)
    h = float(np.clip(0.1 * size, 1.5, 8.0))
    k = max(2, int(round(h / step)))
    if n < 2 * k + 3:
        return []
    # Smoothed copy (moving average of ~0.5 mm) only to decide what is straight; the fit uses R.
    m = max(1, int(round(0.25 / step)))
    ker = np.ones(2 * m + 1) / (2 * m + 1)
    Rs = np.stack([np.convolve(np.r_[R[-m:, i], R[:, i], R[:m, i]], ker, "valid") for i in range(2)], axis=1)
    prev = np.roll(Rs, k, axis=0)
    nxt = np.roll(Rs, -k, axis=0)
    chord = nxt - prev
    cl = np.linalg.norm(chord, axis=1)
    cl = np.maximum(cl, 1e-9)
    # sag: distance from the middle point to the chord joining R[i-k] and R[i+k]
    sag = np.abs(chord[:, 0] * (Rs[:, 1] - prev[:, 1]) - chord[:, 1] * (Rs[:, 0] - prev[:, 0])) / cl
    straight = (sag < tol) & (cl > 1.6 * k * step)  # no corner or backtracking inside the window
    if straight.all():  # ring "straight" along its whole length: not a useful closed shape
        return []
    if not straight.any():
        return []
    # walk the contiguous sections (circular)
    start = int(np.argmin(straight))  # start at a point that is not straight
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
    """Direction (mod 90°) with the most length of straight sides. Returns (angle, length, indices)."""
    a = _wrap90([e[0] for e in edges])
    w = np.array([e[1] for e in edges])
    best = None
    for j in range(len(edges)):
        near = np.abs(_wrap90(a - a[j])) < 2.0
        sup = float(w[near].sum())
        # circular mean in the 4θ domain (period 90°) of the supporting sides
        th = np.radians(4 * a[near])
        mean = math.degrees(math.atan2((w[near] * np.sin(th)).sum(), (w[near] * np.cos(th)).sum())) / 4.0
        cand = (sup, -abs(mean), mean, np.flatnonzero(near).tolist())
        if best is None or cand[0] > best[0] * 1.1 or (cand[0] >= best[0] / 1.1 and cand[1] > best[1]):
            best = cand
    return best[2], best[0], best[3]


# ------------------------------------------------------------------------------------- curved shapes
def _moments(polys: list[Polygon]):
    """Centroid and central second-order moments of the area (holes subtract)."""
    A = Sx = Sy = Sxx = Syy = Sxy = 0.0
    for g in polys:
        g = orient(g, 1.0)  # outer counterclockwise (area +), holes clockwise (area −)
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


# ------------------------------------------------------------------------------------- analysis
def analyze(polygons, mode: str = "auto") -> Orientation:
    polys = _polys(polygons)
    if not polys:
        return Orientation(method="none")
    geom = MultiPolygon(polys) if len(polys) > 1 else polys[0]
    c = geom.centroid
    center = (float(c.x), float(c.y))
    if mode == "no":
        return Orientation(0.0, "off", 0.0, center)
    x0, y0, x1, y1 = geom.bounds
    size = max(x1 - x0, y1 - y0, 1e-3)
    tol = 0.05  # sag allowed within the window (mm): the outline is already smoothed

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
            info = [{"angle_deg": round(float(edges[i][0]), 3), "length_mm": round(float(edges[i][1]), 2)} for i in used]
            o = Orientation(-ang, "straight_edges", sup / max(perim, 1e-9), center, info)
    if o is None:
        ext = np.asarray(max(polys, key=lambda g: g.area).exterior.coords)[:-1]
        if len(ext) >= 8:
            cc, r, dev = curves.fit_circle(curves.resample(ext, max(curves.ring_length(ext) / 720.0, 0.02)))
            if r > 0 and dev / r < 0.015:
                o = Orientation(0.0, "circle", 1.0 - dev / r, center)
    if o is None:
        mom = _moments(polys)
        if mom is not None:
            (cx, cy), I = mom
            ev, evec = np.linalg.eigh(I)
            ratio = float(ev[1] / max(ev[0], 1e-12))
            if ratio >= 1.15:
                v = evec[:, 1]
                ang = float(_wrap90(math.degrees(math.atan2(v[1], v[0]))))
                o = Orientation(-ang, "principal_axis", ratio, center)
    if o is None:
        # "Square" shapes without straight sides (bulging sides, squircle): the orientation that minimises the
        # box area. Only if the box area really depends on the rotation (≥3 %).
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
                o = Orientation(-ang, "min_rect", float(areas.max() / areas.min()), center)
    if o is None:
        o = Orientation(0.0, "none", 0.0, center)

    o.angle_deg = float(_wrap90(o.angle_deg))
    if mode == "horizontal" and o.method != "circle":
        r = affinity.rotate(geom, o.angle_deg, origin=center)
        bx0, by0, bx1, by1 = r.bounds
        if (by1 - by0) > (bx1 - bx0) * 1.02:
            o.angle_deg += -90.0 if o.angle_deg > 0 else 90.0
    o.angle_deg = float(_wrap180(o.angle_deg))
    if abs(o.angle_deg) < 0.01:
        o.angle_deg = 0.0
    return o


# ------------------------------------------------------------------------------------- apply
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
                elif s[0] == "A":  # a rotation keeps the arc direction and the radius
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
    """Rotate each part according to its shape. If two parts touch after rotating, lay them out in a row.

    Returns (rotated parts, orientations, relaid)."""
    if mode not in MODES:
        mode = "auto"
    orients = [analyze(fp.polygons, mode) for fp in pieces]
    if mode == "no":
        return list(pieces), orients, False
    out = [(_move(fp, o.angle_deg, o.center) if o.angle_deg else fp) for fp, o in zip(pieces, orients)]
    relaid = False
    if len(out) > 1 and _overlaps(out) and not _overlaps(pieces):
        # Row from left to right (in their original order), aligned at the top and 5 mm apart.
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
