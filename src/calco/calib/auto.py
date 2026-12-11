"""Cascada automática de calibración: de la referencia más precisa a la menos precisa.

Nivel 0: marcadores de la plantilla → DPI de escáner → hoja de tamaño conocido
Nivel 1: cuadro de calibración detectado automáticamente
Si nada da confianza suficiente, la interfaz pide el Nivel 2 (clic), 3 (4 esquinas) o 4 (2 puntos).
Cada intento queda registrado (nivel, resultado, motivo) para mostrarlo al usuario.
"""

from __future__ import annotations

from . import markers, paper
from .core import Calibration, from_dpi

MIN_CONF = 0.5


def run(img, session=None, params=None) -> tuple[Calibration | None, list[dict]]:
    log: list[dict] = []
    gray = img.gray
    # Nivel 0a: marcadores
    try:
        dets = markers.detect(gray)
        cal = markers.calibrate(gray, dets) if dets else None
    except Exception as e:  # pragma: no cover - robustez ante imágenes raras
        cal, dets = None, []
        log.append({"nivel": "marcadores", "ok": False, "motivo": f"error: {e}"})
    if cal is not None and cal.confidence >= MIN_CONF:
        log.append({"nivel": "marcadores", "ok": True, "motivo": f"{cal.details['marcadores']} marcadores, residuo {cal.details['residuo_rms_mm']} mm"})
        return cal, log
    log.append({"nivel": "marcadores", "ok": False,
                "motivo": "no hay plantilla en la imagen" if not dets else f"solo {len(dets)} marcadores utilizables"})

    # Nivel 0b: escaneo con DPI
    if img.dpi:
        cal = from_dpi(img.dpi, gray.shape, confirmed=False)
        log.append({"nivel": "escaneo", "ok": True, "motivo": f"{img.dpi:.0f} dpi en los metadatos (pendiente de confirmar)"})
        return cal, log
    log.append({"nivel": "escaneo", "ok": False, "motivo": "sin DPI de escáner en los metadatos"})

    # Nivel 1 se intenta ANTES que la hoja si hay un cuadro dibujado con buena confianza: el cuadro es
    # una referencia física dibujada a propósito; la hoja supone un tamaño de papel.
    sq_cal = None
    if session is not None:
        from . import square

        try:
            sq_cal = square.auto_calibrate(session)
        except Exception as e:  # pragma: no cover
            log.append({"nivel": "auto", "ok": False, "motivo": f"error: {e}"})
            sq_cal = None

    # Nivel 0c: hoja de tamaño conocido
    size = getattr(params, "paper_size", "auto") if params is not None else "auto"
    custom = getattr(params, "paper_custom_mm", None) if params is not None else None
    pc = paper.calibrate(gray, size, custom)
    if pc is not None and (sq_cal is None or size not in ("auto", "", None)):
        if sq_cal is not None:
            pc.calib_loop_ref = sq_cal.calib_loop_ref
            pc.calib_stroke_px = sq_cal.calib_stroke_px
        log.append({"nivel": "hoja", "ok": True, "motivo": f"hoja {pc.details['hoja']} detectada"})
        return pc, log
    log.append({"nivel": "hoja", "ok": False, "motivo": "no se ve la hoja completa sobre un fondo más oscuro" if pc is None
                else "se prefiere el cuadro dibujado (elige un tamaño de hoja para usarla)"})

    if sq_cal is not None and sq_cal.confidence >= MIN_CONF:
        log.append({"nivel": "auto", "ok": True, "motivo": f"cuadro detectado (confianza {sq_cal.confidence:.2f})"})
        return sq_cal, log
    cands = getattr(session, "square_candidates", []) if session is not None else []
    if len(cands) >= 2:
        sides = sorted((c["lado_px"] for c in cands[:2]), reverse=True)
        diff = 100.0 * (sides[0] / sides[1] - 1.0)
        log.append({"nivel": "auto", "ok": False,
                    "motivo": f"hay {len(cands)} cuadros posibles (sus lados difieren {diff:.1f} %): elige el de referencia con "
                              "«Clic en cuadro»"})
    else:
        log.append({"nivel": "auto", "ok": False, "motivo": "no se encontró un cuadro de calibración con certeza"})
    if pc is not None:
        return pc, log
    return None, log
