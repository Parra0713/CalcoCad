"""Automatic calibration cascade: from the most accurate reference to the least accurate.

Level 0: template markers → scanner DPI → sheet of known size
Level 1: calibration square detected automatically
If nothing is confident enough, the interface asks for Level 2 (click), 3 (4 corners) or 4 (2 points).
Every attempt is logged (level, result, reason) to show it to the user.
"""

from __future__ import annotations

from ..i18n import msg
from . import markers, paper
from .core import Calibration, from_dpi

MIN_CONF = 0.5


def run(img, session=None, params=None) -> tuple[Calibration | None, list[dict]]:
    log: list[dict] = []
    gray = img.gray
    # Level 0a: markers
    try:
        dets = markers.detect(gray)
        cal = markers.calibrate(gray, dets) if dets else None
    except Exception as e:  # pragma: no cover - robustness against odd images
        cal, dets = None, []
        log.append({"level": "markers", "ok": False, "reason": msg("calib.log.error", error=str(e))})
    if cal is not None and cal.confidence >= MIN_CONF:
        log.append({"level": "markers", "ok": True,
                    "reason": msg("calib.log.markers_ok", n=cal.details["markers"], rms=cal.details["residual_rms_mm"])})
        return cal, log
    log.append({"level": "markers", "ok": False,
                "reason": msg("calib.log.no_template") if not dets else msg("calib.log.few_markers", n=len(dets))})

    # Level 0b: scan with DPI
    if img.dpi:
        cal = from_dpi(img.dpi, gray.shape, confirmed=False)
        log.append({"level": "scan", "ok": True, "reason": msg("calib.log.dpi_found", dpi=f"{img.dpi:.0f}")})
        return cal, log
    log.append({"level": "scan", "ok": False, "reason": msg("calib.log.no_dpi")})

    # Level 1 is tried BEFORE the sheet when there is a drawn square with good confidence: the square is a
    # physical reference drawn on purpose; the sheet assumes a paper size.
    sq_cal = None
    if session is not None:
        from . import square

        try:
            sq_cal = square.auto_calibrate(session)
        except Exception as e:  # pragma: no cover
            log.append({"level": "auto", "ok": False, "reason": msg("calib.log.error", error=str(e))})
            sq_cal = None

    # Level 0c: sheet of known size
    size = getattr(params, "paper_size", "auto") if params is not None else "auto"
    custom = getattr(params, "paper_custom_mm", None) if params is not None else None
    pc = paper.calibrate(gray, size, custom)
    if pc is not None and (sq_cal is None or size not in ("auto", "", None)):
        if sq_cal is not None:
            pc.calib_loop_ref = sq_cal.calib_loop_ref
            pc.calib_stroke_px = sq_cal.calib_stroke_px
        log.append({"level": "sheet", "ok": True, "reason": msg("calib.log.sheet_found", sheet=pc.details["sheet"])})
        return pc, log
    log.append({"level": "sheet", "ok": False,
                "reason": msg("calib.log.no_sheet") if pc is None else msg("calib.log.square_preferred")})

    if sq_cal is not None and sq_cal.confidence >= MIN_CONF:
        log.append({"level": "auto", "ok": True, "reason": msg("calib.log.square_found", conf=f"{sq_cal.confidence:.2f}")})
        return sq_cal, log
    cands = getattr(session, "square_candidates", []) if session is not None else []
    if len(cands) >= 2:
        sides = sorted((c["side_px"] for c in cands[:2]), reverse=True)
        diff = 100.0 * (sides[0] / sides[1] - 1.0)
        log.append({"level": "auto", "ok": False,
                    "reason": msg("calib.log.many_squares", n=len(cands), diff=f"{diff:.1f}", click=msg("ui.cal.click_square"))})
    else:
        log.append({"level": "auto", "ok": False, "reason": msg("calib.log.no_square")})
    if pc is not None:
        return pc, log
    return None, log
