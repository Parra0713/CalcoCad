"""Perfil de sesgo del lápiz: diferencia sistemática (mm por lado) entre el calco y la pieza real,
medida calcando un objeto de medida conocida. Se guarda en la carpeta de configuración del usuario."""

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


def _path() -> Path:
    return config_dir() / "perfil_lapiz.json"


def load() -> dict:
    p = _path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"sesgo_mm": 0.0, "activo": False, "mediciones": []}


def save(data: dict) -> dict:
    _path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def reset() -> dict:
    return save({"sesgo_mm": 0.0, "activo": False, "mediciones": []})


def measure_bias(contact, kind: str, dims: list[float]) -> dict:
    """Sesgo (mm por lado, + = el calco salió más grande) a partir del contorno de contacto de un objeto
    conocido. `kind`: 'circulo' (dims=[diámetro]) o 'rectangulo' (dims=[ancho, alto])."""
    from shapely.geometry import Polygon

    from .curves import fit_circle

    if contact is None:
        raise UserError(msg("bias.error.no_contact"))
    poly = contact if isinstance(contact, Polygon) else Polygon(contact)
    ext = np.asarray(poly.exterior.coords)[:-1]
    if kind == "circulo":
        c, r, dev = fit_circle(ext)
        D = float(dims[0])
        bias = (2 * r - D) / 2
        return {"tipo": kind, "medido_mm": [2 * r], "real_mm": [D], "sesgo_mm": bias, "desviacion_forma_mm": dev}
    rect = poly.minimum_rotated_rectangle
    rc = np.asarray(rect.exterior.coords)[:-1]
    s = sorted([float(np.linalg.norm(rc[1] - rc[0])), float(np.linalg.norm(rc[2] - rc[1]))])
    d = sorted(float(v) for v in dims[:2])
    bias = float(np.mean([(s[0] - d[0]) / 2, (s[1] - d[1]) / 2]))
    return {"tipo": kind, "medido_mm": s, "real_mm": d, "sesgo_mm": bias,
            "desviacion_forma_mm": float(poly.symmetric_difference(rect).area / max(poly.length, 1e-9))}


def add_measurement(m: dict) -> dict:
    data = load()
    m = dict(m)
    m["fecha"] = time.strftime("%Y-%m-%d %H:%M")
    data.setdefault("mediciones", []).append(m)
    vals = [x["sesgo_mm"] for x in data["mediciones"]]
    data["sesgo_mm"] = float(np.mean(vals))
    data["activo"] = True
    return save(data)
