"""Servidor local (FastAPI). Solo escucha en 127.0.0.1: las imágenes nunca salen del equipo."""

from __future__ import annotations

import os
import threading
import uuid
import webbrowser
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np
import shapely
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from shapely import affinity

from . import __version__, export, geometry, i18n, imaging, pipeline, report, straighten, topology
from . import profile as prof
from .calib import square
from .calib import template as T
from .pipeline import Session, to_full

STATIC = Path(__file__).parent / "static"
MAX_SESSIONS = 4

app = FastAPI(title="CalcoCad", version=__version__)
_sessions: "OrderedDict[str, Session]" = OrderedDict()
_lock = threading.Lock()


class _LanguageMiddleware:
    """Sets the language of each request (``?lang=``, then ``Accept-Language``) for ``i18n.current()``."""

    def __init__(self, asgi_app):
        self.app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        token = i18n.set_current(lang_of(request))
        try:
            await self.app(scope, receive, send)
        finally:
            i18n._current.reset(token)


app.add_middleware(_LanguageMiddleware)


def tr(key: str, **params) -> str:
    """Translate for the language of the current request."""
    return i18n.t(key, i18n.current(), **params)


def user_error(e: Exception) -> str:
    return e.message.render(i18n.current()) if isinstance(e, i18n.UserError) else str(e)


def get(sid: str) -> Session:
    with _lock:
        s = _sessions.get(sid)
        if s is None:
            raise HTTPException(404, tr("server.error.session_gone"))
        _sessions.move_to_end(sid)
        return s


# ------------------------------------------------------------------------------------ serialización
def _pts(P, tol: float = 0.35, nd: int = 1):
    P = np.asarray(P, float)
    if len(P) > 8:
        a = cv2.approxPolyDP(P.astype(np.float32).reshape(-1, 1, 2), tol, True).reshape(-1, 2)
        if len(a) >= 3:
            P = a
    return np.round(P, nd).tolist()


def _bridges(S: Session, r, res: str) -> list[dict]:
    out = []
    for b in r.gaps.bridges:
        p1, p2 = np.asarray(b.p1, float), np.asarray(b.p2, float)
        if res != "full" and b.kind != "manual":
            p1, p2 = to_full(p1, S.f), to_full(p2, S.f)
        out.append({"p1": np.round(p1, 1).tolist(), "p2": np.round(p2, 1).tolist(), "tipo": b.kind})
    return out


def state(S: Session, res: str = "preview", lang: str | None = None) -> dict:
    """Everything the interface draws. Messages are stored as keys and translated here, for ``lang``."""
    return i18n.localize(_state(S, res), lang or i18n.current())


def _state(S: Session, res: str) -> dict:
    r = S.compute(res)
    cal = S.calib
    sw = S.width()
    mpp = cal.mm_per_px() if cal else None
    tol = 0.35 / S.scale(res)
    loops = []
    for lp in r.topo.loops:
        if not lp.listed and not lp.user_set:
            continue
        ref = lp.ref if res == "full" else tuple(((np.array(lp.ref) + 0.5) / S.f - 0.5).tolist())
        area_px = lp.area_px / (S.scale(res) ** 2)
        loops.append({
            "id": lp.id, "rol": lp.role, "rol_auto": lp.auto_role, "motivo": lp.reason, "profundidad": lp.depth,
            "ref": [round(ref[0], 1), round(ref[1], 1)], "manual": lp.user_set,
            "area_mm2": round(area_px * mpp * mpp, 2) if mpp else None,
            "avisos": lp.warnings,
        })
    pieces = []
    for pr in r.pieces:
        fp = pr.final
        rings = []
        for poly in fp.polygons:
            for ring in [poly.exterior] + list(poly.interiors):
                rings.append(_pts(cal.mm_to_px(np.asarray(ring.coords)[:-1]), tol))
        b = fp.bounds
        ori = straighten.analyze(fp.polygons, S.params.straighten)
        bs = affinity.rotate(shapely.union_all(fp.polygons), ori.angle_deg, origin=ori.center).bounds if fp.polygons else None
        ref = pr.loop.ref if res == "full" else tuple(((np.array(pr.loop.ref) + 0.5) / S.f - 0.5).tolist())
        pieces.append({
            "nombre": fp.name, "lazo": pr.loop.id, "ref": [round(ref[0], 1), round(ref[1], 1)],
            "final_px": rings, "contacto_px": [_pts(c, tol) for c in pr.contact_px],
            "insertados_px": [_pts(cal.mm_to_px(np.asarray(g.exterior.coords)[:-1]), tol) for g in fp.inserted],
            "reconstruidos_px": [np.round(np.asarray(z, float), 1).tolist() for z in pr.rebuilt_px],
            "caja_mm": [round(b[2] - b[0], 2), round(b[3] - b[1], 2)] if b else None,
            "caja_enderezada_mm": [round(bs[2] - bs[0], 2), round(bs[3] - bs[1], 2)] if bs else None,
            "enderezado": ori.as_dict(),
            "area_mm2": round(sum(g.area for g in fp.polygons), 2),
            "agujeros": sum(len(g.interiors) for g in fp.polygons),
            "relleno": fp.fill,
            "snap": fp.snap_report, "avisos": fp.warnings,
        })
    calib = None
    if cal is not None:
        calib = cal.summary()
        calib["zona_px"] = _pts(cal.work_zone_px, 1.0) if cal.work_zone_px is not None else None
        calib["cuadro_px"] = cal.details.get("cuadros", {}).get(cal.details.get("convencion", "eje")) if cal.details.get("cuadros") else (
            cal.details.get("esquinas_px") if cal.level in ("esquinas", "hoja") else None)
        calib["puntos_px"] = [cal.details["p1"], cal.details["p2"]] if cal.level == "dos_puntos" else None
    return {
        "sid": S.id, "version": __version__, "res": res,
        "imagen": {"ancho": S.full_shape[1], "alto": S.full_shape[0], "nombre": S.img.name, "formato": S.img.fmt,
                   "dpi": S.img.dpi, "camara": S.img.camera, "escala_previa": S.f, "notas": S.img.notes},
        "calibracion": calib, "intentos": S.calib_log,
        "candidatos_cuadro": [{"eje": np.round(np.asarray(c["eje"], float), 1).tolist(), "lado_px": round(float(c["lado_px"]), 1)}
                              for c in (S.square_candidates
                                        if len(S.square_candidates) >= 2 and (cal is None or cal.level in ("hoja", "dos_puntos"))
                                        else [])],
        "grosor": {"mediana_px": round(sw.median_px, 2), "p25_px": round(sw.p25_px, 2), "p75_px": round(sw.p75_px, 2),
                   "mediana_mm": round(sw.median_px * mpp, 3) if mpp else None,
                   "dispersion_mm": round(sw.spread_px * mpp, 3) if mpp else None},
        "lazos": loops, "piezas": pieces,
        "abiertos": r.open_groups,
        "puentes": _bridges(S, r, res),
        "agujeros": [{"id": h.id, "tipo": h.kind, "c1": h.c1, "c2": h.c2, "medida": h.size_mm} for h in S.inserted],
        "avisos": r.warnings, "tiempos_ms": {k: round(v * 1000) for k, v in r.timings.items()},
        "parametros": {k: (list(v) if isinstance(v, tuple) else v) for k, v in vars(S.params).items()},
        "sesgo": {"mm": S.bias_profile_mm, "activo": S.params.bias_enabled, "mediciones": len(prof.load().get("mediciones", []))},
    }


def lang_of(request: Request) -> str:
    """Language of a request: ``?lang=`` first, then ``Accept-Language``, validated against the catalogs."""
    return i18n.resolve(request.query_params.get("lang"), request.headers.get("accept-language"))


# ------------------------------------------------------------------------------------ rutas
@app.get("/api/i18n")
def i18n_languages():
    return {"default": i18n.DEFAULT, "languages": i18n.languages()}


@app.get("/api/i18n/{lang}")
def i18n_catalog(lang: str):
    code = i18n.resolve(lang)
    return {"lang": code, "messages": i18n.catalog(code)}


@app.post("/api/abrir")
async def abrir(archivo: UploadFile = File(...)):
    data = await archivo.read()
    try:
        img = imaging.load_image(data, archivo.filename or "imagen")
    except Exception as e:
        raise HTTPException(400, tr("server.error.unreadable", error=e)) from e
    sid = uuid.uuid4().hex[:12]
    S = Session(img, sid)
    with _lock:
        _sessions[sid] = S
        while len(_sessions) > MAX_SESSIONS:
            _sessions.popitem(last=False)
    S.auto_calibrate()
    return state(S, "preview")


@app.get("/api/{sid}/imagen")
def imagen(sid: str):
    S = get(sid)
    if not hasattr(S, "_display"):
        S._display = imaging.encode_display(S.img)
    data, mime = S._display
    return Response(data, media_type=mime, headers={"Cache-Control": "max-age=3600"})


@app.get("/api/{sid}/estado")
def estado(sid: str, res: str = "preview"):
    return state(get(sid), "full" if res == "full" else "preview")


@app.get("/api/{sid}/mascara.png")
def mascara(sid: str, v: str = ""):
    S = get(sid)
    with S.lock:
        r = S.compute("preview")
        ink = r.topo.ink if r.topo.ink is not None else r.gaps.ink
        h, w = ink.shape
        out = np.zeros((h, w, 3), np.uint8)
        out[:] = (24, 26, 30)
        zm = S.zone_mask("preview")
        if zm is not None:
            out[~zm] = (52, 40, 30)  # zona excluida (marcadores, regla, fuera de la hoja)
        out[ink] = (235, 235, 235)
        added = r.gaps.ink & ~S.zoned_ink("preview")
        out[added & ink] = (230, 60, 200)  # tinta puesta por las uniones
        for lp in r.topo.loops:
            if lp.role == topology.ROLE_CALIB:
                x0, y0, x1, y1 = lp.bbox
                sub = r.topo.ink_labels[max(0, y0 - 4):y1 + 5, max(0, x0 - 4):x1 + 5] == lp.ring
                region = out[max(0, y0 - 4):y1 + 5, max(0, x0 - 4):x1 + 5]
                region[sub] = (240, 150, 40)
    ok, enc = cv2.imencode(".png", out[..., ::-1])
    return Response(enc.tobytes(), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/{sid}/parametros")
def parametros(sid: str, p: dict, res: str = "preview"):
    S = get(sid)
    recal = any(k in p for k in ("ref_size_mm", "square_convention")) and S.calib is not None and S.calib.level in ("auto", "clic")
    S.set_params(**p)
    if recal:
        if S.calib.level == "auto":
            S.auto_calibrate()
        elif S.l2_candidate is not None:
            S.calib_confirm_click()
    return state(S, "full" if res == "full" else "preview")


@app.post("/api/{sid}/rol")
def rol(sid: str, body: dict):
    S = get(sid)
    x, y, role = float(body["x"]), float(body["y"]), body["rol"]
    msg = None
    if role == topology.ROLE_PIECE and S.topo("preview").loop_at(*pipeline.to_res([(x, y)], S.f)[0]) is None:
        # contorno abierto: se intenta cerrar alrededor del punto con las uniones mínimas
        msg = S.close_around(x, y)
    else:
        S.set_role(x, y, role)
    out = state(S)
    if msg is not None:
        out["mensaje_rol"] = i18n.localize(msg, i18n.current())
    return out


@app.post("/api/{sid}/unir")
def unir(sid: str, body: dict):
    S = get(sid)
    S.add_bridge(body["p1"], body["p2"])
    return state(S)


@app.delete("/api/{sid}/uniones")
def borrar_uniones(sid: str):
    S = get(sid)
    S.remove_bridges()
    return state(S)


@app.post("/api/{sid}/agujero")
def agujero(sid: str, body: dict):
    S = get(sid)
    S.add_hole(body["tipo"], body["c1"], float(body["medida"]), body.get("c2"))
    return state(S)


@app.delete("/api/{sid}/agujero/{hid}")
def borrar_agujero(sid: str, hid: int):
    S = get(sid)
    S.remove_hole(hid)
    return state(S)


@app.post("/api/{sid}/calibrar/auto")
def cal_auto(sid: str):
    S = get(sid)
    S.auto_calibrate()
    return state(S)


@app.post("/api/{sid}/calibrar/clic")
def cal_clic(sid: str, body: dict):
    S = get(sid)
    res = S.calib_click(float(body["x"]), float(body["y"]))
    if res is None:
        return {"ok": False, "mensaje": tr("server.error.no_square_frame")}
    conv = S.params.square_convention
    return {"ok": True, "cuadro": np.asarray(res[conv]).tolist(), "eje": np.asarray(res["eje"]).tolist(),
            "puntaje": round(res["score"], 3), "grosor_px": round(res["grosor_px"], 2)}


@app.post("/api/{sid}/calibrar/clic/confirmar")
def cal_clic_ok(sid: str):
    S = get(sid)
    if S.calib_confirm_click() is None:
        raise HTTPException(400, tr("server.error.no_proposed_square"))
    return state(S)


@app.post("/api/{sid}/calibrar/esquinas")
def cal_esquinas(sid: str, body: dict):
    S = get(sid)
    pts = body["puntos"]
    if len(pts) != 4:
        raise HTTPException(400, tr("server.error.four_corners"))
    S.calib_corners(pts)
    return state(S)


@app.post("/api/{sid}/calibrar/dos_puntos")
def cal_dos(sid: str, body: dict):
    S = get(sid)
    try:
        S.calib_two_points(body["p1"], body["p2"], float(body["mm"]))
    except ValueError as e:
        raise HTTPException(400, user_error(e)) from e
    return state(S)


@app.post("/api/{sid}/calibrar/dpi")
def cal_dpi(sid: str, body: dict):
    S = get(sid)
    S.calib_dpi(float(body["dpi"]))
    return state(S)


@app.post("/api/{sid}/calibrar/hoja")
def cal_hoja(sid: str, body: dict):
    S = get(sid)
    custom = (float(body.get("ancho", 0)), float(body.get("alto", 0))) if body.get("tamano") == "personalizado" else None
    if S.calib_paper(body.get("tamano", "carta"), custom) is None:
        raise HTTPException(400, tr("server.error.no_sheet"))
    return state(S)


@app.post("/api/{sid}/snap")
def snap(sid: str, body: dict):
    S = get(sid)
    x, y, kind = float(body["x"]), float(body["y"]), body.get("tipo", "trazo")
    w = S.width().median_px
    if kind == "esquina":
        return square.snap_corner(S.img.gray, x, y, w)
    if kind == "marca":
        return square.snap_mark(S.img.gray, x, y, w)
    return square.snap_stroke(S.img.gray, x, y, w)


@app.post("/api/{sid}/medir")
def medir(sid: str, body: dict):
    return get(sid).measure(body["p1"], body["p2"])


@app.post("/api/{sid}/sesgo")
def sesgo(sid: str, body: dict):
    S = get(sid)
    try:
        res = S.measure_pencil_bias(float(body["x"]), float(body["y"]), body["tipo"], [float(v) for v in body["medidas"]])
    except ValueError as e:
        raise HTTPException(400, user_error(e)) from e
    out = state(S)
    out["medicion_sesgo"] = res["medicion"]
    return out


@app.delete("/api/{sid}/sesgo")
def sesgo_reset(sid: str):
    S = get(sid)
    S.reset_pencil_bias()
    return state(S)


def _selection(S: Session, piezas: str | None):
    r = S.compute("full")
    names = None if not piezas or piezas == "todas" else piezas.split(",")
    finals = [pr.final for pr in r.pieces if (names is None or pr.final.name in names) and pr.final.paths]
    if not finals:
        raise HTTPException(400, tr("server.error.nothing_to_export"))
    finals, _, _ = straighten.straighten(finals, S.params.straighten)
    return r, finals, names


def _meta(S):
    """Metadata written into the exported files: always in English, so files are the same in every language."""
    return i18n.localize({"calibracion": S.calib.label if S.calib else "", "holgura_mm": S.params.holgura_mm,
                          "modo": geometry.mode_label(S.params.mode), "orientacion": straighten.mode_label(S.params.straighten)},
                         i18n.DEFAULT)


def _stem(S):
    return Path(S.img.name or "calco").stem or "calco"


@app.get("/api/{sid}/exportar.svg")
def exp_svg(sid: str, piezas: str | None = None):
    S = get(sid)
    if S.calib is None:
        raise HTTPException(400, tr("server.error.calibrate_first"))
    _, finals, _ = _selection(S, piezas)
    svg = export.to_svg(finals, _meta(S))
    return Response(svg, media_type="image/svg+xml",
                    headers={"Content-Disposition": f'attachment; filename="{_stem(S)}.svg"'})


@app.get("/api/{sid}/exportar.dxf")
def exp_dxf(sid: str, piezas: str | None = None, estilo: str = "polilinea"):
    S = get(sid)
    if S.calib is None:
        raise HTTPException(400, tr("server.error.calibrate_first"))
    _, finals, _ = _selection(S, piezas)
    data = export.to_dxf(finals, estilo, _meta(S))
    return Response(data, media_type="application/dxf",
                    headers={"Content-Disposition": f'attachment; filename="{_stem(S)}.dxf"'})


@app.get("/api/{sid}/informe.zip")
def exp_informe(sid: str, piezas: str | None = None, estilo: str = "polilinea"):
    S = get(sid)
    if S.calib is None:
        raise HTTPException(400, tr("server.error.calibrate_first"))
    r, _, names = _selection(S, piezas)
    data = report.bundle(S, r, names, estilo, i18n.current())
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{_stem(S)}_verificacion.zip"'})


@app.get("/api/plantilla.pdf")
def plantilla(tamano: str = "carta"):
    if tamano not in T.PAPERS:
        raise HTTPException(400, tr("server.error.unknown_template"))
    return Response(T.pdf_bytes(tamano, i18n.current()), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="plantilla_calco_{tamano}.pdf"'})


@app.get("/api/perfil")
def perfil():
    return prof.load()


@app.exception_handler(Exception)
async def _err(request, exc):  # pragma: no cover - mensaje legible en la interfaz
    if isinstance(exc, HTTPException):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    return JSONResponse({"detail": i18n.t("server.error.internal", lang_of(request), error=exc)}, status_code=500)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")


def main():  # pragma: no cover
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser(description="CalcoCad: local server")
    ap.add_argument("--puerto", type=int, default=int(os.environ.get("CALCO_PUERTO", 8765)))
    ap.add_argument("--sin-navegador", action="store_true")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.puerto}/"
    if not a.sin_navegador:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"CalcoCad {__version__} at {url}  (Ctrl+C to quit)")
    uvicorn.run(app, host="127.0.0.1", port=a.puerto, log_level="warning")


if __name__ == "__main__":  # pragma: no cover
    main()
