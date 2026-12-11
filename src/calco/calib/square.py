"""Levels 1, 2 and 3: calibration square (hollow square frame of known side, 20 mm by default).

Measurement (shared by the three levels): sub-pixel lines are fitted to the inner and outer edges of
each side of the frame. The default convention measures the side on the stroke CENTRE LINE (mean of
both edges), which cancels the symmetric error of the stroke width; the inner or outer edge can be chosen.

Perspective: a small square fixes the local scale well but the global perspective poorly. The
homography is estimated and, by Monte Carlo with the observed noise of the lines, the projective term
is tested for significance; if it is not significant an affine map is used (more stable). If the parts
are far from the square and the photo is tilted, a warning suggests the marker template.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from skimage.morphology import skeletonize

from .. import curves, segment
from ..i18n import msg
from ..normalize import normalize
from . import quadfind as QF
from .core import Calibration, apply_h

# ------------------------------------------------------------------------------------------ helpers


def _fit_line(P):
    c = P.mean(0)
    _, _, vt = np.linalg.svd(P - c)
    res = (P - c) @ vt[1]
    return c, vt[0], res


def _robust_line(P):
    keep = np.ones(len(P), bool)
    for _ in range(3):
        c, d, res = _fit_line(P[keep])
        r_all = (P - c) @ np.array([-d[1], d[0]])
        mad = np.median(np.abs(r_all[keep])) * 1.4826 + 1e-6
        nk = np.abs(r_all) < 3.5 * mad
        if nk.sum() < 6 or (nk == keep).all():
            break
        keep = nk
    c, d, res = _fit_line(P[keep])
    return c, d, float(np.sqrt(np.mean(res ** 2))), int(keep.sum())


def _intersect(l1, l2):
    c1, d1 = l1[0], l1[1]
    c2, d2 = l2[0], l2[1]
    A = np.array([d1, -d2]).T
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    t = np.linalg.solve(A, c2 - c1)
    return c1 + t[0] * d1


def _order_quad(q):
    c = q.mean(0)
    ang = np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0])
    q = q[np.argsort(ang)]
    k = int(np.argmin(q.sum(1)))
    return np.roll(q, -k, axis=0)


def _side_lines(points: np.ndarray, quad: np.ndarray, trim: float = 0.15):
    """Assign edge points to the 4 sides of the approximate quadrilateral and fit a line per side."""
    lines = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        ab = b - a
        L2 = float(ab @ ab)
        t = ((points - a) @ ab) / L2
        perp = np.abs((points - a) @ np.array([-ab[1], ab[0]])) / math.sqrt(L2)
        sel = (t > trim) & (t < 1 - trim) & (perp < 0.12 * math.sqrt(L2))
        if sel.sum() < 8:
            return None
        lines.append(_robust_line(points[sel]))
    return lines


def _quad_from_lines(lines):
    out = []
    for i in range(4):
        p = _intersect(lines[(i - 1) % 4], lines[i])
        if p is None:
            return None
        out.append(p)
    return np.array(out)


def _quad_ok(q, min_aspect=0.6, angle_tol=35.0) -> tuple[bool, float]:
    sides = [np.linalg.norm(q[(i + 1) % 4] - q[i]) for i in range(4)]
    if min(sides) < 6:
        return False, 0.0
    aspect = (sides[0] + sides[2]) / (sides[1] + sides[3])
    aspect = min(aspect, 1 / aspect)
    angs = []
    for i in range(4):
        u = q[(i - 1) % 4] - q[i]
        v = q[(i + 1) % 4] - q[i]
        angs.append(math.degrees(math.acos(np.clip(u @ v / (np.linalg.norm(u) * np.linalg.norm(v)), -1, 1))))
    dev = max(abs(a - 90) for a in angs)
    if aspect < min_aspect or dev > angle_tol or not cv2.isContourConvex(q.astype(np.float32).reshape(-1, 1, 2)):
        return False, 0.0
    return True, float(aspect * (1 - dev / 90.0))


# ------------------------------------------------------------------------------------------ measurement


def measure_square(gray: np.ndarray, ref_px, sensitivity: float = 0.6, roi: int | None = None, w_hint: float | None = None,
                   min_side: float | None = None):
    """Measure the calibration square pointed at by `ref_px`: a point on its stroke (level 2 click)
    or inside it. Works on growing crops at full resolution.

    It first looks for squares made of lines (works even with overlapping squares or lines crossing it)
    and, if none is found, by the inner region. Returns a dict with the quadrilaterals (centre line,
    inner, outer) in full-image px and quality figures, or None."""
    h, w = gray.shape
    x, y = float(ref_px[0]), float(ref_px[1])
    sizes = [roi] if roi else [160, 320, 640, 1280, 2400]
    prev_R = 0
    for R in sizes:
        # if the square had fit in the previous crop it would have been found already: its side is larger
        ms = max(min_side or 0.0, 0.9 * prev_R)
        prev_R = R
        x0, y0 = int(max(0, x - R)), int(max(0, y - R))
        x1, y1 = int(min(w, x + R + 1)), int(min(h, y + R + 1))
        crop = gray[y0:y1, x0:x1]
        if crop.size < 400:
            continue
        nm = normalize(crop, None, stroke_px=w_hint)
        low, high = segment.thresholds(sensitivity)
        ink = segment.hysteresis(nm.Dn, low, high)
        ink = segment.remove_small(ink, 8)
        lx, ly = int(round(x - x0)), int(round(y - y0))
        lx = min(max(lx, 0), crop.shape[1] - 1)
        ly = min(max(ly, 0), crop.shape[0] - 1)
        ww = float(w_hint) if w_hint else segment.stroke_width(ink).median_px
        best = _measure_by_lines(nm.Dn, ink, (x0, y0), (lx, ly), ww, ms)
        if best is not None:
            return best
        n_r, lab_r = cv2.connectedComponents((~ink).astype(np.uint8), connectivity=4)
        border = set(np.unique(np.concatenate([lab_r[0], lab_r[-1], lab_r[:, 0], lab_r[:, -1]])).tolist())
        cand_labels = []
        if ink[ly, lx]:
            # click on the stroke: enclosed regions next to the stroke
            win = lab_r[max(0, ly - 12):ly + 13, max(0, lx - 12):lx + 13]
            cand_labels = [int(v) for v in np.unique(win) if v != 0 and int(v) not in border]
        else:
            v = int(lab_r[ly, lx])
            if v != 0 and v not in border:
                cand_labels = [v]
        for lab in cand_labels:
            res = _measure_region(nm.Dn, ink, lab_r, lab, (x0, y0))
            if res is not None and (best is None or res["score"] > best["score"]):
                best = res
        if best is not None:
            return best
        # if the region touches the crop edge, enlarge
    return None


def _measure_by_lines(Dn, ink, off, p_local, w, min_side=0.0):
    """Square made of lines that passes through `p_local` (on the stroke) or contains it."""
    hh, ww_ = ink.shape
    cands = QF.find_squares(ink, w, min_side=max(12.0, 4.0 * w, min_side), max_side=0.98 * min(hh, ww_))
    if not cands:
        return None
    lx, ly = p_local
    r = int(np.ceil(2 * w + 3))
    on_stroke = bool(ink[max(0, ly - r):ly + r + 1, max(0, lx - r):lx + r + 1].any())
    sel = []
    for c in cands:
        d = QF.side_distance(c["quad"], (lx, ly))
        inside = cv2.pointPolygonTest(c["quad"].astype(np.float32).reshape(-1, 1, 2), (float(lx), float(ly)), False) > 0
        if (on_stroke and d <= 2 * w + 4) or (not on_stroke and inside):
            sel.append((d if on_stroke else cv2.contourArea(c["quad"].astype(np.float32)), c))
    if not sel:
        return None
    sel.sort(key=lambda t: (round(t[0], 1), -t[1]["score"]))
    c = sel[0][1]
    o = np.asarray(off, float)
    res = QF.measure_quad(Dn, c["quad"] + o, w, off=o)
    if res is None:
        return None
    res["score"] = float(c["score"] * math.exp(-res["straightness_px"] / max(0.35 * res["stroke_width_px"], 0.25)))
    return res


def measure_quad_full(gray: np.ndarray, quad_full: np.ndarray, w: float) -> dict | None:
    """Measure a square (approximate quadrilateral in full-image px) on a full-resolution crop."""
    q = np.asarray(quad_full, float)
    m = 3 * w + 12
    H, W = gray.shape
    x0, y0 = int(max(0, np.floor(q[:, 0].min() - m))), int(max(0, np.floor(q[:, 1].min() - m)))
    x1, y1 = int(min(W, np.ceil(q[:, 0].max() + m))), int(min(H, np.ceil(q[:, 1].max() + m)))
    crop = gray[y0:y1, x0:x1]
    if crop.size < 400:
        return None
    nm = normalize(crop, None, stroke_px=w)
    return QF.measure_quad(nm.Dn, q, w, off=(x0, y0))


def _measure_region(Dn, ink, lab_r, lab, off):
    m = (lab_r == lab).astype(np.uint8)
    area = int(m.sum())
    if area < 60:
        return None
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cnts, key=len).reshape(-1, 2).astype(float)
    peri = cv2.arcLength(c.astype(np.float32).reshape(-1, 1, 2), True)
    approx = cv2.approxPolyDP(c.astype(np.float32).reshape(-1, 1, 2), 0.04 * peri, True).reshape(-1, 2)
    if len(approx) != 4:
        return None
    q0 = _order_quad(approx.astype(float))
    ok, shape_score = _quad_ok(q0)
    if not ok:
        return None
    inner_pts = curves.refine_edge(c, Dn, lab_r, lab)
    inner_lines = _side_lines(inner_pts, q0)
    if inner_lines is None:
        return None
    q_in = _quad_from_lines(inner_lines)
    if q_in is None:
        return None
    # ring: ink next to the region edge; outer edge of the ring
    n_k, lab_k = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
    yy, xx = int(c[0, 1]), int(c[0, 0])
    ring = 0
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
        yv, xv = yy + dy, xx + dx
        if 0 <= yv < ink.shape[0] and 0 <= xv < ink.shape[1] and lab_k[yv, xv]:
            ring = int(lab_k[yv, xv])
            break
    if ring == 0:
        return None
    km = (lab_k == ring).astype(np.uint8)
    oc, _ = cv2.findContours(km, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not oc:
        return None
    oc = max(oc, key=len).reshape(-1, 2).astype(float)
    # the ring must not touch the crop edge
    if oc[:, 0].min() <= 1 or oc[:, 1].min() <= 1 or oc[:, 0].max() >= ink.shape[1] - 2 or oc[:, 1].max() >= ink.shape[0] - 2:
        return None
    outer_pts = curves.refine_edge(oc, Dn, lab_k, ring, region_is_ink=True)
    # approximate outer quad: scale the inner one outwards by the mean stroke width
    q0o = cv2.approxPolyDP(oc.astype(np.float32).reshape(-1, 1, 2), 0.04 * cv2.arcLength(oc.astype(np.float32).reshape(-1, 1, 2), True), True).reshape(-1, 2)
    if len(q0o) != 4:
        return None
    q0o = _order_quad(q0o.astype(float))
    # the ring must be a frame of even width: ink area ≈ perimeter × width
    outer_lines = _side_lines(outer_pts, q0o)
    if outer_lines is None:
        return None
    q_out = _quad_from_lines(outer_lines)
    if q_out is None:
        return None
    # match the order: the outer corner closest to each inner one
    d = np.linalg.norm(q_out[:, None] - q_in[None], axis=2)
    perm = [int(np.argmin(d[:, j])) for j in range(4)]
    if len(set(perm)) != 4:
        return None
    q_out = q_out[perm]
    widths = [np.linalg.norm(q_out[i] - q_in[i]) for i in range(4)]
    side_in = np.mean([np.linalg.norm(q_in[(i + 1) % 4] - q_in[i]) for i in range(4)])
    if max(widths) > 0.4 * side_in:
        return None  # not a thin frame: probably a part
    ring_area = float(km.sum())
    w_est = ring_area / max(1.0, 4 * side_in)
    straight = max(l[2] for l in inner_lines + outer_lines)
    q_c = 0.5 * (q_in + q_out)
    okc, shape_c = _quad_ok(q_c, 0.6, 35)
    if not okc:
        return None
    off = np.array(off, float)
    score = float(shape_c * math.exp(-straight / max(0.35 * w_est, 0.25)))
    npts = min(l[3] for l in inner_lines + outer_lines)
    return {
        "centerline": q_c + off, "interior": q_in + off, "exterior": q_out + off,
        "side_px": float(side_in), "stroke_width_px": float(w_est), "straightness_px": float(straight),
        "side_points": int(npts), "score": score, "ref": tuple(np.array(np.unravel_index(np.argmax(cv2.distanceTransform(m, cv2.DIST_L2, 5)), m.shape))[::-1] + off),
        "sigma_corner_px": float(straight / math.sqrt(max(npts, 1)) * 2.0 + 0.05),
        "stroke_px": tuple((q_c[0] + q_c[1]) / 2 + off),
    }


# ------------------------------------------------------------------------------------------ calibration


def _align_rotation(H: np.ndarray, at) -> np.ndarray:
    """Rotate the mm system so the image X axis stays horizontal (the scale does not change)."""
    p = np.array([at, [at[0] + 10.0, at[1]]])
    m = apply_h(H, p)
    v = m[1] - m[0]
    ang = math.atan2(v[1], v[0])
    R = np.array([[math.cos(-ang), -math.sin(-ang), 0], [math.sin(-ang), math.cos(-ang), 0], [0, 0, 1]])
    return R @ H


def from_quad(quad_px: np.ndarray, side_mm: float, level: str, shape, roi_px: np.ndarray | None = None,
              sigma_corner_px: float = 0.35, n_iter: int = 300, seed: int = 0) -> Calibration:
    """Calibration from the 4 corners of a square of known side."""
    q = _order_quad(np.asarray(quad_px, float))
    dst = np.array([[0, 0], [side_mm, 0], [side_mm, side_mm], [0, side_mm]], float)
    Hp = cv2.getPerspectiveTransform(q.astype(np.float32), dst.astype(np.float32)).astype(float)
    A = cv2.getAffineTransform(q[:3].astype(np.float32), dst[:3].astype(np.float32))
    # least-squares affine map with the 4 corners
    X = np.hstack([q, np.ones((4, 1))])
    sol, *_ = np.linalg.lstsq(X, dst, rcond=None)
    Ha = np.vstack([sol.T, [0, 0, 1]])
    del A
    h, w = shape
    if roi_px is None:
        roi_px = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], float)
    roi = np.asarray(roi_px, float)
    pairs = [(i, j) for i in range(len(roi)) for j in range(i + 1, len(roi))]

    def lengths(H):
        m = apply_h(H, roi)
        return np.array([np.linalg.norm(m[i] - m[j]) for i, j in pairs])

    Lp, La = lengths(Hp), lengths(Ha)
    persp_effect = float(np.max(np.abs(Lp - La) / La))
    rng = np.random.default_rng(seed)
    rel_p, rel_a, eff = [], [], []
    # null hypothesis: the same square WITHOUT perspective (affine projection), with the observed corner noise
    q_null = apply_h(np.linalg.inv(Ha), dst)

    def fit_pair(qq):
        Hn = cv2.getPerspectiveTransform(qq.astype(np.float32), dst.astype(np.float32)).astype(float)
        Xn = np.hstack([qq, np.ones((4, 1))])
        sn, *_ = np.linalg.lstsq(Xn, dst, rcond=None)
        return Hn, np.vstack([sn.T, [0, 0, 1]])

    for _ in range(n_iter):
        noise = rng.normal(0, sigma_corner_px, q.shape)
        Hn, Han = fit_pair(q + noise)
        rel_p.append((lengths(Hn) - Lp) / Lp)
        rel_a.append((lengths(Han) - La) / La)
        H0n, H0a = fit_pair(q_null + noise)
        l0p, l0a = lengths(H0n), lengths(H0a)
        eff.append(np.max(np.abs(l0p - l0a) / l0a))
    noise_eff = float(np.percentile(eff, 95))
    # Model choice, calibrated with synthetic photos of known tilt (0 to 5 %): the error of the affine map
    # grows with the real perspective, the homography's is the extrapolated noise. The homography wins as
    # soon as the estimated effect exceeds ~0.6 times the 95th percentile of the noise (which is conservative).
    use_proj = persp_effect > 0.6 * noise_eff
    H = Hp if use_proj else Ha
    sig = float(np.sqrt(np.mean(np.square(rel_p if use_proj else rel_a))))
    if not use_proj:
        # The affine map ignores the real perspective. It can be the estimated one or any value the noise does
        # not let us tell apart (up to noise_eff): both are added to the uncertainty.
        sig = math.hypot(sig, math.hypot(persp_effect / 2, noise_eff / math.sqrt(12)))
    center = q.mean(0)
    H = _align_rotation(H, center)
    cal = Calibration(level=level, H=H, sigma_rel=max(sig, 5e-4), sigma_abs=0.02)
    cal.details.update({"corners_px": q.tolist(), "side_mm": side_mm, "model": "projective" if use_proj else "affine",
                        "perspective_effect_pct": round(100 * persp_effect, 3), "noise_threshold_pct": round(100 * noise_eff, 3),
                        "center_px": tuple(center)})
    # orthogonality after rectifying (with the chosen model)
    r = apply_h(H, q)
    angs = []
    for i in range(4):
        u, v = r[(i - 1) % 4] - r[i], r[(i + 1) % 4] - r[i]
        angs.append(math.degrees(math.acos(np.clip(u @ v / (np.linalg.norm(u) * np.linalg.norm(v)), -1, 1))))
    sides = [np.linalg.norm(r[(i + 1) % 4] - r[i]) for i in range(4)]
    cal.details["orthogonality_max_dev_deg"] = round(max(abs(a - 90) for a in angs), 3)
    cal.details["side_ratio"] = round(max(sides) / min(sides), 4)
    side_px = np.mean([np.linalg.norm(q[(i + 1) % 4] - q[i]) for i in range(4)])
    dist_far = float(np.max(np.linalg.norm(roi - center, axis=1)))
    cal.details["max_side_distance"] = round(dist_far / side_px, 2)
    if persp_effect > 0.005 and dist_far > 3 * side_px:
        cal.warnings.append(msg("calib.warn.tilted", pct=f"{100 * persp_effect:.1f}", n=f"{dist_far / side_px:.0f}"))
    return cal


def _roi_from_session(session) -> np.ndarray | None:
    try:
        topo = session.topo("preview")
    except Exception:
        return None
    from .. import topology as tp

    pts = []
    for lp in topo.loops:
        if lp.role == tp.ROLE_PIECE and lp.listed:
            x0, y0, x1, y1 = lp.bbox
            pts += [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    if not pts:
        return None
    P = np.array(pts, float)
    P = (P + 0.5) / session.f - 0.5
    x0, y0 = P.min(0)
    x1, y1 = P.max(0)
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])


def find_candidates(session) -> list[dict]:
    """Preview loops shaped like a square frame (not measured yet)."""
    from .. import topology as tp

    topo = session.topo("preview")
    out = []
    for lp in topo.loops:
        if lp.role not in (tp.ROLE_PIECE, tp.ROLE_CALIB) or lp.depth % 2 == 0:
            continue
        x0, y0, x1, y1 = lp.bbox
        m = (topo.nonink_labels[y0:y1 + 1, x0:x1 + 1] == lp.label).astype(np.uint8)
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            continue
        c = max(cnts, key=cv2.contourArea)
        peri = cv2.arcLength(c, True)
        ap = cv2.approxPolyDP(c, 0.04 * peri, True).reshape(-1, 2)
        if len(ap) != 4:
            continue
        ok, sc = _quad_ok(_order_quad(ap.astype(float)), 0.6, 30)
        if not ok:
            continue
        # rectangularity: the loop area almost equal to the quadrilateral's
        fill = lp.area_px / max(cv2.contourArea(ap.astype(np.float32)), 1)
        if fill < 0.93:
            continue
        ref_full = (np.array(lp.ref) + 0.5) / session.f - 0.5
        # crop just large enough for the loop and its stroke (at full resolution)
        half = max(x1 - x0, y1 - y0) / session.f
        roi = int(half + 6 * session.width().median_px + 20)
        out.append({"loop_id": lp.id, "ref": tuple(ref_full), "score0": sc * fill, "roi": roi, "min_side": 0.6 * half})
    return out


def auto_calibrate(session) -> Calibration | None:
    """Level 1: find and measure the square automatically.

    Candidates: squares made of lines in the preview (robust to overlapping squares) and loops shaped
    like a square. All of them are measured at full resolution. If there is more than one plausible
    square none is chosen: they are left in `session.square_candidates` for the user to pick."""
    w_full = session.width().median_px
    f = session.f
    measured = []
    try:
        topo = session.topo("preview")
        ink = topo.ink if topo.ink is not None else session.zoned_ink("preview")
        w_p = max(1.0, w_full * f)
        for c in QF.find_squares(ink, w_p, min_side=max(12.0, 5.0 * w_p), max_side=0.7 * max(ink.shape)):
            q_full = (c["quad"] + 0.5) / f - 0.5
            res = measure_quad_full(session.img.gray, q_full, w_full)
            if res is None:
                continue
            res["score"] = float(c["score"] * math.exp(-res["straightness_px"] / max(0.35 * res["stroke_width_px"], 0.25)))
            measured.append(res)
    except Exception:  # pragma: no cover - the search by regions is still available
        pass
    for c in sorted(find_candidates(session), key=lambda d: -d["score0"])[:6]:
        if any(cv2.pointPolygonTest(np.asarray(m_["centerline"], np.float32).reshape(-1, 1, 2), (float(c["ref"][0]), float(c["ref"][1])), False) > 0
               for m_ in measured):
            continue  # already measured by the line path
        res = measure_square(session.img.gray, c["ref"], sensitivity=session.params.sensitivity, w_hint=w_full,
                             roi=c.get("roi"), min_side=c.get("min_side"))
        if res is None:
            continue
        res["score"] *= c["score0"]
        measured.append(res)
    # A square whose inside is a hole of a part (a traced square hole) is not a reference.
    try:
        tp = session.topo("preview")
        keep = []
        for r in measured:
            c = (np.asarray(r["ref"], float) + 0.5) * f - 0.5
            lp = tp.loop_at(c[0], c[1])
            if lp is not None and lp.depth % 2 == 0:
                continue
            keep.append(r)
        measured = keep
    except Exception:  # pragma: no cover
        pass
    # no duplicates (the same square found by both paths)
    measured.sort(key=lambda r: -r["score"])
    uniq = []
    for r in measured:
        if r["score"] < 0.25:
            continue
        if all(np.max(np.linalg.norm(np.asarray(r["centerline"]) - np.asarray(u["centerline"]), axis=1)) > 2 * w_full + 3 for u in uniq):
            uniq.append(r)
    session.square_candidates = uniq
    if not uniq:
        return None
    best = uniq[0]
    conf = float(np.clip(best["score"], 0, 1))
    if len(uniq) > 1 and uniq[1]["score"] > 0.6 * best["score"]:
        return None  # two equally plausible squares: let the user choose
    cal = calibrate_from_measure(session, best, "auto")
    cal.confidence = conf
    return cal


def calibrate_from_measure(session, res: dict, level: str) -> Calibration:
    conv = session.params.square_convention
    q = res.get(conv) if conv in ("centerline", "interior", "exterior") else res["centerline"]
    roi = _roi_from_session(session)
    cal = from_quad(q, session.params.ref_size_mm, level, session.img.gray.shape, roi_px=roi,
                    sigma_corner_px=res.get("sigma_corner_px", 0.3))
    cal.calib_loop_ref = tuple(res["ref"])
    cal.calib_stroke_px = tuple(res.get("stroke_px") or ((np.asarray(res["centerline"])[0] + np.asarray(res["centerline"])[1]) / 2))
    cal.details.update({"convention": conv, "frame_width_px": round(res["stroke_width_px"], 2),
                        "straightness_px": round(res["straightness_px"], 3), "squares": {k: np.asarray(res[k]).tolist() for k in ("centerline", "interior", "exterior")}})
    mpp = cal.mm_per_px()
    side_mm = session.params.ref_size_mm
    if res["stroke_width_px"] * mpp > 0.08 * side_mm:
        cal.warnings.append(msg("calib.warn.thick_square"))
    return cal


def offset_quad(q: np.ndarray, d: float) -> np.ndarray:
    """Move each side of the quadrilateral `d` px towards its centre (d < 0: outwards)."""
    q = np.asarray(q, float)
    c = q.mean(0)
    lines = []
    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        u = (b - a) / np.linalg.norm(b - a)
        n = np.array([-u[1], u[0]])
        if np.dot(c - a, n) < 0:
            n = -n
        lines.append((a + d * n, u))
    out = []
    for i in range(4):
        p = _intersect(lines[(i - 1) % 4], lines[i])
        out.append(p if p is not None else q[i])
    return np.array(out)


# ------------------------------------------------------------------------------------------ snap


def snap_stroke(gray: np.ndarray, x: float, y: float, w_hint: float, r: int | None = None) -> dict:
    """Snap a click to the centre of the nearest stroke (sub-pixel)."""
    h, w = gray.shape
    R = int(r or max(12, 4 * w_hint))
    x0, y0 = int(max(0, x - R)), int(max(0, y - R))
    x1, y1 = int(min(w, x + R + 1)), int(min(h, y + R + 1))
    crop = gray[y0:y1, x0:x1]
    nm = normalize(crop, None, stroke_px=w_hint)
    ink = nm.Dn > 0.5
    ys, xs = np.nonzero(ink)
    if ys.size == 0:
        return {"x": x, "y": y, "snap": False}
    d2 = (xs + x0 - x) ** 2 + (ys + y0 - y) ** 2
    k = int(np.argmin(d2))
    cx, cy = xs[k], ys[k]
    rr = max(2, int(round(w_hint)))
    sl = (slice(max(0, cy - rr), cy + rr + 1), slice(max(0, cx - rr), cx + rr + 1))
    wts = np.clip(nm.Dn[sl], 0, None) ** 2
    gy, gx = np.mgrid[sl]
    sw = wts.sum()
    if sw <= 0:
        return {"x": float(cx + x0), "y": float(cy + y0), "snap": True}
    return {"x": float((gx * wts).sum() / sw + x0), "y": float((gy * wts).sum() / sw + y0), "snap": True,
            "dist": float(math.sqrt(d2[k]))}


def snap_corner(gray: np.ndarray, x: float, y: float, w_hint: float, r: int | None = None) -> dict:
    """Nearest corner of a stroke (intersection of the two dominant lines, on the centre line)."""
    h, w = gray.shape
    R = int(r or max(20, 6 * w_hint))
    x0, y0 = int(max(0, x - R)), int(max(0, y - R))
    x1, y1 = int(min(w, x + R + 1)), int(min(h, y + R + 1))
    crop = gray[y0:y1, x0:x1]
    nm = normalize(crop, None, stroke_px=w_hint)
    ink = segment.hysteresis(nm.Dn, *segment.thresholds(0.6))
    if ink.sum() < 10:
        return {"x": x, "y": y, "snap": False}
    sk = skeletonize(ink)
    P = np.stack(np.nonzero(sk)[::-1], 1).astype(float)
    if len(P) < 12:
        return {"x": x, "y": y, "snap": False}
    rng = np.random.default_rng(0)
    tol = max(1.0, 0.25 * w_hint)
    best1 = None
    for _ in range(200):
        i, j = rng.choice(len(P), 2, replace=False)
        d = P[j] - P[i]
        if np.linalg.norm(d) < 5:
            continue
        n = np.array([-d[1], d[0]]) / np.linalg.norm(d)
        inl = np.abs((P - P[i]) @ n) < tol
        if best1 is None or inl.sum() > best1.sum():
            best1 = inl
    if best1 is None or best1.sum() < 6:
        return {"x": x, "y": y, "snap": False}
    rest = P[~best1]
    best2 = None
    if len(rest) >= 6:
        c1, d1, _ = _fit_line(P[best1])
        for _ in range(200):
            i, j = rng.choice(len(rest), 2, replace=False)
            d = rest[j] - rest[i]
            if np.linalg.norm(d) < 5:
                continue
            dd = d / np.linalg.norm(d)
            if abs(dd @ d1) > math.cos(math.radians(25)):
                continue  # almost parallel: no corner
            n = np.array([-dd[1], dd[0]])
            inl = np.abs((rest - rest[i]) @ n) < tol
            if best2 is None or inl.sum() > best2.sum():
                best2 = inl
    if best2 is None or best2.sum() < 6:
        return {"x": x, "y": y, "snap": False}
    l1 = _fit_line(P[best1])
    l2 = _fit_line(rest[best2])
    X = _intersect(l1, l2)
    if X is None or np.hypot(X[0] + x0 - x, X[1] + y0 - y) > R:
        return {"x": x, "y": y, "snap": False}
    # Sub-pixel refinement: each arm is refitted with all its pixels weighted by darkness
    # (the stroke's centre line), away from the corner where the arms mix.
    ys, xs = np.nonzero(ink)
    Q = np.stack([xs, ys], 1).astype(float)
    wts = np.clip(nm.Dn[ys, xs], 0, 1.2)
    far = np.linalg.norm(Q - X, axis=1) > 1.5 * w_hint + 2
    refined = []
    for (c, d, _) in (l1, l2):
        n = np.array([-d[1], d[0]])
        sel = far & (np.abs((Q - c) @ n) < 0.8 * w_hint + 1.5) & (((Q - X) @ d) * ((c - X) @ d) > 0)
        if sel.sum() < 10:
            refined = None
            break
        q, ww = Q[sel], wts[sel]
        cm = (q * ww[:, None]).sum(0) / ww.sum()
        C = ((q - cm) * ww[:, None]).T @ (q - cm)
        evals, evecs = np.linalg.eigh(C)
        refined.append((cm, evecs[:, 1]))
    if refined:
        X2 = _intersect(refined[0], refined[1])
        if X2 is not None and np.linalg.norm(X2 - X) < 2 * w_hint + 2:
            X = X2
    return {"x": float(X[0] + x0), "y": float(X[1] + y0), "snap": True}


def snap_mark(gray: np.ndarray, x: float, y: float, w_hint: float) -> dict:
    """Centre of a drawn mark (cross or dot) for inserting holes."""
    c = snap_corner(gray, x, y, w_hint, r=int(max(15, 5 * w_hint)))
    if c["snap"]:
        return c
    s = snap_stroke(gray, x, y, w_hint)
    return s
