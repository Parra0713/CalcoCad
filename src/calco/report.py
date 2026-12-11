"""Informe de verificación: imagen con los contornos superpuestos a la foto y un archivo con todos los
datos que determinan el resultado (calibración, incertidumbre, grosor de trazo, parámetros, sesgo y
holgura)."""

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
    out = (out.astype(np.float32) * 0.85 + 255 * 0.15).astype(np.uint8)  # aclarar para que resalten las líneas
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
                    poly(cal.mm_to_px(F), (136, 124, 14))  # verde azulado: geometría exportada
        for seg in pr.rebuilt_px:
            poly(seg, (0, 160, 245), t=th + 1, closed=False)  # ámbar: tramos reconstruidos
        x, y = pr.loop.ref
        cv2.putText(out, pr.final.name, (int(x * s) + 6, int(y * s)), cv2.FONT_HERSHEY_SIMPLEX, 0.5 + s, (40, 40, 40), th, cv2.LINE_AA)
    sq = cal.details.get("cuadros") if cal else None
    if sq:
        poly(np.array(sq.get(cal.details.get("convencion", "eje"), sq["eje"])), (200, 90, 20))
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
            "nombre": fp.name,
            "area_mm2": round(sum(g.area for g in fp.polygons), 3),
            "caja_mm": [round(b[2] - b[0], 3), round(b[3] - b[1], 3)] if b else None,
            "agujeros": sum(len(g.interiors) for g in fp.polygons),
            "enderezado": o[0].as_dict() if o else None,
            "caja_exportada_mm": o[1] if o else None,
            "lados_rectos_usados": o[0].edges if o else [],
            "agujeros_insertados": len(fp.inserted),
            "tramos_reconstruidos": len(pr.rebuilt_px),
            "snap": [e for e in fp.snap_report if e.get("aplicado")],
            "avisos": fp.warnings,
        })
    return {
        "programa": msg("report.program", version=__version__),
        "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
        "imagen": {"nombre": session.img.name, "ancho_px": session.img.gray.shape[1], "alto_px": session.img.gray.shape[0],
                   "formato": session.img.fmt, "dpi_metadatos": session.img.dpi, "camara": session.img.camera},
        "calibracion": cal.summary() if cal else None,
        "intentos_de_calibracion": session.calib_log,
        "grosor_trazo": {"mediana_px": round(sw.median_px, 2), "p25_px": round(sw.p25_px, 2), "p75_px": round(sw.p75_px, 2),
                         "mediana_mm": round(sw.median_px * mpp, 3) if mpp else None,
                         "dispersion_mm": round(sw.spread_px * mpp, 3) if mpp else None},
        "parametros": {k: (list(v) if isinstance(v, tuple) else v) for k, v in vars(p).items()},
        "sesgo_lapiz_mm": session.bias_profile_mm if p.bias_enabled else 0.0,
        "holgura_mm": p.holgura_mm if p.mode != "literal" else 0.0,
        "modo": geometry.mode_label(p.mode),
        "convencion_holgura": msg("report.clearance_convention"),
        "orientacion_al_exportar": straighten.mode_label(p.straighten),
        "uniones": [{"p1": list(map(float, b.p1)), "p2": list(map(float, b.p2)), "tipo": b.kind} for b in result.gaps.bridges],
        "piezas": pieces,
        "avisos": result.warnings,
        "nota_precision": msg("report.precision_note"),
    }


def to_text(d: dict, lang: str = i18n.DEFAULT) -> str:
    """Plain-text report in ``lang`` (``d`` may still hold untranslated messages)."""
    d = i18n.localize(d, lang)

    def tr(key, **params):
        return i18n.t(key, lang, **params)

    cal = d.get("calibracion") or {}
    lines = [
        d["programa"], d["fecha"], "",
        tr("report.image", name=d["imagen"]["nombre"], w=d["imagen"]["ancho_px"], h=d["imagen"]["alto_px"]),
        tr("report.calibration", label=cal.get("etiqueta", "—"), mpp=f"{cal.get('mm_por_px', 0):.5f}"),
        tr("report.uncertainty", unc=f"{cal.get('incertidumbre_100mm', 0):.3f}"),
        tr("report.confidence", conf=f"{cal.get('confianza', 0):.2f}"),
        tr("report.stroke", mm=d["grosor_trazo"]["mediana_mm"], spread=d["grosor_trazo"]["dispersion_mm"]),
        tr("report.orientation", mode=d["orientacion_al_exportar"]),
        tr("report.mode_line", mode=d["modo"], clr=f"{d['holgura_mm']:+.2f}", bias=f"{d['sesgo_lapiz_mm']:+.3f}"),
        "", tr("report.pieces"),
    ]
    for p in d["piezas"]:
        cj = p["caja_mm"] or [0, 0]
        ce = p.get("caja_exportada_mm") or cj
        lines.append("  " + tr("report.piece_line", name=p["nombre"], w=f"{ce[0]:.2f}", h=f"{ce[1]:.2f}",
                                area=f"{p['area_mm2']:.1f}", holes=p["agujeros"], rebuilt=p["tramos_reconstruidos"]))
        if p.get("enderezado"):
            lines.append("    " + tr("report.piece_orientation", text=p["enderezado"]["texto"]))
        for a in p["avisos"]:
            lines.append("    " + tr("report.piece_warning", text=a))
    if d.get("avisos"):
        lines += ["", tr("report.warnings")] + [f"  - {a}" for a in d["avisos"]]
    if cal.get("avisos"):
        lines += ["", tr("report.calib_warnings")] + [f"  - {a}" for a in cal["avisos"]]
    lines += ["", d["nota_precision"]]
    return "\n".join(lines)


def bundle(session, result, pieces: list | None = None, dxf_style: str = "polilinea", lang: str = i18n.DEFAULT) -> bytes:
    """ZIP with the SVG, the DXF, the check image and the report (text and JSON) in ``lang``."""
    finals = [pr.final for pr in result.pieces if (pieces is None or pr.final.name in pieces) and pr.final.paths]
    finals, orients, relaid = straighten.straighten(finals, session.params.straighten)
    by_name = {}
    for fp, o in zip(finals, orients):
        b = fp.bounds
        by_name[fp.name] = (o, [round(b[2] - b[0], 3), round(b[3] - b[1], 3)] if b else None)
    d = data(session, result, by_name)
    if relaid:
        d["avisos"] = list(d["avisos"]) + [msg("report.relaid")]
    # the exported files carry English metadata in every language (see server._meta)
    meta = i18n.localize({"calibracion": (session.calib.label if session.calib else ""), "holgura_mm": d["holgura_mm"],
                          "sesgo_mm": d["sesgo_lapiz_mm"], "modo": d["modo"], "orientacion": d["orientacion_al_exportar"]},
                         i18n.DEFAULT)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("piezas.svg", export.to_svg(finals, meta))
        z.writestr("piezas.dxf", export.to_dxf(finals, dxf_style, meta))
        z.writestr("verificacion.png", overlay_png(session, result))
        z.writestr("informe.json", json.dumps(i18n.localize(d, lang), ensure_ascii=False, indent=2, default=float))
        z.writestr("informe.txt", to_text(d, lang))
    return buf.getvalue()
