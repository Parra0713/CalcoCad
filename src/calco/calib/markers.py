"""Level 0: template with AprilTag markers. Homography of the whole sheet and radial distortion.

1. Detection with OpenCV's ArUco/AprilTag detector on a reduced copy (fast).
2. Our own refinement at full resolution: each outer side of each marker is fitted with a line
   through sub-pixel edge points (half-height black→white crossing) and the corners are
   intersections of lines. More accurate than the corners the detector returns.
3. Homography by RANSAC + least squares. With enough points a radial distortion k1 (and k2) is
   also tried; the model with the lowest BIC is chosen (no distortion is added unless the data
   justify it).
4. Monte Carlo uncertainty: the corners are perturbed with the observed residual.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from scipy.ndimage import map_coordinates
from scipy.optimize import least_squares

from ..i18n import msg
from . import template as T
from .core import Calibration, Distortion, apply_h

DETECT_LONG = 2400


def _detector():
    p = cv2.aruco.DetectorParameters()
    p.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_NONE
    p.minMarkerPerimeterRate = 0.02
    p.adaptiveThreshWinSizeMin = 5
    p.adaptiveThreshWinSizeMax = 45
    p.adaptiveThreshWinSizeStep = 8
    return cv2.aruco.ArucoDetector(T._dictionary(), p)


def detect(gray: np.ndarray) -> list[tuple[int, np.ndarray]]:
    """Detect the markers of any template. Returns [(id, 4×2 corners in full-image px)]."""
    h, w = gray.shape
    s = min(1.0, DETECT_LONG / max(h, w))
    g8 = (np.clip(gray, 0, 1) * 255).astype(np.uint8)
    small = cv2.resize(g8, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA) if s < 1 else g8
    corners, ids, _ = _detector().detectMarkers(small)
    out = []
    if ids is None:
        return out
    for c, i in zip(corners, ids.ravel()):
        if T.layout_for_id(int(i)) is None:
            continue
        cf = (c.reshape(4, 2).astype(float) + 0.5) / s - 0.5
        out.append((int(i), cf))
    return out


def _edge_points(gray: np.ndarray, a: np.ndarray, b: np.ndarray, r: float) -> np.ndarray:
    """Sub-pixel points of the black→white edge along side a→b (marker in clockwise order)."""
    L = float(np.linalg.norm(b - a))
    if L < 6:
        return np.zeros((0, 2))
    u = (b - a) / L
    n = np.array([u[1], -u[0]])  # outwards for corners in clockwise order (Y down)
    ts = np.linspace(0.12, 0.88, max(10, int(L * 0.76)))
    base = a[None, :] + ts[:, None] * (b - a)[None, :]
    off = np.arange(-r, r + 1e-9, 0.25)
    q = base[:, None, :] + off[None, :, None] * n[None, None, :]
    prof = map_coordinates(gray, [q[..., 1].ravel(), q[..., 0].ravel()], order=1, mode="nearest").reshape(len(ts), len(off))
    k = max(2, len(off) // 4)
    black = np.median(prof[:, :k], axis=1)
    white = np.median(prof[:, -k:], axis=1)
    lvl = 0.5 * (black + white)
    ok = (white - black) > 0.08
    pts = []
    for i in np.nonzero(ok)[0]:
        p = prof[i]
        above = p >= lvl[i]
        idx = np.nonzero(~above[:-1] & above[1:])[0]
        if idx.size == 0:
            continue
        j = idx[0]
        t = off[j] + (lvl[i] - p[j]) / max(p[j + 1] - p[j], 1e-9) * (off[1] - off[0])
        pts.append(base[i] + t * n)
    return np.array(pts) if pts else np.zeros((0, 2))


def _robust_line(P: np.ndarray):
    for _ in range(2):
        c = P.mean(0)
        _, _, vt = np.linalg.svd(P - c)
        d, nn = vt[0], vt[1]
        res = (P - c) @ nn
        mad = np.median(np.abs(res)) * 1.4826 + 1e-6
        keep = np.abs(res) < 3 * mad
        if keep.sum() < 5 or keep.all():
            break
        P = P[keep]
    return c, d


def refine(gray: np.ndarray, corners: np.ndarray) -> np.ndarray | None:
    side = np.mean([np.linalg.norm(corners[(i + 1) % 4] - corners[i]) for i in range(4)])
    cell = side / 8.0
    r = float(np.clip(0.45 * cell, 1.5, 12.0))
    lines = []
    for i in range(4):
        P = _edge_points(gray, corners[i], corners[(i + 1) % 4], r)
        if len(P) < 6:
            return None
        lines.append(_robust_line(P))
    out = []
    for i in range(4):
        c1, d1 = lines[(i - 1) % 4]
        c2, d2 = lines[i]
        A = np.array([d1, -d2]).T
        if abs(np.linalg.det(A)) < 1e-9:
            return None
        t = np.linalg.solve(A, c2 - c1)
        out.append(c1 + t[0] * d1)
    out = np.array(out)
    if np.max(np.linalg.norm(out - corners, axis=1)) > max(3.0, 0.6 * cell):
        return None  # inconsistent refinement: drop the marker
    return out


# ------------------------------------------------------------------------------------------- model
def _h_from_params(x):
    return np.append(x[:8], 1.0).reshape(3, 3)


def _residuals(x, img, mm, c, f, nk):
    H = _h_from_params(x)
    if nk:
        k1 = x[8]
        k2 = x[9] if nk > 1 else 0.0
        d = Distortion(k1, k2, c[0], c[1], f)
        img = d.undistort(img)
    return (apply_h(H, img) - mm).ravel()


def fit_model(img: np.ndarray, mm: np.ndarray, shape) -> dict:
    """Fit a homography (and distortion if the BIC justifies it). Returns a dict with H, dist, rms, n."""
    h, w = shape
    c = np.array([w / 2.0, h / 2.0])
    f = float(max(w, h))
    H0, mask = cv2.findHomography(img, mm, cv2.RANSAC, 1.0)
    if H0 is None:
        return {}
    inl = mask.ravel().astype(bool)
    img_i, mm_i = img[inl], mm[inl]
    H0 = H0 / H0[2, 2]
    best = None
    n = 2 * len(img_i)
    for nk in (0, 1, 2):
        if nk == 1 and len(img_i) < 24:
            break
        if nk == 2 and len(img_i) < 48:
            break
        x0 = np.concatenate([H0.ravel()[:8], np.zeros(nk)])
        sol = least_squares(_residuals, x0, args=(img_i, mm_i, c, f, nk), method="lm", x_scale="jac")
        rss = float(np.sum(sol.fun ** 2))
        p = 8 + nk
        bic = n * math.log(max(rss, 1e-18) / n) + p * math.log(n)
        cand = {"x": sol.x, "nk": nk, "rss": rss, "bic": bic, "p": p}
        if best is None or bic < best["bic"] - 2.0:  # require a clear improvement
            best = cand
    H = _h_from_params(best["x"])
    dist = None
    if best["nk"]:
        k1 = float(best["x"][8])
        k2 = float(best["x"][9]) if best["nk"] > 1 else 0.0
        dist = Distortion(k1, k2, float(c[0]), float(c[1]), f)
    rms = math.sqrt(best["rss"] / max(1, len(img_i)))  # mm per point (2D)
    sigma = math.sqrt(best["rss"] / max(1, n - best["p"]))  # mm per coordinate
    return {"H": H, "dist": dist, "rms_mm": rms, "sigma_mm": sigma, "n": len(img_i), "n_total": len(img),
            "inliers": inl, "nk": best["nk"]}


def monte_carlo(img_pts, mm_pts, model, eval_px, shape, n_iter=120, seed=0):
    """Relative deviation of the distances between evaluation points when the corners are perturbed."""
    rng = np.random.default_rng(seed)
    dist = model["dist"]
    und = dist.undistort(img_pts) if dist else img_pts
    H = model["H"]
    # noise in px equivalent to the residual observed in mm
    J = np.linalg.norm(apply_h(H, und[:1] + [[1.0, 0.0]]) - apply_h(H, und[:1]))
    sig_px = model["sigma_mm"] / max(J, 1e-9)
    ev = dist.undistort(eval_px) if dist else eval_px
    base = apply_h(H, ev)
    pairs = [(i, j) for i in range(len(ev)) for j in range(i + 1, len(ev))]
    d0 = np.array([np.linalg.norm(base[i] - base[j]) for i, j in pairs])
    rel = []
    for _ in range(n_iter):
        noisy = und + rng.normal(0, sig_px, und.shape)
        Hn, _ = cv2.findHomography(noisy, mm_pts, 0)
        if Hn is None:
            continue
        m = apply_h(Hn, ev)
        d = np.array([np.linalg.norm(m[i] - m[j]) for i, j in pairs])
        rel.append((d - d0) / d0)
    rel = np.array(rel)
    return float(np.sqrt(np.mean(rel ** 2))) if rel.size else 0.0


def calibrate(gray: np.ndarray, detections: list | None = None) -> Calibration | None:
    dets = detections if detections is not None else detect(gray)
    if not dets:
        return None
    # The template is the one with the most markers
    counts: dict[str, int] = {}
    for mid, _ in dets:
        tl = T.layout_for_id(mid)
        counts[tl.key] = counts.get(tl.key, 0) + 1
    key = max(counts, key=counts.get)
    tl = T.layout(key)
    img_pts, mm_pts, used = [], [], []
    for mid, c in dets:
        if mid not in tl.markers:
            continue
        rc = refine(gray, c)
        if rc is None:
            continue
        img_pts.append(rc)
        mm_pts.append(tl.marker_corners_mm(mid))
        used.append(mid)
    if len(used) < 4:
        return None
    img_pts = np.vstack(img_pts)
    mm_pts = np.vstack(mm_pts)
    model = fit_model(img_pts, mm_pts, gray.shape)
    if not model:
        return None
    H, dist = model["H"], model["dist"]
    cal = Calibration(level="markers", H=H, dist=dist)
    # uncertainty evaluated on the corners of the work area
    wz_mm = tl.work_polygon_mm()
    wz_px = cal.mm_to_px(wz_mm)
    sig_rel = monte_carlo(img_pts, mm_pts, model, wz_px, gray.shape)
    cal.sigma_rel = max(sig_rel, 2e-4)
    cal.sigma_abs = model["sigma_mm"]
    n_m = len(used)
    cal.confidence = float(np.clip(0.75 + 0.02 * n_m - 2.0 * model["rms_mm"], 0.3, 0.99))
    # densified work area (follows the lens distortion)
    dense = []
    for i in range(4):
        a, b = wz_mm[i], wz_mm[(i + 1) % 4]
        for t in np.linspace(0, 1, 40, endpoint=False):
            dense.append(a + (b - a) * t)
    cal.work_zone_px = cal.mm_to_px(np.array(dense))
    cal.details.update({
        "template": tl.name, "template_key": tl.key, "markers": n_m, "expected_markers": len(tl.markers),
        "points": model["n"], "residual_rms_mm": round(model["rms_mm"], 4),
        "distortion_model": ["none", "k1", "k1+k2"][model["nk"]],
        "center_px": tuple(cal.mm_to_px(np.array([[(wz_mm[0, 0] + wz_mm[2, 0]) / 2, (wz_mm[0, 1] + wz_mm[2, 1]) / 2]]))[0]),
    })
    if n_m < 6:
        cal.warnings.append(msg("calib.warn.few_markers", n=n_m, total=len(tl.markers)))
    if model["rms_mm"] > 0.15:
        cal.warnings.append(msg("calib.warn.marker_residual", rms=f"{model['rms_mm']:.2f}"))
    cal.warnings.append(msg("calib.warn.check_ruler"))
    cal.details["markers_px"] = [(mid, c.tolist()) for mid, c in dets]
    return cal


def marker_quads_px(cal: Calibration, keys: list[int] | None = None) -> list[np.ndarray]:
    """Quadrilaterals of the template markers (with a white zone of 1 cell) in px."""
    key = cal.details.get("template_key")
    if not key:
        return []
    tl = T.layout(key)
    out = []
    c = T.MARKER / 8
    for mid in tl.markers:
        q = tl.marker_corners_mm(mid) + np.array([[-c, -c], [c, -c], [c, c], [-c, c]])
        out.append(cal.mm_to_px(q))
    return out
