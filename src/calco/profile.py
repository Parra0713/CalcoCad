"""Pencil bias profile: systematic difference (mm per side) between the tracing and the real part,
measured by tracing an object of known size. It is saved in the user's configuration folder."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np

from .i18n import UserError, msg


def config_dir() -> Path:
    env = os.environ.get("CALCO_CONFIG_DIR")
    if env:
        d = Path(env)
    elif sys.platform.startswith("win"):
        d = Path(os.environ.get("APPDATA", Path.home())) / "CalcoCAD"
    else:
        d = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "calcocad"
    d.mkdir(parents=True, exist_ok=True)
    return d


LEGACY_NAME = "perfil_lapiz.json"  # name used up to 1.3
_LEGACY_KEYS = {"sesgo_mm": "bias_mm", "activo": "enabled", "mediciones": "measurements", "tipo": "type",
                "medido_mm": "measured_mm", "desviacion_forma_mm": "shape_deviation_mm", "fecha": "date"}
_LEGACY_KINDS = {"circulo": "circle", "rectangulo": "rectangle"}


def _path() -> Path:
    return config_dir() / "pencil_profile.json"


def _upgrade(data: dict) -> dict:
    """Profile saved by 1.3 or earlier (Spanish keys) → current keys."""
    def keys(d):
        return {_LEGACY_KEYS.get(k, k): v for k, v in d.items()}
    data = keys(data)
    ms = []
    for m in data.get("measurements", []):
        m = keys(m)
        m["type"] = _LEGACY_KINDS.get(m.get("type"), m.get("type"))
        ms.append(m)
    data["measurements"] = ms
    return data


def load() -> dict:
    for p in (_path(), config_dir() / LEGACY_NAME):
        if p.exists():
            try:
                return _upgrade(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                pass
    return {"bias_mm": 0.0, "enabled": False, "measurements": []}


def save(data: dict) -> dict:
    _path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def reset() -> dict:
    return save({"bias_mm": 0.0, "enabled": False, "measurements": []})


def measure_bias(contact, kind: str, dims: list[float]) -> dict:
    """Bias (mm per side, + = the tracing came out larger) from the contact outline of a known object.
    `kind`: 'circle' (dims=[diameter]) or 'rectangle' (dims=[width, height])."""
    from shapely.geometry import Polygon

    from .curves import fit_circle

    if contact is None:
        raise UserError(msg("bias.error.no_contact"))
    poly = contact if isinstance(contact, Polygon) else Polygon(contact)
    ext = np.asarray(poly.exterior.coords)[:-1]
    if kind == "circle":
        c, r, dev = fit_circle(ext)
        D = float(dims[0])
        bias = (2 * r - D) / 2
        return {"type": kind, "measured_mm": [2 * r], "real_mm": [D], "bias_mm": bias, "shape_deviation_mm": dev}
    rect = poly.minimum_rotated_rectangle
    rc = np.asarray(rect.exterior.coords)[:-1]
    s = sorted([float(np.linalg.norm(rc[1] - rc[0])), float(np.linalg.norm(rc[2] - rc[1]))])
    d = sorted(float(v) for v in dims[:2])
    bias = float(np.mean([(s[0] - d[0]) / 2, (s[1] - d[1]) / 2]))
    return {"type": kind, "measured_mm": s, "real_mm": d, "bias_mm": bias,
            "shape_deviation_mm": float(poly.symmetric_difference(rect).area / max(poly.length, 1e-9))}


def add_measurement(m: dict) -> dict:
    data = load()
    m = dict(m)
    m["date"] = time.strftime("%Y-%m-%d %H:%M")
    data.setdefault("measurements", []).append(m)
    vals = [x["bias_mm"] for x in data["measurements"]]
    data["bias_mm"] = float(np.mean(vals))
    data["enabled"] = True
    return save(data)
