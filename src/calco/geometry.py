"""Geometry in millimetres: smoothing that keeps sharp corners, inserted holes, pencil bias,
modes (copy / walls / literal stroke) and clearance, and the final fit to Bézier curves or primitives.

Clearance convention (positive = more play at the assembly interface):
- Copy: clearance > 0 shrinks the outer outline and enlarges the holes  → P.buffer(-h)
- Inner wall: clearance > 0 shrinks the outer outline; the wall keeps its thickness t.
- Outer wall: clearance > 0 enlarges the cavity the part goes into; the wall keeps t.
- Literal stroke: no clearance.
The pencil bias (profile) is applied before the clearance, in the same physical direction: a tracing
that came out `b` mm larger per side is corrected with P.buffer(-b).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.validation import make_valid

from . import curves
from .i18n import Msg, msg

MODES = ("replica", "inner_wall", "outer_wall", "literal")
# translation keys of the mode names (the same ones the interface shows)
MODE_LABELS = {
    "replica": "ui.mode.replica",
    "inner_wall": "ui.mode.inner_wall",
    "outer_wall": "ui.mode.outer_wall",
    "literal": "ui.mode.literal",
}


def mode_label(mode: str):
    return msg(MODE_LABELS[mode]) if mode in MODE_LABELS else mode


@dataclass
class GeomParams:
    smoothing_mm: float = 0.15
    mode: str = "replica"
    literal_edge: str = "centerline"  # centerline | interior | exterior
    wall_mm: float = 2.0
    clearance_mm: float = 0.0
    join: str = "mitre"  # mitre (sharp) | round (rounded)
    bias_mm: float = 0.0  # pencil bias already decided (0 if the profile is off)
    corner_angle_deg: float = 30.0
    sharpen_corners: bool = True
    bezier_tol_mm: float = 0.05
    output: str = "bezier"  # bezier | polyline
    snap_enabled: bool = False
    snap_tol_mm: float = 0.08
    stroke_w_mm: float = 0.5
    preview: bool = False  # preview: coarser step and no Bézier fit (only for drawing)
    px_mm: float = 0.1  # pixel size (mm) at the resolution the outline was extracted from


@dataclass
class InsertedHole:
    kind: str  # "circle" | "slot"
    c1: tuple[float, float]  # px
    size_mm: float  # diameter (circle) or width (slot)
    c2: tuple[float, float] | None = None
    id: int = 0


@dataclass
class FinalPiece:
    id: int
    loop_id: int
    name: str
    polygons: list[Polygon]  # final exportable geometry (mm)
    paths: list[list[list[tuple]]]  # per polygon: [outer, holes...] each a list of segments
    contact: Polygon | None  # contact outline before bias/clearance (mm)
    inserted: list[Polygon] = field(default_factory=list)
    snap_report: list[dict] = field(default_factory=list)
    warnings: list[Msg] = field(default_factory=list)
    fill: bool = True  # False in literal stroke mode (exported as a line)

    @property
    def bounds(self):
        if not self.polygons:
            return None
        return MultiPolygon(self.polygons).bounds if len(self.polygons) > 1 else self.polygons[0].bounds


def _join(p: GeomParams) -> dict:
    if p.join == "round":
        return {"join_style": "round", "quad_segs": 32}
    return {"join_style": "mitre", "mitre_limit": 8.0}


def _clean(g) -> list[Polygon]:
    if g is None or g.is_empty:
        return []
    if not g.is_valid:
        g = make_valid(g)
    out = []
    if isinstance(g, Polygon):
        out = [g]
    elif hasattr(g, "geoms"):
        for gg in g.geoms:
            out.extend(_clean(gg))
    return [q for q in out if isinstance(q, Polygon) and q.area > 1e-4]


def _ring_ok(P) -> bool:
    """A usable ring: at least 4 finite points, non-zero perimeter and area."""
    P = np.asarray(P, float)
    if P.ndim != 2 or len(P) < 4 or not np.isfinite(P).all():
        return False
    return curves.ring_length(P) > 1e-3 and abs(curves.signed_area(P)) > 1e-6


def process_ring(P_mm: np.ndarray, p: GeomParams, gap_mask: np.ndarray | None = None) -> tuple[np.ndarray, list[int]]:
    """Smoothing in mm that keeps corners. Returns the dense ring and the corner indices.
    `gap_mask` marks the points that come from a bridge (a pencil gap) and are re-interpolated."""
    if gap_mask is not None and gap_mask.any():
        w = max(p.stroke_w_mm, 0.1)
        P_mm = curves.fill_masked_spans(P_mm, gap_mask, win=max(0.8, 3.0 * w), straight_tol=max(0.025, 0.05 * w, 0.3 * p.px_mm),
                                        allow_corners=not p.preview, grow=0.5 * w)
    per = curves.ring_length(P_mm)
    step = float(np.clip(per / 20000.0, 0.02, 0.05))
    if p.preview:
        step = max(step, 0.08, per / 3000.0)
    R = curves.resample(P_mm, step)
    w = max(p.stroke_w_mm, 0.1)
    scale = max(0.6, 2.5 * w)
    corners = curves.detect_corners(R, step, scale, p.corner_angle_deg)
    if p.sharpen_corners and corners:
        R, corners = curves.sharpen_corners(R, corners, step, round_zone=0.8 * w, fit_len=max(0.8, 2.0 * w),
                                            max_shift=1.2 * w + 0.1, straight_tol=0.045 + 0.05 * w)
    R = curves.smooth_ring(R, corners, step, p.smoothing_mm)
    return R, corners


def ring_to_segments(P: np.ndarray, p: GeomParams, report: list | None = None) -> list[tuple]:
    """Dense final ring → path (Bézier, polyline or primitives)."""
    per = curves.ring_length(P)
    step = float(np.clip(per / 20000.0, 0.02, 0.05))
    R = curves.resample(P, step)
    # Practically exact circle (inserted hole or earlier snap): exact arcs.
    if len(R) > 20:
        c, r, dev = curves.fit_circle(R)
        if dev <= 0.004:
            ccw = curves.signed_area(R) > 0
            a = c + np.array([r, 0.0])
            b = c - np.array([r, 0.0])
            return [("A", a, b, c, r, ccw), ("A", b, a, c, r, ccw)]
    w = max(p.stroke_w_mm, 0.1)
    corners = curves.detect_corners(R, step, max(0.6, 2.5 * w), p.corner_angle_deg)
    if p.output == "polyline":
        return _polyline_segments(R, corners)
    # The geometric snap is always evaluated (to show the deviation before applying it) and only
    # applied if the user turned it on.
    segs, rep = curves.snap_primitives(R, corners, p.snap_tol_mm, min_len=max(0.5, 2 * w))
    if report is not None:
        for e in rep:
            e["candidate"] = e["applied"]
            e["applied"] = bool(e["applied"] and p.snap_enabled)
        report.extend(rep)
    if p.snap_enabled and segs is not None:
        if all(s is not None for s in segs):
            return segs
        out = []
        n = len(R)
        cs = sorted(corners)
        for (a, b), s in zip(zip(cs, cs[1:] + [cs[0] + n]), segs):
            if s is not None:
                out.append(s)
            else:
                idx = np.arange(a, b + 1) % n
                Q = R[idx]
                for cc in curves.fit_cubic(Q, curves._end_tangent(Q, True), curves._end_tangent(Q, False), p.bezier_tol_mm):
                    out.append(("C", cc[0], cc[1], cc[2], cc[3]))
        return out
    return curves.ring_to_path(R, corners, p.bezier_tol_mm)


def _polyline_segments(R: np.ndarray, corners: list[int]) -> list[tuple]:
    ring = shapely.LinearRing(R)
    simp = ring.simplify(0.01, preserve_topology=True)
    Q = np.asarray(simp.coords)[:-1]
    return [("L", Q[i], Q[(i + 1) % len(Q)]) for i in range(len(Q))]


def inserted_polygon(h: InsertedHole, to_mm) -> Polygon:
    c1 = to_mm(np.array([h.c1]))[0]
    if h.kind == "slot" and h.c2 is not None:
        c2 = to_mm(np.array([h.c2]))[0]
        return LineString([tuple(c1), tuple(c2)]).buffer(h.size_mm / 2.0, quad_segs=64, cap_style="round")
    return Point(tuple(c1)).buffer(h.size_mm / 2.0, quad_segs=96)


def apply_mode(P: Polygon, p: GeomParams) -> list[Polygon]:
    j = _join(p)
    if p.bias_mm:
        P = _union(_clean(P.buffer(-p.bias_mm, **j)))
        if P is None:
            return []
    if p.mode == "replica":
        if abs(p.clearance_mm) > 1e-9:
            return _clean(P.buffer(-p.clearance_mm, **j))
        return _clean(P)
    if p.mode == "inner_wall":
        S = P.buffer(-p.clearance_mm, **j) if abs(p.clearance_mm) > 1e-9 else P
        inner = S.buffer(-p.wall_mm, **j)
        return _clean(S.difference(inner))
    if p.mode == "outer_wall":
        C = Polygon(P.exterior)
        if abs(p.clearance_mm) > 1e-9:
            C = C.buffer(p.clearance_mm, **j)
        outer = C.buffer(p.wall_mm, **j)
        return _clean(outer.difference(C))
    return _clean(P)


def _union(polys: list[Polygon]):
    if not polys:
        return None
    if len(polys) == 1:
        return polys[0]
    return shapely.union_all(polys)


def build_piece(piece_id: int, loop_id: int, outer_mm: np.ndarray, holes_mm: list[np.ndarray],
                p: GeomParams, inserted: list[InsertedHole], to_mm, name: str = "",
                gap_masks: list[np.ndarray] | None = None) -> FinalPiece:
    warnings: list[Msg] = []
    gm = gap_masks or [None] * (1 + len(holes_mm))
    name = name or f"part_{piece_id}"
    if not _ring_ok(outer_mm):
        return FinalPiece(piece_id, loop_id, name, [], [], None, warnings=[msg("piece.warn.degenerate_small")])
    R, _ = process_ring(outer_mm, p, gm[0])
    hole_rings = [process_ring(h, p, m)[0] for h, m in zip(holes_mm, gm[1:]) if _ring_ok(h)]
    if not _ring_ok(R):
        return FinalPiece(piece_id, loop_id, name, [], [], None, warnings=[msg("piece.warn.degenerate_small")])
    contact_list = _clean(Polygon(R, [h for h in hole_rings if _ring_ok(h)]))
    if not contact_list:
        return FinalPiece(piece_id, loop_id, name or f"part_{piece_id}", [], [], None, warnings=[msg("piece.warn.degenerate")])
    contact = max(contact_list, key=lambda g: g.area)

    ins_polys = []
    for h in inserted:
        hp = inserted_polygon(h, to_mm)
        if contact.buffer(1e-6).contains(hp.centroid):
            if not contact.contains(hp):
                warnings.append(msg("piece.warn.hole_outside"))
            ins_polys.append(hp)
    base = contact
    if ins_polys:
        base = _union(_clean(contact.difference(shapely.union_all(ins_polys)))) or contact

    if p.mode == "literal":
        polys = [contact]
    else:
        polys = apply_mode(base, p)
    if not polys:
        warnings.append(msg("piece.warn.removed"))
    report: list[dict] = []
    paths = []
    if p.preview:
        return FinalPiece(piece_id, loop_id, name or f"part_{piece_id}", polys, [], contact,
                          inserted=ins_polys, snap_report=[], warnings=warnings)
    for poly in polys:
        poly = shapely.geometry.polygon.orient(poly, sign=-1.0)  # outer clockwise with Y down = counterclockwise on screen
        rings = [ring_to_segments(np.asarray(poly.exterior.coords)[:-1], p, report)]
        for it in poly.interiors:
            rings.append(ring_to_segments(np.asarray(it.coords)[:-1], p, report))
        paths.append(rings)
    fp = FinalPiece(piece_id, loop_id, name or f"part_{piece_id}", polys, paths, contact,
                    inserted=ins_polys, snap_report=report, warnings=warnings)
    return fp


def literal_piece(piece_id: int, loop_id: int, rings_mm: list[np.ndarray], p: GeomParams, name: str = "") -> FinalPiece:
    """Literal stroke: closed curves without fill (centre line or stroke edges). No clearance."""
    paths = []
    polys = []
    for r in rings_mm:
        R, _ = process_ring(r, p)
        paths.append([ring_to_segments(R, p)])
        polys.append(Polygon(R))
    return FinalPiece(piece_id, loop_id, name or f"stroke_{piece_id}", _clean(MultiPolygon(polys)) if polys else [],
                      paths, None, fill=False)


def path_to_polyline(segs: list[tuple], tol: float = 0.01) -> np.ndarray:
    return curves.flatten_path(segs, tol)


def max_path_error(segs: list[tuple], P: np.ndarray) -> float:
    return curves.path_max_dev(segs, P)


def deg(a):
    return math.degrees(a)
