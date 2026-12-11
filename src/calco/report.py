"""Check report: an image with the outlines drawn over the photo and a file with every figure that
determines the result (calibration, uncertainty, stroke width, parameters, pencil bias and
clearance)."""

from __future__ import annotations

import io
import json
import time
import zipfile

import cv2
import numpy as np

from . import __version__, export, geometry, i18n, straighten
from .i18n import msg


def overlay_png(session, result, max_side: int = 3000) -> bytes:
    img = session.img.rgb
    h, w = img.shape[:2]
    s = min(1.0, max_side / max(h, w))
    out = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img.copy()
    out = cv2.cvtColor(out, cv2.COLOR_RGB2BGR)
    out = (out.astype(np.float32) * 0.85 + 255 * 0.15).astype(np.uint8)  # lighten so the lines stand out
    th = 1

    def poly(P, col, t=th, closed=True):
        q = (np.asarray(P, float) + 0.5) * s - 0.5
        cv2.polylines(out, [np.round(q * 16).astype(np.int32)], closed, col, t, cv2.LINE_AA, shift=4)

    cal = session.calib
    for pr in result.pieces:
        for rings in pr.final.paths:
            for segs in rings:
                F = geometry.path_to_polyline(segs, 0.02)
                if len(F):
                    poly(cal.mm_to_px(F), (136, 124, 14))  # teal: exported geometry
        for seg in pr.rebuilt_px:
            poly(seg, (0, 160, 245), t=th + 1, closed=False)  # amber: rebuilt sections
        x, y = pr.loop.ref
        cv2.putText(out, pr.final.name, (int(x * s) + 6, int(y * s)), cv2.FONT_HERSHEY_SIMPLEX, 0.5 + s, (40, 40, 40), th, cv2.LINE_AA)
    sq = cal.details.get("squares") if cal else None
    if sq:
        poly(np.array(sq.get(cal.details.get("convention", "centerline"), sq["centerline"])), (200, 90, 20))
    if cal is not None and cal.work_zone_px is not None:
        poly(cal.work_zone_px, (200, 90, 20), t=max(1, th // 2))
    ok, enc = cv2.imencode(".png", out)
    return enc.tobytes()


def data(session, result, orients: dict | None = None) -> dict:
    cal = session.calib
    sw = session.width()
    mpp = cal.mm_per_px() if cal else None
    p = session.params
    pieces = []
    for pr in result.pieces:
        fp = pr.final
        b = fp.bounds
        o = (orients or {}).get(fp.name)
        pieces.append({
            "name": fp.name,
            "area_mm2": round(sum(g.area for g in fp.polygons), 3),
            "box_mm": [round(b[2] - b[0], 3), round(b[3] - b[1], 3)] if b else None,
            "holes": sum(len(g.interiors) for g in fp.polygons),
            "straightening": o[0].as_dict() if o else None,
            "exported_box_mm": o[1] if o else None,
            "straight_sides_used": o[0].edges if o else [],
            "inserted_holes": len(fp.inserted),
            "rebuilt_sections": len(pr.rebuilt_px),
            "snap": [e for e in fp.snap_report if e.get("applied")],
            "warnings": fp.warnings,
        })
    return {
        "program": msg("report.program", version=__version__),
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "image": {"name": session.img.name, "width_px": session.img.gray.shape[1], "height_px": session.img.gray.shape[0],
                   "format": session.img.fmt, "metadata_dpi": session.img.dpi, "camera": session.img.camera},
        "calibration": cal.summary() if cal else None,
        "calibration_attempts": session.calib_log,
        "stroke_width": {"median_px": round(sw.median_px, 2), "p25_px": round(sw.p25_px, 2), "p75_px": round(sw.p75_px, 2),
                         "median_mm": round(sw.median_px * mpp, 3) if mpp else None,
                         "spread_mm": round(sw.spread_px * mpp, 3) if mpp else None},
        "params": {k: (list(v) if isinstance(v, tuple) else v) for k, v in vars(p).items()},
        "pencil_bias_mm": session.bias_profile_mm if p.bias_enabled else 0.0,
        "clearance_mm": p.clearance_mm if p.mode != "literal" else 0.0,
        "mode": geometry.mode_label(p.mode),
        "clearance_convention": msg("report.clearance_convention"),
        "export_orientation": straighten.mode_label(p.straighten),
        "joins": [{"p1": list(map(float, b.p1)), "p2": list(map(float, b.p2)), "type": b.kind} for b in result.gaps.bridges],
        "pieces": pieces,
        "warnings": result.warnings,
        "precision_note": msg("report.precision_note"),
    }


def to_text(d: dict, lang: str = i18n.DEFAULT) -> str:
    """Plain-text report in ``lang`` (``d`` may still hold untranslated messages)."""
    d = i18n.localize(d, lang)

    def tr(key, **params):
        return i18n.t(key, lang, **params)

    cal = d.get("calibration") or {}
    lines = [
        d["program"], d["date"], "",
        tr("report.image", name=d["image"]["name"], w=d["image"]["width_px"], h=d["image"]["height_px"]),
        tr("report.calibration", label=cal.get("label", "—"), mpp=f"{cal.get('mm_per_px', 0):.5f}"),
        tr("report.uncertainty", unc=f"{cal.get('uncertainty_100mm', 0):.3f}"),
        tr("report.confidence", conf=f"{cal.get('confidence', 0):.2f}"),
        tr("report.stroke", mm=d["stroke_width"]["median_mm"], spread=d["stroke_width"]["spread_mm"]),
        tr("report.orientation", mode=d["export_orientation"]),
        tr("report.mode_line", mode=d["mode"], clr=f"{d['clearance_mm']:+.2f}", bias=f"{d['pencil_bias_mm']:+.3f}"),
        "", tr("report.pieces"),
    ]
    for p in d["pieces"]:
        cj = p["box_mm"] or [0, 0]
        ce = p.get("exported_box_mm") or cj
        lines.append("  " + tr("report.piece_line", name=p["name"], w=f"{ce[0]:.2f}", h=f"{ce[1]:.2f}",
                                area=f"{p['area_mm2']:.1f}", holes=p["holes"], rebuilt=p["rebuilt_sections"]))
        if p.get("straightening"):
            lines.append("    " + tr("report.piece_orientation", text=p["straightening"]["text"]))
        for a in p["warnings"]:
            lines.append("    " + tr("report.piece_warning", text=a))
    if d.get("warnings"):
        lines += ["", tr("report.warnings")] + [f"  - {a}" for a in d["warnings"]]
    if cal.get("warnings"):
        lines += ["", tr("report.calib_warnings")] + [f"  - {a}" for a in cal["warnings"]]
    lines += ["", d["precision_note"]]
    return "\n".join(lines)


def bundle(session, result, pieces: list | None = None, dxf_style: str = "polyline", lang: str = i18n.DEFAULT) -> bytes:
    """ZIP with the SVG, the DXF, the check image and the report (text and JSON) in ``lang``."""
    finals = [pr.final for pr in result.pieces if (pieces is None or pr.final.name in pieces) and pr.final.paths]
    finals, orients, relaid = straighten.straighten(finals, session.params.straighten)
    by_name = {}
    for fp, o in zip(finals, orients):
        b = fp.bounds
        by_name[fp.name] = (o, [round(b[2] - b[0], 3), round(b[3] - b[1], 3)] if b else None)
    d = data(session, result, by_name)
    if relaid:
        d["warnings"] = list(d["warnings"]) + [msg("report.relaid")]
    # the exported files carry English metadata in every language (see server._meta)
    meta = i18n.localize({"calibration": (session.calib.label if session.calib else ""), "clearance_mm": d["clearance_mm"],
                          "bias_mm": d["pencil_bias_mm"], "mode": d["mode"], "orientation": d["export_orientation"]},
                         i18n.DEFAULT)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("pieces.svg", export.to_svg(finals, meta))
        z.writestr("pieces.dxf", export.to_dxf(finals, dxf_style, meta))
        z.writestr("check.png", overlay_png(session, result))
        z.writestr("report.json", json.dumps(i18n.localize(d, lang), ensure_ascii=False, indent=2, default=float))
        z.writestr("report.txt", to_text(d, lang))
    return buf.getvalue()
