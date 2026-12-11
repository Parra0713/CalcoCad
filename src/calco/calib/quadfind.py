"""Búsqueda de cuadros de calibración por rectas (robusta a cuadros superpuestos o cruzados) y
medición subpíxel de un cuadro a partir de perfiles transversales a sus lados.

Por qué rectas y no regiones: si dos cuadros se cruzan (o una línea atraviesa el cuadro), el interior
queda partido en varias regiones y ninguna es un cuadrado. Las rectas de los lados, en cambio, siguen
ahí: un cuadro es un par de rectas paralelas cruzado por otro par perpendicular, con los cuatro lados
cubiertos de tinta entre las esquinas y sin continuar más allá de ellas.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from scipy.ndimage import map_coordinates
from skimage.morphology import skeletonize


# --------------------------------------------------------------------------------------- utilidades
def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


def _intersect(c1, d1, c2, d2):
    A = np.array([d1, -d2]).T
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    t = np.linalg.solve(A, c2 - c1)
    return c1 + t[0] * d1


def _angle_diff(a, b):
    """Diferencia entre direcciones de recta (mod 180°), en grados."""
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def _robust_fit(P, iters=3):
    keep = np.ones(len(P), bool)
    c = P.mean(0)
    d = np.array([1.0, 0.0])
    for _ in range(iters):
        Q = P[keep]
        c = Q.mean(0)
        _, _, vt = np.linalg.svd(Q - c)
        d = vt[0]
        n = np.array([-d[1], d[0]])
        r = (P - c) @ n
        mad = np.median(np.abs(r[keep])) * 1.4826 + 1e-6
        nk = np.abs(r) < max(3.0 * mad, 0.3)
        if nk.sum() < 5 or (nk == keep).all():
            break
        keep = nk
    n = np.array([-d[1], d[0]])
    res = (P[keep] - c) @ n
    return c, d, float(np.sqrt(np.mean(res ** 2))) if keep.any() else 0.0, int(keep.sum())


def order_quad(q):
    q = np.asarray(q, float)
    c = q.mean(0)
    ang = np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0])
    q = q[np.argsort(ang)]
    k = int(np.argmin(q.sum(1)))
    return np.roll(q, -k, axis=0)


# --------------------------------------------------------------------------------------- segmentos
def line_segments(ink: np.ndarray, w: float, min_len: float) -> list[dict]:
    """Segmentos rectos del esqueleto de la tinta: (centro, dirección, t0, t1, residuo)."""
    sk = skeletonize(ink)
    ys, xs = np.nonzero(sk)
    if ys.size < 10:
        return []
    pts = np.stack([xs, ys], 1).astype(float)
    gap = 2.0 * w + 4.0
    lines = cv2.HoughLinesP(sk.astype(np.uint8) * 255, 1, np.pi / 360, threshold=int(max(8, 0.5 * min_len)),
                            minLineLength=int(max(8, 0.6 * min_len)), maxLineGap=int(gap))
    if lines is None:
        return []
    raw = []
    for x1, y1, x2, y2 in lines.reshape(-1, 4):
        p1, p2 = np.array([x1, y1], float), np.array([x2, y2], float)
        L = float(np.linalg.norm(p2 - p1))
        if L < 3:
            continue
        d = (p2 - p1) / L
        th = math.degrees(math.atan2(d[1], d[0])) % 180.0
        raw.append((L, th, p1, p2, d))
    raw.sort(key=lambda r: -r[0])
    clusters: list[dict] = []
    tol_rho = 1.5 * w + 1.5
    c_th = np.zeros(len(raw))
    c_c = np.zeros((len(raw), 2))
    c_n = np.zeros((len(raw), 2))
    nc = 0
    for _L, th, p1, p2, d in raw:
        mid = (p1 + p2) / 2
        if nc:
            dd = np.abs(c_th[:nc] - th) % 180.0
            dd = np.minimum(dd, 180.0 - dd)
            rho = np.abs(np.sum((mid[None] - c_c[:nc]) * c_n[:nc], axis=1))
            if np.any((dd < 2.5) & (rho < tol_rho)):
                continue
        n = np.array([-d[1], d[0]])
        c_th[nc], c_c[nc], c_n[nc] = th, mid, n
        nc += 1
        clusters.append({"th": th, "c": mid, "d": d, "n": n})
    out = []
    near = max(1.5, 0.6 * w)
    for cl in clusters:
        dist = np.abs((pts - cl["c"]) @ cl["n"])
        sel = pts[dist <= near + 1.0]
        if len(sel) < 8:
            continue
        c, d, _, _ = _robust_fit(sel)
        n = np.array([-d[1], d[0]])
        sel = pts[np.abs((pts - c) @ n) <= near]
        if len(sel) < 8:
            continue
        t = np.sort((sel - c) @ d)
        breaks = np.nonzero(np.diff(t) > gap)[0]
        starts = np.concatenate([[0], breaks + 1])
        ends = np.concatenate([breaks, [len(t) - 1]])
        for a, b in zip(starts, ends):
            if t[b] - t[a] >= min_len:
                run = sel[((sel - c) @ d >= t[a] - 0.5) & ((sel - c) @ d <= t[b] + 0.5)]
                cc, dd, res, _ = _robust_fit(run)
                tt = (run - cc) @ dd
                out.append({"c": cc, "d": dd, "t0": float(tt.min()), "t1": float(tt.max()), "res": res,
                            "th": math.degrees(math.atan2(dd[1], dd[0])) % 180.0})
    # quitar duplicados (dos clusters que terminaron en la misma recta)
    out.sort(key=lambda s_: -(s_["t1"] - s_["t0"]))
    uniq = []
    u_th, u_c, u_d, u_t = [], [], [], []
    for s_ in out:
        if uniq:
            th_a = np.array(u_th)
            dd = np.abs(th_a - s_["th"]) % 180.0
            dd = np.minimum(dd, 180.0 - dd)
            C = np.array(u_c)
            Dd = np.array(u_d)
            Nn = np.stack([-Dd[:, 1], Dd[:, 0]], 1)
            near_ = (dd < 2.0) & (np.abs(np.sum((s_["c"][None] - C) * Nn, axis=1)) < tol_rho)
            dup = False
            for k in np.nonzero(near_)[0]:
                a = ((s_["c"] + s_["d"] * s_["t0"]) - C[k]) @ Dd[k]
                b = ((s_["c"] + s_["d"] * s_["t1"]) - C[k]) @ Dd[k]
                a0, a1 = min(a, b), max(a, b)
                if a0 >= u_t[k][0] - 2 and a1 <= u_t[k][1] + 2:
                    dup = True
                    break
            if dup:
                continue
        uniq.append(s_)
        u_th.append(s_["th"])
        u_c.append(s_["c"])
        u_d.append(s_["d"])
        u_t.append((s_["t0"], s_["t1"]))
    return uniq


# --------------------------------------------------------------------------------------- cuadros
def _coverage(inkd: np.ndarray, a: np.ndarray, b: np.ndarray, step: float = 1.0) -> float:
    L = float(np.linalg.norm(b - a))
    n = max(4, int(L / step))
    t = np.linspace(0, 1, n)
    q = a[None] + t[:, None] * (b - a)[None]
    xi = np.round(q[:, 0]).astype(int)
    yi = np.round(q[:, 1]).astype(int)
    h, w = inkd.shape
    ok = (xi >= 0) & (yi >= 0) & (xi < w) & (yi < h)
    v = np.zeros(n, bool)
    v[ok] = inkd[yi[ok], xi[ok]]
    return float(v.mean())


def find_squares(ink: np.ndarray, w: float, min_side: float, max_side: float, max_aspect: float = 1.45,
                 max_segments: int = 70) -> list[dict]:
    """Cuadros (cuadriláteros casi cuadrados) formados por rectas de tinta. Devuelve candidatos con su
    cuadrilátero aproximado sobre el eje del trazo y un puntaje en [0, 1]."""
    segs = line_segments(ink, w, max(8.0, 0.35 * min_side))
    segs = sorted(segs, key=lambda s_: -(s_["t1"] - s_["t0"]))[:max_segments]
    if len(segs) < 4:
        return []
    inkd = cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    th = np.array([s_["th"] for s_ in segs])
    dth = np.abs(th[:, None] - th[None, :]) % 180.0
    dth = np.minimum(dth, 180.0 - dth)
    pairs = []
    for i in range(len(segs)):
        for j in np.nonzero(dth[i, i + 1:] <= 4.0)[0] + i + 1:
            A, B = segs[i], segs[int(j)]
            nA = np.array([-A["d"][1], A["d"][0]])
            s = abs((B["c"] - A["c"]) @ nA)
            if s < min_side or s > max_side:
                continue
            # solapamiento de las proyecciones a lo largo de A
            b0, b1 = sorted([((B["c"] + B["d"] * B["t0"]) - A["c"]) @ A["d"], ((B["c"] + B["d"] * B["t1"]) - A["c"]) @ A["d"]])
            ov = min(A["t1"], b1) - max(A["t0"], b0)
            if ov < 0.5 * s:
                continue
            pairs.append((i, int(j), s, A["th"]))
    out = []
    if not pairs:
        return out
    pth = np.array([p_[3] for p_ in pairs])
    psep = np.array([p_[2] for p_ in pairs])
    for pi in range(len(pairs)):
        i, j, s, th1 = pairs[pi]
        d = np.abs(pth[pi + 1:] - th1) % 180.0
        d = np.minimum(d, 180.0 - d)
        r_all = psep[pi + 1:] / s
        ok = (np.abs(d - 90.0) <= 10.0) & (r_all <= max_aspect) & (r_all >= 1 / max_aspect)
        for pk in np.nonzero(ok)[0] + pi + 1:
            k, m, s2, th2 = pairs[int(pk)]
            if len({i, j, k, m}) < 4:
                continue
            r = s2 / s
            A, B, Cs, Ds = segs[i], segs[j], segs[k], segs[m]
            P = [_intersect(A["c"], A["d"], Cs["c"], Cs["d"]), _intersect(A["c"], A["d"], Ds["c"], Ds["d"]),
                 _intersect(B["c"], B["d"], Ds["c"], Ds["d"]), _intersect(B["c"], B["d"], Cs["c"], Cs["d"])]
            if any(p is None for p in P):
                continue
            q = order_quad(np.array(P))
            sides = [np.linalg.norm(q[(t + 1) % 4] - q[t]) for t in range(4)]
            if min(sides) < min_side:
                continue
            cov = [_coverage(inkd, q[t], q[(t + 1) % 4]) for t in range(4)]
            if min(cov) < 0.8:
                continue
            # prolongación de cada lado más allá de sus esquinas: un cuadro no continúa
            ext = []
            for t in range(4):
                a, b = q[t], q[(t + 1) % 4]
                u = _unit(b - a)
                e = 0.2 * sides[t]
                ext.append(_coverage(inkd, b + u * (w + 2), b + u * (w + 2 + e)))
                ext.append(_coverage(inkd, a - u * (w + 2), a - u * (w + 2 + e)))
            if max(ext) > 0.45:
                continue
            angs = []
            for t in range(4):
                u = q[(t - 1) % 4] - q[t]
                v = q[(t + 1) % 4] - q[t]
                angs.append(math.degrees(math.acos(np.clip(u @ v / (np.linalg.norm(u) * np.linalg.norm(v)), -1, 1))))
            dev = max(abs(a - 90) for a in angs)
            if dev > 20:
                continue
            straight = max(seg["res"] for seg in (A, B, Cs, Ds))
            score = float(np.mean(cov) * (1 - np.mean(ext)) * (1 - dev / 90.0) * min(r, 1 / r) ** 0.5
                          * math.exp(-straight / max(0.5 * w, 0.6)))
            out.append({"quad": q, "score": score, "cov": float(min(cov)), "ext": float(max(ext)), "side": float(np.mean(sides))})
    # sin duplicados: esquinas casi iguales
    out.sort(key=lambda c: -c["score"])
    keep = []
    for c in out:
        if all(np.max(np.linalg.norm(c["quad"] - k["quad"], axis=1)) > 2 * w + 3 for k in keep):
            keep.append(c)
    return keep


def side_distance(quad: np.ndarray, p) -> float:
    """Distancia mínima de un punto a los lados del cuadrilátero."""
    p = np.asarray(p, float)
    best = 1e18
    for t in range(4):
        a, b = quad[t], quad[(t + 1) % 4]
        ab = b - a
        L2 = float(ab @ ab)
        tt = np.clip(((p - a) @ ab) / max(L2, 1e-12), 0, 1)
        best = min(best, float(np.linalg.norm(p - (a + tt * ab))))
    return best


# --------------------------------------------------------------------------------------- medición
def measure_quad(Dn: np.ndarray, quad: np.ndarray, w: float, off=(0.0, 0.0)) -> dict | None:
    """Mide con precisión subpíxel un cuadro dado su cuadrilátero aproximado (sobre el eje del trazo):
    en cada lado, perfiles transversales localizan los dos bordes del trazo (cruce de media altura);
    se ajustan rectas robustas a los bordes interior y exterior, y las esquinas son intersecciones.
    Las muestras donde el trazo se ensancha (un cruce con otra línea, texto) se descartan."""
    q = order_quad(np.asarray(quad, float) - np.asarray(off, float))
    cen = q.mean(0)
    half = 1.6 * w + 3.0
    offs = np.arange(-half, half + 1e-9, 0.25)
    inner_lines, outer_lines, mids, widths_all, npts = [], [], [], [], []
    for t in range(4):
        a, b = q[t], q[(t + 1) % 4]
        L = float(np.linalg.norm(b - a))
        u = (b - a) / L
        n = np.array([-u[1], u[0]])
        if np.dot(cen - a, n) > 0:
            n = -n  # n apunta hacia afuera del cuadro
        ts = np.linspace(0.12, 0.88, int(np.clip(L * 0.76, 12, 240)))
        base = a[None] + ts[:, None] * (b - a)[None]
        Q = base[:, None, :] + offs[None, :, None] * n[None, None, :]
        prof = map_coordinates(Dn, [Q[..., 1].ravel(), Q[..., 0].ravel()], order=1, mode="nearest").reshape(len(ts), len(offs))
        above = prof >= 0.5
        k0 = np.argmin(np.abs(offs))
        inn, out, wid = [], [], []
        for i in range(len(ts)):
            row = above[i]
            idx = np.nonzero(row)[0]
            if idx.size == 0:
                continue
            j = idx[np.argmin(np.abs(idx - k0))]
            lo = j
            while lo > 0 and row[lo - 1]:
                lo -= 1
            hi = j
            while hi < len(offs) - 1 and row[hi + 1]:
                hi += 1
            if lo == 0 or hi == len(offs) - 1:
                continue  # el trazo no termina dentro de la ventana: cruce u otra línea pegada
            p = prof[i]
            ti = offs[lo - 1] + (0.5 - p[lo - 1]) / max(p[lo] - p[lo - 1], 1e-6) * 0.25
            to = offs[hi] + (p[hi] - 0.5) / max(p[hi] - p[hi + 1], 1e-6) * 0.25
            inn.append(base[i] + ti * n)
            out.append(base[i] + to * n)
            wid.append(to - ti)
        if len(wid) < 8:
            return None
        wid = np.array(wid)
        medw = float(np.median(wid))
        ok = (wid < 1.5 * medw + 0.5) & (wid > 0.5 * medw - 0.5)
        if ok.sum() < 8:
            return None
        inn = np.array(inn)[ok]
        out = np.array(out)[ok]
        ci, di, ri, ni = _robust_fit(inn)
        co, do, ro, no = _robust_fit(out)
        cm, dm, rm, nm_ = _robust_fit((inn + out) / 2)
        inner_lines.append((ci, di, ri))
        outer_lines.append((co, do, ro))
        mids.append((cm, dm, rm))
        widths_all.append(medw)
        npts.append(min(ni, no))

    def corners(lines):
        P = []
        for t in range(4):
            p = _intersect(lines[(t - 1) % 4][0], lines[(t - 1) % 4][1], lines[t][0], lines[t][1])
            if p is None:
                return None
            P.append(p)
        return np.array(P)

    qi, qo, qe = corners(inner_lines), corners(outer_lines), corners(mids)
    if qi is None or qo is None or qe is None:
        return None
    if np.max(np.linalg.norm(qe - q, axis=1)) > 3 * w + 4:
        return None  # la medición se fue lejos de la aproximación: algo no cuadra
    o = np.asarray(off, float)
    straight = max(l[2] for l in inner_lines + outer_lines)
    side = float(np.mean([np.linalg.norm(qe[(t + 1) % 4] - qe[t]) for t in range(4)]))
    return {
        "eje": qe + o, "interior": qi + o, "exterior": qo + o,
        "lado_px": side, "grosor_px": float(np.median(widths_all)), "rectitud_px": float(straight),
        "puntos_lado": int(min(npts)), "ref": tuple(qe.mean(0) + o),
        "sigma_corner_px": float(straight / math.sqrt(max(min(npts), 1)) * 2.0 + 0.05),
        "trazo_px": tuple(((qe[0] + qe[1]) / 2) + o),
    }
