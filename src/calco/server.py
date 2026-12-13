"""Local server (FastAPI). It only listens on 127.0.0.1: images never leave the computer."""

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


# ------------------------------------------------------------------------------------ serialization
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
        out.append({"p1": np.round(p1, 1).tolist(), "p2": np.round(p2, 1).tolist(), "type": b.kind})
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
            "id": lp.id, "role": lp.role, "auto_role": lp.auto_role, "reason": lp.reason, "depth": lp.depth,
            "ref": [round(ref[0], 1), round(ref[1], 1)], "manual": lp.user_set,
            "area_mm2": round(area_px * mpp * mpp, 2) if mpp else None,
            "warnings": lp.warnings,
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
            "name": fp.name, "loop": pr.loop.id, "ref": [round(ref[0], 1), round(ref[1], 1)],
            "final_px": rings, "contact_px": [_pts(c, tol) for c in pr.contact_px],
            "inserted_px": [_pts(cal.mm_to_px(np.asarray(g.exterior.coords)[:-1]), tol) for g in fp.inserted],
            "rebuilt_px": [np.round(np.asarray(z, float), 1).tolist() for z in pr.rebuilt_px],
            "box_mm": [round(b[2] - b[0], 2), round(b[3] - b[1], 2)] if b else None,
            "straightened_box_mm": [round(bs[2] - bs[0], 2), round(bs[3] - bs[1], 2)] if bs else None,
            "straightening": ori.as_dict(),
            "area_mm2": round(sum(g.area for g in fp.polygons), 2),
            "holes": sum(len(g.interiors) for g in fp.polygons),
            "fill": fp.fill,
            "snap": fp.snap_report, "warnings": fp.warnings,
        })
    calib = None
    if cal is not None:
        calib = cal.summary()
        calib["zone_px"] = _pts(cal.work_zone_px, 1.0) if cal.work_zone_px is not None else None
        calib["square_px"] = cal.details.get("squares", {}).get(cal.details.get("convention", "centerline")) if cal.details.get("squares") else (
            cal.details.get("corners_px") if cal.level in ("corners", "sheet") else None)
        calib["points_px"] = [cal.details["p1"], cal.details["p2"]] if cal.level == "two_points" else None
    return {
        "sid": S.id, "version": __version__, "res": res,
        "image": {"width": S.full_shape[1], "height": S.full_shape[0], "name": S.img.name, "format": S.img.fmt,
                   "dpi": S.img.dpi, "camera": S.img.camera, "preview_scale": S.f, "notes": S.img.notes},
        "calibration": calib, "attempts": S.calib_log,
        "square_candidates": [{"centerline": np.round(np.asarray(c["centerline"], float), 1).tolist(), "side_px": round(float(c["side_px"]), 1)}
                              for c in (S.square_candidates
                                        if len(S.square_candidates) >= 2 and (cal is None or cal.level in ("sheet", "two_points"))
                                        else [])],
        "stroke_width": {"median_px": round(sw.median_px, 2), "p25_px": round(sw.p25_px, 2), "p75_px": round(sw.p75_px, 2),
                   "median_mm": round(sw.median_px * mpp, 3) if mpp else None,
                   "spread_mm": round(sw.spread_px * mpp, 3) if mpp else None},
        "loops": loops, "pieces": pieces,
        "open": r.open_groups,
        "bridges": _bridges(S, r, res),
        "holes": [{"id": h.id, "type": h.kind, "c1": h.c1, "c2": h.c2, "size": h.size_mm} for h in S.inserted],
        "warnings": r.warnings, "timings_ms": {k: round(v * 1000) for k, v in r.timings.items()},
        "params": {k: (list(v) if isinstance(v, tuple) else v) for k, v in vars(S.params).items()},
        "bias": {"mm": S.bias_profile_mm, "enabled": S.params.bias_enabled, "measurements": len(prof.load().get("measurements", []))},
    }


def lang_of(request: Request) -> str:
    """Language of a request: ``?lang=`` first, then ``Accept-Language``, validated against the catalogs."""
    return i18n.resolve(request.query_params.get("lang"), request.headers.get("accept-language"))


# ------------------------------------------------------------------------------------ routes
@app.get("/api/i18n")
def i18n_languages():
    return {"default": i18n.DEFAULT, "languages": i18n.languages()}


@app.get("/api/i18n/{lang}")
def i18n_catalog(lang: str):
    code = i18n.resolve(lang)
    return {"lang": code, "messages": i18n.catalog(code)}


@app.post("/api/open")
async def api_open(file: UploadFile = File(...)):
    data = await file.read()
    try:
        img = imaging.load_image(data, file.filename or "image")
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


@app.get("/api/{sid}/image")
def api_image(sid: str):
    S = get(sid)
    if not hasattr(S, "_display"):
        S._display = imaging.encode_display(S.img)
    data, mime = S._display
    return Response(data, media_type=mime, headers={"Cache-Control": "max-age=3600"})


@app.get("/api/{sid}/state")
def api_state(sid: str, res: str = "preview"):
    return state(get(sid), "full" if res == "full" else "preview")


@app.get("/api/{sid}/mask.png")
def api_mask(sid: str, v: str = ""):
    S = get(sid)
    with S.lock:
        r = S.compute("preview")
        ink = r.topo.ink if r.topo.ink is not None else r.gaps.ink
        h, w = ink.shape
        out = np.zeros((h, w, 3), np.uint8)
        out[:] = (24, 26, 30)
        zm = S.zone_mask("preview")
        if zm is not None:
            out[~zm] = (52, 40, 30)  # excluded area (markers, ruler, outside the sheet)
        out[ink] = (235, 235, 235)
        added = r.gaps.ink & ~S.zoned_ink("preview")
        out[added & ink] = (230, 60, 200)  # ink added by the joins
        for lp in r.topo.loops:
            if lp.role == topology.ROLE_CALIB:
                x0, y0, x1, y1 = lp.bbox
                sub = r.topo.ink_labels[max(0, y0 - 4):y1 + 5, max(0, x0 - 4):x1 + 5] == lp.ring
                region = out[max(0, y0 - 4):y1 + 5, max(0, x0 - 4):x1 + 5]
                region[sub] = (240, 150, 40)
    ok, enc = cv2.imencode(".png", out[..., ::-1])
    return Response(enc.tobytes(), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/{sid}/params")
def api_params(sid: str, p: dict, res: str = "preview"):
    S = get(sid)
    recal = any(k in p for k in ("ref_size_mm", "square_convention")) and S.calib is not None and S.calib.level in ("auto", "click")
    S.set_params(**p)
    if recal:
        if S.calib.level == "auto":
            S.auto_calibrate()
        elif S.l2_candidate is not None:
            S.calib_confirm_click()
    return state(S, "full" if res == "full" else "preview")


@app.post("/api/{sid}/role")
def api_role(sid: str, body: dict):
    S = get(sid)
    role = body.get("role")
    if role not in (*topology.ROLES_USER, "auto"):
        raise HTTPException(400, tr("server.error.bad_role", role=role))
    x, y = float(body["x"]), float(body["y"])
    msg = None
    if role == topology.ROLE_PIECE and S.topo("preview").loop_at(*pipeline.to_res([(x, y)], S.f)[0]) is None:
        # open outline: try to close it around the point with the fewest joins
        msg = S.close_around(x, y)
    else:
        S.set_role(x, y, role)
    out = state(S)
    if msg is not None:
        out["role_message"] = i18n.localize(msg, i18n.current())
    return out


@app.post("/api/{sid}/join")
def api_join(sid: str, body: dict):
    S = get(sid)
    S.add_bridge(body["p1"], body["p2"])
    return state(S)


@app.delete("/api/{sid}/joins")
def api_clear_joins(sid: str):
    S = get(sid)
    S.remove_bridges()
    return state(S)


@app.post("/api/{sid}/hole")
def api_hole(sid: str, body: dict):
    S = get(sid)
    S.add_hole(body["type"], body["c1"], float(body["size"]), body.get("c2"))
    return state(S)


@app.delete("/api/{sid}/hole/{hid}")
def api_delete_hole(sid: str, hid: int):
    S = get(sid)
    S.remove_hole(hid)
    return state(S)


@app.post("/api/{sid}/calibrate/auto")
def api_calib_auto(sid: str):
    S = get(sid)
    S.auto_calibrate()
    return state(S)


@app.post("/api/{sid}/calibrate/click")
def api_calib_click(sid: str, body: dict):
    S = get(sid)
    res = S.calib_click(float(body["x"]), float(body["y"]))
    if res is None:
        return {"ok": False, "message": tr("server.error.no_square_frame")}
    conv = S.params.square_convention
    return {"ok": True, "square": np.asarray(res[conv]).tolist(), "centerline": np.asarray(res["centerline"]).tolist(),
            "score": round(res["score"], 3), "stroke_width_px": round(res["stroke_width_px"], 2)}


@app.post("/api/{sid}/calibrate/click/confirm")
def api_calib_click_confirm(sid: str):
    S = get(sid)
    if S.calib_confirm_click() is None:
        raise HTTPException(400, tr("server.error.no_proposed_square"))
    return state(S)


@app.post("/api/{sid}/calibrate/corners")
def api_calib_corners(sid: str, body: dict):
    S = get(sid)
    pts = body["points"]
    if len(pts) != 4:
        raise HTTPException(400, tr("server.error.four_corners"))
    S.calib_corners(pts)
    return state(S)


@app.post("/api/{sid}/calibrate/two_points")
def api_calib_two_points(sid: str, body: dict):
    S = get(sid)
    try:
        S.calib_two_points(body["p1"], body["p2"], float(body["mm"]))
    except ValueError as e:
        raise HTTPException(400, user_error(e)) from e
    return state(S)


@app.post("/api/{sid}/calibrate/dpi")
def api_calib_dpi(sid: str, body: dict):
    S = get(sid)
    S.calib_dpi(float(body["dpi"]))
    return state(S)


@app.post("/api/{sid}/calibrate/sheet")
def api_calib_sheet(sid: str, body: dict):
    S = get(sid)
    custom = (float(body.get("width", 0)), float(body.get("height", 0))) if body.get("size") == "custom" else None
    if S.calib_paper(body.get("size", "letter"), custom) is None:
        raise HTTPException(400, tr("server.error.no_sheet"))
    return state(S)


@app.post("/api/{sid}/snap")
def snap(sid: str, body: dict):
    S = get(sid)
    x, y, kind = float(body["x"]), float(body["y"]), body.get("type", "stroke")
    w = S.width().median_px
    if kind == "corner":
        return square.snap_corner(S.img.gray, x, y, w)
    if kind == "mark":
        return square.snap_mark(S.img.gray, x, y, w)
    return square.snap_stroke(S.img.gray, x, y, w)


@app.post("/api/{sid}/measure")
def api_measure(sid: str, body: dict):
    return get(sid).measure(body["p1"], body["p2"])


@app.post("/api/{sid}/bias")
def api_bias(sid: str, body: dict):
    S = get(sid)
    try:
        res = S.measure_pencil_bias(float(body["x"]), float(body["y"]), body["type"], [float(v) for v in body["values"]])
    except ValueError as e:
        raise HTTPException(400, user_error(e)) from e
    out = state(S)
    out["bias_measurement"] = res["measurement"]
    return out


@app.delete("/api/{sid}/bias")
def api_bias_reset(sid: str):
    S = get(sid)
    S.reset_pencil_bias()
    return state(S)


def _selection(S: Session, pieces: str | None):
    r = S.compute("full")
    names = None if not pieces or pieces == "all" else pieces.split(",")
    finals = [pr.final for pr in r.pieces if (names is None or pr.final.name in names) and pr.final.paths]
    if not finals:
        raise HTTPException(400, tr("server.error.nothing_to_export"))
    finals, _, _ = straighten.straighten(finals, S.params.straighten)
    return r, finals, names


def _meta(S):
    """Metadata written into the exported files: always in English, so files are the same in every language."""
    return i18n.localize({"calibration": S.calib.label if S.calib else "", "clearance_mm": S.params.clearance_mm,
                          "mode": geometry.mode_label(S.params.mode), "orientation": straighten.mode_label(S.params.straighten)},
                         i18n.DEFAULT)


def _stem(S):
    return Path(S.img.name or "calco").stem or "calco"


@app.get("/api/{sid}/export.svg")
def exp_svg(sid: str, pieces: str | None = None):
    S = get(sid)
    if S.calib is None:
        raise HTTPException(400, tr("server.error.calibrate_first"))
    _, finals, _ = _selection(S, pieces)
    svg = export.to_svg(finals, _meta(S))
    return Response(svg, media_type="image/svg+xml",
                    headers={"Content-Disposition": f'attachment; filename="{_stem(S)}.svg"'})


@app.get("/api/{sid}/export.dxf")
def exp_dxf(sid: str, pieces: str | None = None, style: str = "polyline"):
    S = get(sid)
    if S.calib is None:
        raise HTTPException(400, tr("server.error.calibrate_first"))
    _, finals, _ = _selection(S, pieces)
    data = export.to_dxf(finals, style, _meta(S))
    return Response(data, media_type="application/dxf",
                    headers={"Content-Disposition": f'attachment; filename="{_stem(S)}.dxf"'})


@app.get("/api/{sid}/report.zip")
def exp_report(sid: str, pieces: str | None = None, style: str = "polyline"):
    S = get(sid)
    if S.calib is None:
        raise HTTPException(400, tr("server.error.calibrate_first"))
    r, _, names = _selection(S, pieces)
    data = report.bundle(S, r, names, style, i18n.current())
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{_stem(S)}_check.zip"'})


@app.get("/api/template.pdf")
def api_template(size: str = "letter"):
    if size not in T.PAPERS:
        raise HTTPException(400, tr("server.error.unknown_template"))
    return Response(T.pdf_bytes(size, i18n.current()), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="calco_template_{size}.pdf"'})


@app.get("/api/profile")
def api_profile():
    return prof.load()


@app.exception_handler(Exception)
async def _err(request, exc):  # pragma: no cover - readable message in the interface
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
    # --puerto, --sin-navegador and CALCO_PUERTO are the old Spanish names, still accepted
    port = os.environ.get("CALCO_PORT") or os.environ.get("CALCO_PUERTO") or 8765
    ap.add_argument("--port", "--puerto", dest="port", type=int, default=int(port), help="port (default 8765)")
    ap.add_argument("--no-browser", "--sin-navegador", dest="no_browser", action="store_true",
                    help="do not open the browser")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.port}/"
    if not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"CalcoCad {__version__} at {url}  (Ctrl+C to quit)")
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":  # pragma: no cover
    main()
