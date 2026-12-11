"""Objeto de calibración común y niveles simples (DPI de escáner y dos puntos)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# Código → (etiqueta para la interfaz, orden de precisión típico)
LEVELS = {
    "marcadores": ("Marcadores (plantilla)", 0),
    "escaneo": ("Escaneo (DPI)", 0),
    "hoja": ("Hoja de tamaño conocido", 0),
    "auto": ("Cuadro automático", 1),
    "clic": ("Cuadro por clic", 2),
    "esquinas": ("4 esquinas", 3),
    "dos_puntos": ("2 puntos", 4),
    "ninguna": ("Sin calibrar", 9),
}


def apply_h(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, float).reshape(-1, 2)
    hom = np.hstack([pts, np.ones((len(pts), 1))]) @ H.T
    return hom[:, :2] / hom[:, 2:3]


@dataclass
class Distortion:
    """Distorsión radial simple: x_d = c + (x_u - c)·(1 + k1·r² + k2·r⁴), r normalizado por f."""

    k1: float
    k2: float
    cx: float
    cy: float
    f: float

    def distort(self, pts: np.ndarray) -> np.ndarray:
        c = np.array([self.cx, self.cy])
        q = (np.asarray(pts, float) - c) / self.f
        r2 = np.sum(q * q, axis=1, keepdims=True)
        return c + q * (1 + self.k1 * r2 + self.k2 * r2 * r2) * self.f

    def undistort(self, pts: np.ndarray) -> np.ndarray:
        c = np.array([self.cx, self.cy])
        qd = (np.asarray(pts, float) - c) / self.f
        q = qd.copy()
        for _ in range(30):
            r2 = np.sum(q * q, axis=1, keepdims=True)
            q = qd / (1 + self.k1 * r2 + self.k2 * r2 * r2)
        return c + q * self.f

    def to_dict(self):
        return {"k1": self.k1, "k2": self.k2, "cx": self.cx, "cy": self.cy, "f": self.f}


@dataclass
class Calibration:
    level: str
    H: np.ndarray  # px (sin distorsión) → mm
    confidence: float = 1.0
    sigma_rel: float = 0.0  # incertidumbre relativa de escala (1σ)
    sigma_abs: float = 0.0  # incertidumbre posicional absoluta en mm (1σ)
    dist: Distortion | None = None
    pending: bool = False  # requiere confirmación del usuario (p. ej., DPI propuesto)
    warnings: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    work_zone_px: np.ndarray | None = None  # polígono de la zona de trabajo (plantilla)
    exclude_px: list[np.ndarray] = field(default_factory=list)  # polígonos a excluir (marcadores, cuadro)
    calib_loop_ref: tuple[float, float] | None = None  # punto interior del cuadro de calibración
    calib_stroke_px: tuple[float, float] | None = None  # punto sobre el trazo del cuadro de calibración

    @property
    def label(self) -> str:
        return LEVELS.get(self.level, (self.level, 9))[0]

    def px_to_mm(self, pts) -> np.ndarray:
        p = np.asarray(pts, float).reshape(-1, 2)
        if self.dist is not None:
            p = self.dist.undistort(p)
        return apply_h(self.H, p)

    def mm_to_px(self, pts) -> np.ndarray:
        p = apply_h(np.linalg.inv(self.H), np.asarray(pts, float).reshape(-1, 2))
        if self.dist is not None:
            p = self.dist.distort(p)
        return p

    def mm_per_px(self, at: tuple[float, float] | None = None) -> float:
        """Escala local (media geométrica de los dos ejes) en un punto de la imagen."""
        if at is None:
            at = self.details.get("centro_px", (0.0, 0.0))
        x, y = at
        e = 2.0
        pts = np.array([[x, y], [x + e, y], [x, y + e]], float)
        m = self.px_to_mm(pts)
        a = m[1] - m[0]
        b = m[2] - m[0]
        return float(np.sqrt(abs(a[0] * b[1] - a[1] * b[0])) / e)

    def uncertainty_mm(self, length_mm: float = 100.0, k: float = 2.0) -> float:
        """Incertidumbre expandida (k=2, ~95 %) para una medida de `length_mm`."""
        return float(k * np.hypot(self.sigma_rel * length_mm, self.sigma_abs))

    def summary(self) -> dict:
        return {
            "nivel": self.level,
            "etiqueta": self.label,
            "mm_por_px": self.mm_per_px(),
            "px_por_mm": 1.0 / max(self.mm_per_px(), 1e-12),
            "confianza": round(float(self.confidence), 3),
            "incertidumbre_100mm": self.uncertainty_mm(100.0),
            "incertidumbre_rel_pct": 200.0 * self.sigma_rel,
            "pendiente_confirmar": self.pending,
            "avisos": list(self.warnings),
            "distorsion": self.dist.to_dict() if self.dist else None,
            "detalles": {k: v for k, v in self.details.items() if isinstance(v, (int, float, str, bool, list, tuple, dict))},
        }


def from_dpi(dpi: float, shape: tuple[int, int], confirmed: bool = False) -> Calibration:
    s = 25.4 / dpi
    # El centro del píxel 0 está a medio píxel del borde del escaneo.
    H = np.array([[s, 0, 0.5 * s], [0, s, 0.5 * s], [0, 0, 1]], float)
    cal = Calibration(level="escaneo", H=H, confidence=0.9 if not confirmed else 0.97,
                      sigma_rel=0.0015, sigma_abs=0.5 * s, pending=not confirmed)
    cal.details.update({"dpi": dpi, "centro_px": (shape[1] / 2, shape[0] / 2)})
    if not confirmed:
        cal.warnings.append(f"Se propone {dpi:.0f} dpi tomado de los metadatos del escaneo. Confírmalo si el escáner no redimensionó la imagen.")
    return cal


def from_two_points(p1, p2, dist_mm: float, shape, point_sigma_px: float = 0.35) -> Calibration:
    p1 = np.asarray(p1, float)
    p2 = np.asarray(p2, float)
    dpx = float(np.linalg.norm(p2 - p1))
    if dpx < 1e-6 or dist_mm <= 0:
        raise ValueError("Los dos puntos deben ser distintos y la distancia positiva.")
    s = dist_mm / dpx
    H = np.array([[s, 0, 0], [0, s, 0], [0, 0, 1]], float)
    cal = Calibration(level="dos_puntos", H=H, confidence=0.6,
                      sigma_rel=np.sqrt(2) * point_sigma_px / dpx, sigma_abs=point_sigma_px * s)
    cal.details.update({"p1": p1.tolist(), "p2": p2.tolist(), "distancia_mm": dist_mm, "distancia_px": dpx,
                        "centro_px": (shape[1] / 2, shape[0] / 2)})
    cal.warnings.append("Escala por 2 puntos: no corrige perspectiva. Úsala solo con escaneos o fotos muy de frente.")
    if dpx < 300:
        cal.warnings.append("Los puntos están muy cerca entre sí: la escala es poco precisa. Mide una distancia mayor.")
    return cal
