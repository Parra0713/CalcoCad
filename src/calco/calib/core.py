"""Common calibration object and the simple levels (scanner DPI and two points)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..i18n import Msg, UserError, msg

# Code → (translation key of the label shown in the interface, typical accuracy rank)
LEVELS = {
    "markers": ("calib.level.markers", 0),
    "scan": ("calib.level.scan", 0),
    "sheet": ("calib.level.sheet", 0),
    "auto": ("calib.level.auto", 1),
    "click": ("calib.level.click", 2),
    "corners": ("calib.level.corners", 3),
    "two_points": ("calib.level.two_points", 4),
    "none": ("calib.level.none", 9),
}


def apply_h(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, float).reshape(-1, 2)
    hom = np.hstack([pts, np.ones((len(pts), 1))]) @ H.T
    return hom[:, :2] / hom[:, 2:3]


@dataclass
class Distortion:
    """Simple radial distortion: x_d = c + (x_u - c)·(1 + k1·r² + k2·r⁴), r normalised by f."""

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
    H: np.ndarray  # px (undistorted) → mm
    confidence: float = 1.0
    sigma_rel: float = 0.0  # relative scale uncertainty (1σ)
    sigma_abs: float = 0.0  # absolute position uncertainty in mm (1σ)
    dist: Distortion | None = None
    pending: bool = False  # needs the user's confirmation (e.g. a proposed DPI)
    warnings: list[Msg] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    work_zone_px: np.ndarray | None = None  # polygon of the work area (template)
    exclude_px: list[np.ndarray] = field(default_factory=list)  # polygons to exclude (markers, square)
    calib_loop_ref: tuple[float, float] | None = None  # point inside the calibration square
    calib_stroke_px: tuple[float, float] | None = None  # point on the stroke of the calibration square

    @property
    def label(self) -> Msg | str:
        return msg(LEVELS[self.level][0]) if self.level in LEVELS else self.level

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
        """Local scale (geometric mean of both axes) at a point of the image."""
        if at is None:
            at = self.details.get("center_px", (0.0, 0.0))
        x, y = at
        e = 2.0
        pts = np.array([[x, y], [x + e, y], [x, y + e]], float)
        m = self.px_to_mm(pts)
        a = m[1] - m[0]
        b = m[2] - m[0]
        return float(np.sqrt(abs(a[0] * b[1] - a[1] * b[0])) / e)

    def uncertainty_mm(self, length_mm: float = 100.0, k: float = 2.0) -> float:
        """Expanded uncertainty (k=2, ~95 %) for a measurement of `length_mm`."""
        return float(k * np.hypot(self.sigma_rel * length_mm, self.sigma_abs))

    def summary(self) -> dict:
        return {
            "level": self.level,
            "label": self.label,
            "mm_per_px": self.mm_per_px(),
            "px_per_mm": 1.0 / max(self.mm_per_px(), 1e-12),
            "confidence": round(float(self.confidence), 3),
            "uncertainty_100mm": self.uncertainty_mm(100.0),
            "uncertainty_rel_pct": 200.0 * self.sigma_rel,
            "pending_confirmation": self.pending,
            "warnings": list(self.warnings),
            "distortion": self.dist.to_dict() if self.dist else None,
            "details": {k: v for k, v in self.details.items() if isinstance(v, (int, float, str, bool, list, tuple, dict, Msg))},
        }


def from_dpi(dpi: float, shape: tuple[int, int], confirmed: bool = False) -> Calibration:
    s = 25.4 / dpi
    # The centre of pixel 0 is half a pixel away from the edge of the scan.
    H = np.array([[s, 0, 0.5 * s], [0, s, 0.5 * s], [0, 0, 1]], float)
    cal = Calibration(level="scan", H=H, confidence=0.9 if not confirmed else 0.97,
                      sigma_rel=0.0015, sigma_abs=0.5 * s, pending=not confirmed)
    cal.details.update({"dpi": dpi, "center_px": (shape[1] / 2, shape[0] / 2)})
    if not confirmed:
        cal.warnings.append(msg("calib.warn.dpi_proposed", dpi=f"{dpi:.0f}"))
    return cal


def from_two_points(p1, p2, dist_mm: float, shape, point_sigma_px: float = 0.35) -> Calibration:
    p1 = np.asarray(p1, float)
    p2 = np.asarray(p2, float)
    dpx = float(np.linalg.norm(p2 - p1))
    if dpx < 1e-6 or dist_mm <= 0:
        raise UserError(msg("calib.error.two_points"))
    s = dist_mm / dpx
    H = np.array([[s, 0, 0], [0, s, 0], [0, 0, 1]], float)
    cal = Calibration(level="two_points", H=H, confidence=0.6,
                      sigma_rel=np.sqrt(2) * point_sigma_px / dpx, sigma_abs=point_sigma_px * s)
    cal.details.update({"p1": p1.tolist(), "p2": p2.tolist(), "distance_mm": dist_mm, "distance_px": dpx,
                        "center_px": (shape[1] / 2, shape[0] / 2)})
    cal.warnings.append(msg("calib.warn.two_points"))
    if dpx < 300:
        cal.warnings.append(msg("calib.warn.points_close"))
    return cal
