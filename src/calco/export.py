"""Export to SVG (user units = mm) and DXF (units declared as mm).

SVG
  - width/height in mm and a viewBox with the same figures → 1 user unit = 1 mm.
  - Origin: top left corner of the drawing, Y axis pointing down (SVG convention).
  - One closed <path> per part, fill-rule="evenodd", solid fill without stroke.
DXF
  - $INSUNITS = 4 (mm), $MEASUREMENT = 1 (metric).
  - Origin: bottom left corner of the drawing, Y axis pointing up (CAD convention).
    The drawing looks the same as the SVG (it is not mirrored).
  - By default a closed LWPOLYLINE (exact lines and arcs with "bulge", Bézier curves flattened to 0.005 mm).
    "spline" option: each section as LINE / ARC / SPLINE with matching ends.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass

import numpy as np

from . import __version__, curves
from .geometry import FinalPiece

MARGIN_MM = 2.0


@dataclass
class Frame:
    minx: float
    miny: float
    maxx: float
    maxy: float

    @property
    def width(self):
        return self.maxx - self.minx + 2 * MARGIN_MM

    @property
    def height(self):
        return self.maxy - self.miny + 2 * MARGIN_MM

    def svg(self, p):
        return (p[0] - self.minx + MARGIN_MM, p[1] - self.miny + MARGIN_MM)

    def dxf(self, p):
        return (p[0] - self.minx + MARGIN_MM, self.maxy - p[1] + MARGIN_MM)


def frame_for(pieces: list[FinalPiece]) -> Frame:
    xs, ys = [], []
    for fp in pieces:
        for rings in fp.paths:
            for segs in rings:
                F = curves.flatten_path(segs, 0.02)
                if len(F):
                    xs += [F[:, 0].min(), F[:, 0].max()]
                    ys += [F[:, 1].min(), F[:, 1].max()]
    if not xs:
        return Frame(0, 0, 10, 10)
    return Frame(min(xs), min(ys), max(xs), max(ys))


def _f(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _arc_sweep(s):
    p0, p1, c, _r, ccw = s[1], s[2], s[3], s[4], s[5]
    a0 = math.atan2(p0[1] - c[1], p0[0] - c[0])
    a1 = math.atan2(p1[1] - c[1], p1[0] - c[0])
    d = a1 - a0
    if ccw:
        while d <= 0:
            d += 2 * math.pi
    else:
        while d >= 0:
            d -= 2 * math.pi
    return d


def svg_path_d(rings: list[list[tuple]], fr: Frame) -> str:
    parts = []
    for segs in rings:
        if not segs:
            continue
        x0, y0 = fr.svg(segs[0][1])
        parts.append(f"M{_f(x0)} {_f(y0)}")
        for s in segs:
            if s[0] == "L":
                x, y = fr.svg(s[2])
                parts.append(f"L{_f(x)} {_f(y)}")
            elif s[0] == "A":
                d = _arc_sweep(s)
                large = 1 if abs(d) > math.pi else 0
                sweep = 1 if d > 0 else 0  # with Y down, increasing angle = sweep 1
                x, y = fr.svg(s[2])
                parts.append(f"A{_f(s[4])} {_f(s[4])} 0 {large} {sweep} {_f(x)} {_f(y)}")
            else:
                c1, c2, p = fr.svg(s[2]), fr.svg(s[3]), fr.svg(s[4])
                parts.append(f"C{_f(c1[0])} {_f(c1[1])} {_f(c2[0])} {_f(c2[1])} {_f(p[0])} {_f(p[1])}")
        parts.append("Z")
    return " ".join(parts)


def to_svg(pieces: list[FinalPiece], meta: dict | None = None) -> str:
    fr = frame_for(pieces)
    W, H = fr.width, fr.height
    meta = meta or {}
    desc = "; ".join(f"{k}={v}" for k, v in meta.items())
    out = io.StringIO()
    out.write('<?xml version="1.0" encoding="UTF-8"?>\n')
    out.write(f"<!-- CalcoCad {__version__}. User units = mm. Origin top left, Y pointing down. -->\n")
    out.write(f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{_f(W)}mm" height="{_f(H)}mm" '
              f'viewBox="0 0 {_f(W)} {_f(H)}">\n')
    out.write(f"  <desc>{_xml(desc)}</desc>\n")
    for fp in pieces:
        d = " ".join(svg_path_d(rings, fr) for rings in fp.paths)
        if not d:
            continue
        if fp.fill:
            out.write(f'  <path id="{_xml(fp.name)}" d="{d}" fill="#000000" fill-rule="evenodd" stroke="none"/>\n')
        else:
            out.write(f'  <path id="{_xml(fp.name)}" d="{d}" fill="none" stroke="#000000" stroke-width="0.1"/>\n')
    out.write("</svg>\n")
    return out.getvalue()


def _xml(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def to_dxf(pieces: list[FinalPiece], style: str = "polyline", meta: dict | None = None) -> bytes:
    import ezdxf
    from ezdxf.math import Bezier4P, Vec3, bezier_to_bspline

    fr = frame_for(pieces)
    doc = ezdxf.new("R2010", setup=False)
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LUNITS"] = 2
    doc.header["$EXTMIN"] = (0, 0, 0)
    doc.header["$EXTMAX"] = (fr.width, fr.height, 0)
    msp = doc.modelspace()
    for i, fp in enumerate(pieces):
        layer = fp.name.upper().replace(" ", "_")
        if layer not in doc.layers:
            doc.layers.add(layer, color=(i % 6) + 1)
        attribs = {"layer": layer}
        for rings in fp.paths:
            for segs in rings:
                if not segs:
                    continue
                if style == "spline":
                    _dxf_entities(msp, segs, fr, attribs, Bezier4P, Vec3, bezier_to_bspline)
                else:
                    msp.add_lwpolyline(_lwpoly_points(segs, fr), format="xyb", close=True, dxfattribs=attribs)
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _lwpoly_points(segs, fr: Frame):
    pts = []
    for s in segs:
        x, y = fr.dxf(s[1])
        if s[0] == "L":
            pts.append((x, y, 0.0))
        elif s[0] == "A":
            d = _arc_sweep(s)
            # Flipping Y flips the direction: increasing angle with Y down = clockwise with Y up.
            bulge = -math.tan(d / 4.0)
            pts.append((x, y, bulge))
        else:
            ctrl = np.array(s[1:5])
            ln = sum(np.linalg.norm(ctrl[k + 1] - ctrl[k]) for k in range(3))
            n = int(min(300, max(4, math.ceil(math.sqrt(ln / 0.005)))))
            t = np.linspace(0, 1, n, endpoint=False)
            P = curves._bez(ctrl, t)
            for q in P:
                xx, yy = fr.dxf(q)
                pts.append((xx, yy, 0.0))
    return pts


def _dxf_entities(msp, segs, fr: Frame, attribs, Bezier4P, Vec3, bezier_to_bspline):
    run = []

    def flush():
        if run:
            bs = bezier_to_bspline(run)
            sp = msp.add_spline(dxfattribs=attribs)
            sp.apply_construction_tool(bs)
            run.clear()

    for s in segs:
        if s[0] == "C":
            pts = [Vec3(*fr.dxf(p), 0) for p in s[1:5]]
            run.append(Bezier4P(pts))
            continue
        flush()
        if s[0] == "L":
            msp.add_line(fr.dxf(s[1]), fr.dxf(s[2]), dxfattribs=attribs)
        else:
            c = fr.dxf(s[3])
            a0 = fr.dxf(s[1])
            a1 = fr.dxf(s[2])
            ang0 = math.degrees(math.atan2(a0[1] - c[1], a0[0] - c[0]))
            ang1 = math.degrees(math.atan2(a1[1] - c[1], a1[0] - c[0]))
            d = _arc_sweep(s)
            if d > 0:  # increasing with Y down → clockwise with Y up: ARC (always counterclockwise) from a1 to a0
                msp.add_arc(c, s[4], ang1, ang0, dxfattribs=attribs)
            else:
                msp.add_arc(c, s[4], ang0, ang1, dxfattribs=attribs)
    flush()
