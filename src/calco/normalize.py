"""Normalisation: illumination flattening, darkness map and local contrast normalisation.

Main outputs:
- D  : darkness relative to the paper, (background - grey) / background, in [0, 1]. Independent of soft shadows.
- Dn : D divided by the local maximum of the stroke (with a noise floor). A faint stroke and a strong
       one both end up near 1 in their core. Used for the hysteresis and to locate the stroke edge
       at half height (0.5), which makes the geometry independent of the sensitivity
       slider.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


FLOOR_K = 9.0


@dataclass
class Norm:
    D: np.ndarray
    Dn: np.ndarray
    background: np.ndarray
    noise: float  # robust deviation of the paper in units of D
    floor: float  # minimum contrast considered "stroke"
    local_radius: int


def estimate_background(gray: np.ndarray, stroke_px: float | None = None, noise: float = 0.0) -> np.ndarray:
    """Estimate the paper without strokes.

    1. Morphological closing at reduced scale + smoothing: follows soft shadows and illumination.
    2. If the stroke width is known, also a closing at full resolution with a radius somewhat larger
   than the stroke: it erases the strokes but keeps EXACTLY the edges of large dark areas (a hard
   shadow, the table edge, a smudge). The final background is the minimum of both, so the edge
   of a dark area does not leave a "halo" that looks like a stroke."""
    h, w = gray.shape
    long_side = max(h, w)
    f = min(1.0, 900.0 / long_side)
    small = cv2.resize(gray, (max(8, int(round(w * f))), max(8, int(round(h * f)))), interpolation=cv2.INTER_AREA)
    k = max(9, int(round(max(small.shape) / 35.0)))
    k |= 1
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    bg = cv2.morphologyEx(small, cv2.MORPH_CLOSE, ker)
    # A second, larger pass removes leftovers of thick strokes (marker pen) without touching wide shadows.
    bg = cv2.medianBlur((np.clip(bg, 0, 1) * 255).astype(np.uint8), 5).astype(np.float32) / 255.0
    bg = cv2.GaussianBlur(bg, (0, 0), sigmaX=k / 3.0)
    bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_CUBIC)
    if stroke_px and stroke_px > 0:
        r = int(np.ceil(max(3.0, 2.0 * stroke_px)))
        kk = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * r + 1, 2 * r + 1))
        closed = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kk)
        closed = cv2.blur(closed, (3, 3))
        bg = np.minimum(bg, closed)
    # The background is never darker than the image on clean paper: if the closing fell short, raise it.
    return np.clip(np.maximum(bg, 0.04), 0.04, 1.0).astype(np.float32)


def flat_mask(gray: np.ndarray) -> np.ndarray:
    """Areas without any texture (digital fills, saturation): useless for measuring the noise."""
    m = cv2.blur(gray, (5, 5))
    m2 = cv2.blur(gray * gray, (5, 5))
    return np.sqrt(np.maximum(m2 - m * m, 0.0)) < 0.002


def paper_stats(D: np.ndarray, flat: np.ndarray) -> tuple[float, float]:
    """Median and robust deviation (MAD) of the paper darkness, without flat areas."""
    st = max(1, int(np.sqrt(D.size / 250_000)))
    d = D[::st, ::st].ravel()
    fl = flat[::st, ::st].ravel()
    d = d[~fl]
    if d.size < 100:
        return 0.0, 0.004
    med = float(np.median(d))
    mad = float(np.median(np.abs(d - med))) * 1.4826
    return med, max(mad, 0.004)


def suppress_color(D: np.ndarray, rgb: np.ndarray) -> np.ndarray:
    """Attenuate coloured strokes (blue/green grids). Optional: it would also erase a blue pen."""
    f = rgb.astype(np.float32) / 255.0
    chroma = f.max(axis=2) - f.min(axis=2)
    paper_chroma = float(np.median(chroma))
    rel = chroma - paper_chroma
    weight = np.clip(1.0 - (rel - 0.06) / 0.12, 0.0, 1.0)
    return D * weight


def noise_map(D: np.ndarray, flat: np.ndarray, noise: float, med: float = 0.0) -> np.ndarray:
    """Local deviation of the paper texture (in units of D). Only paper counts: strokes and their
    surroundings are excluded (their edges have a lot of contrast and are not noise), and so are flat areas."""
    hp = D - cv2.GaussianBlur(D, (0, 0), 2.0)
    strong = (D > med + 4.0 * noise).astype(np.uint8)
    near = cv2.dilate(strong, np.ones((7, 7), np.uint8)).astype(bool)
    valid = ~(flat | near)
    st = max(1, int(np.sqrt(D.size / 250_000)))
    sub = hp[::st, ::st][valid[::st, ::st]]
    if sub.size < 100:
        return np.full(D.shape, noise, np.float32)
    hp_sigma = float(np.median(np.abs(sub - np.median(sub)))) * 1.4826
    ratio = noise / max(hp_sigma, 1e-6)
    a = np.where(valid, np.minimum(np.abs(hp), 5.0 * hp_sigma), 0.0).astype(np.float32)
    win = int(max(15, round(max(D.shape) / 30))) | 1
    # The map is very smooth: it is computed at low resolution (area average) and enlarged again.
    q = max(1, win // 8)
    h, w = D.shape
    size = (max(1, w // q), max(1, h // q))
    a_s = cv2.resize(a, size, interpolation=cv2.INTER_AREA)
    v_s = cv2.resize(valid.astype(np.float32), size, interpolation=cv2.INTER_AREA)
    k = max(3, (win // q) | 1)
    num = cv2.blur(a_s, (k, k))
    den = cv2.blur(v_s, (k, k))
    local = num / np.maximum(den, 1e-3) / 0.798 * ratio
    local = np.where(den > 0.05, local, noise)  # no visible paper around: global value
    local = cv2.GaussianBlur(local.astype(np.float32), (0, 0), max(1.0, k / 4.0))
    local = cv2.resize(local, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.clip(local, 0.7 * noise, 2.5 * noise).astype(np.float32)


def _smooth(x: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur; with a large sigma it runs at reduced resolution (same practical result)."""
    if sigma < 6:
        return cv2.GaussianBlur(x, (0, 0), sigma)
    q = int(sigma // 3)
    h, w = x.shape
    small = cv2.resize(x, (max(1, w // q), max(1, h // q)), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), sigma / q)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)


def normalize(gray: np.ndarray, rgb: np.ndarray | None = None, stroke_px: float | None = None,
              ignore_color: bool = False) -> Norm:
    flat = flat_mask(gray)
    bg = estimate_background(gray)
    D = np.clip((bg - gray) / bg, 0.0, 1.0).astype(np.float32)
    med, noise = paper_stats(D, flat)
    if stroke_px and stroke_px > 0:
        bg = estimate_background(gray, stroke_px, noise)
        D = np.clip((bg - gray) / bg, 0.0, 1.0).astype(np.float32)
        med, noise = paper_stats(D, flat)
    if ignore_color and rgb is not None:
        D = suppress_color(D, rgb)
    # Contrast floor: what does not clearly exceed the paper texture cannot be a stroke. A local noise map
    # is used because in shadows the relative texture is larger than on lit paper.
    nmap = noise_map(D, flat, noise, med)
    floor_map = np.maximum(0.12, med + FLOOR_K * nmap).astype(np.float32)
    floor = float(max(0.12, med + FLOOR_K * noise))

    long_side = max(gray.shape)
    if stroke_px and stroke_px > 0:
        r = int(np.clip(round(3.0 * stroke_px), 4, long_side / 20))
    else:
        r = int(max(4, round(long_side / 160)))
    # Local maximum of the stroke darkness. Taken on slightly smoothed D so the graphite grain does not
    # inflate the maximum (that would narrow the measured stroke). Rectangular kernel: separable and
    # fast on 12 MP photos; it is smoothed afterwards.
    ds = cv2.GaussianBlur(D, (0, 0), max(0.7, 0.25 * stroke_px)) if stroke_px else cv2.GaussianBlur(D, (0, 0), 0.7)
    lmax = cv2.dilate(ds, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * r + 1, 2 * r + 1)))
    lmax = _smooth(lmax, max(1.0, r / 3.0))
    lmax = np.maximum(lmax, D)  # never below its own value
    Dn = (D - med) / np.maximum(lmax - med, floor_map - med)
    Dn = np.clip(Dn, 0.0, 1.5).astype(np.float32)
    return Norm(D=D, Dn=Dn, background=bg, noise=noise, floor=floor, local_radius=r)
