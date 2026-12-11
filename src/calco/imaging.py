"""Carga de imágenes: orientación EXIF, HEIC/HEIF de iPhone, resolución (DPI) y escala de grises."""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageOps

try:  # HEIC/HEIF (iPhone). Si falta la librería, el resto de formatos sigue funcionando.
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIF_OK = True
except Exception:  # pragma: no cover
    HEIF_OK = False

Image.MAX_IMAGE_PIXELS = 200_000_000  # escaneos grandes a 600-1200 dpi

# Valores de DPI que las cámaras y programas escriben por defecto y que NO describen una escala real.
_FAKE_DPI = {72, 96, 144, 180}


@dataclass
class LoadedImage:
    rgb: np.ndarray  # uint8 HxWx3, ya orientada según EXIF
    gray: np.ndarray  # float32 HxW en [0, 1]
    dpi: float | None  # DPI plausible de escáner (o None)
    dpi_raw: tuple | None  # lo que venía en los metadatos, sin filtrar
    camera: str | None  # marca/modelo si los metadatos dicen que es una foto de cámara
    fmt: str
    name: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def shape(self):
        return self.gray.shape


def _exif_camera(img: Image.Image) -> str | None:
    try:
        exif = img.getexif()
    except Exception:
        return None
    make = str(exif.get(0x010F, "") or "").strip()
    model = str(exif.get(0x0110, "") or "").strip()
    cam = f"{make} {model}".strip()
    return cam or None


def load_image(data: bytes | str, name: str = "") -> LoadedImage:
    """Carga bytes o una ruta. Corrige orientación EXIF y detecta un DPI de escáner creíble."""
    if isinstance(data, (bytes, bytearray)):
        img = Image.open(io.BytesIO(data))
    else:
        img = Image.open(data)
        name = name or str(data)
    fmt = (img.format or "").upper()
    notes: list[str] = []

    dpi_raw = img.info.get("dpi")
    camera = _exif_camera(img)

    img = ImageOps.exif_transpose(img)
    if img.mode in ("I;16", "I;16B", "I;16L", "I"):
        arr16 = np.asarray(img, dtype=np.float32)
        mx = float(arr16.max()) or 1.0
        arr = np.clip(arr16 / mx * 255.0, 0, 255).astype(np.uint8)
        rgb = np.stack([arr] * 3, axis=-1)
    else:
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
            img = Image.alpha_composite(bg, img)
        rgb = np.asarray(img.convert("RGB"), dtype=np.uint8).copy()

    dpi = None
    if dpi_raw:
        try:
            dx, dy = float(dpi_raw[0]), float(dpi_raw[1])
            plausible = (
                100 <= dx <= 4800
                and abs(dx - dy) / max(dx, dy) < 0.01
                and round(dx) not in _FAKE_DPI
                and camera is None
            )
            if plausible:
                dpi = (dx + dy) / 2.0
            elif camera is None and round(dx) in _FAKE_DPI:
                notes.append(f"La imagen declara {dx:.0f} dpi, valor típico por defecto: se ignora como escala.")
        except Exception:
            dpi = None

    gray = _to_gray(rgb)
    return LoadedImage(rgb=rgb, gray=gray, dpi=dpi, dpi_raw=dpi_raw, camera=camera, fmt=fmt, name=name, notes=notes)


def _to_gray(rgb: np.ndarray) -> np.ndarray:
    # Luminancia lineal aproximada; el grafito es gris neutro así que cualquier mezcla sirve.
    f = rgb.astype(np.float32) / 255.0
    return (0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]).astype(np.float32)


def from_array(rgb_or_gray: np.ndarray, dpi: float | None = None, name: str = "sintetica") -> LoadedImage:
    """Construye una LoadedImage a partir de un array (para pruebas y generador sintético)."""
    a = rgb_or_gray
    if a.dtype != np.uint8:
        a = np.clip(a * 255.0 if a.max() <= 1.0 else a, 0, 255).astype(np.uint8)
    if a.ndim == 2:
        a = np.stack([a] * 3, axis=-1)
    return LoadedImage(rgb=a, gray=_to_gray(a), dpi=dpi, dpi_raw=(dpi, dpi) if dpi else None, camera=None, fmt="ARRAY", name=name)


def encode_display(img: LoadedImage) -> tuple[bytes, str]:
    """Imagen orientada para el navegador (visor y lupa). JPEG de alta calidad para fotos, PNG para escaneos."""
    pil = Image.fromarray(img.rgb)
    buf = io.BytesIO()
    if img.fmt in ("JPEG", "MPO", "HEIF", "HEIC", "AVIF", "WEBP"):
        pil.save(buf, format="JPEG", quality=95, subsampling=0)
        return buf.getvalue(), "image/jpeg"
    pil.save(buf, format="PNG", compress_level=1)
    return buf.getvalue(), "image/png"
