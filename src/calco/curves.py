"""Curvas: refinamiento subpíxel del borde, suavizado en mm con esquinas vivas, ajuste Bézier y
snap geométrico (rectas, arcos, círculos).

Representación de una trayectoria cerrada: lista de segmentos consecutivos
  ("L", p0, p1)                       recta
  ("A", p0, p1, centro, radio, ccw)   arco circular (ccw en el sistema de la pieza, Y hacia abajo)
  ("C", p0, c1, c2, p1)               Bézier cúbica
El final de cada segmento coincide con el inicio del siguiente y el último cierra en el primero.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.ndimage import gaussian_filter1d, map_coordinates

# ---------------------------------------------------------------------------------------------
# Refinamiento subpíxel


def refine_edge(pts: np.ndarray, Dn: np.ndarray, labels: np.ndarray, label: int, level: float = 0.5,
                region_is_ink: bool = False) -> np.ndarray:
    """Mueve cada punto del contorno de píxeles (centros de píxel de la región) al cruce de media
    altura del perfil de oscuridad, buscando desde la región hacia la tinta. El primer cruce es el
    borde del trazo que mira a la región: el borde de contacto.

    Con `region_is_ink=True` el contorno pertenece a un componente de tinta y se busca desde fuera
    del componente hacia dentro (borde exterior del trazo, modo trazo literal)."""
    P = pts.astype(np.float64)
    n = len(P)
    if n < 8:
        return P
    sm = gaussian_filter1d(P, sigma=2.0, axis=0, mode="wrap")
    tan = np.roll(sm, -1, axis=0) - np.roll(sm, 1, axis=0)
    tn = np.linalg.norm(tan, axis=1, keepdims=True)
    tan = tan / np.maximum(tn, 1e-9)
    nrm = np.stack([tan[:, 1], -tan[:, 0]], axis=1)
    # Orientar la normal hacia fuera de la región (hacia la tinta).
    probe = P + 1.0 * nrm
    xi = np.clip(np.round(probe[:, 0]).astype(int), 0, labels.shape[1] - 1)
    yi = np.clip(np.round(probe[:, 1]).astype(int), 0, labels.shape[0] - 1)
    inside_frac = np.mean(labels[yi, xi] == label)
    if inside_frac > 0.5:
        nrm = -nrm
    if region_is_ink:
        nrm = -nrm  # apunta hacia dentro del trazo; t negativo queda fuera (papel)
        t = np.arange(-3.0, 2.5001, 0.1)
    else:
        t = np.arange(-1.5, 4.0001, 0.1)
    coords = P[:, None, :] + t[None, :, None] * nrm[:, None, :]
    prof = map_coordinates(Dn, [coords[..., 1].ravel(), coords[..., 0].ravel()], order=1, mode="nearest")
    prof = prof.reshape(n, len(t))
    below = prof < level
    cross = below[:, :-1] & ~below[:, 1:]
    has = cross.any(axis=1)
    k = np.argmax(cross, axis=1)
    p0 = prof[np.arange(n), k]
    p1 = prof[np.arange(n), k + 1]
    tc = t[k] + (level - p0) / np.maximum(p1 - p0, 1e-6) * 0.1
    tc = np.where(has, tc, 0.5)  # sin cruce claro: borde binario (medio píxel)
    return P + tc[:, None] * nrm


def _outward_normals(P: np.ndarray, labels: np.ndarray, label: int) -> np.ndarray:
    sm = gaussian_filter1d(P.astype(float), sigma=2.0, axis=0, mode="wrap")
    tan = np.roll(sm, -1, axis=0) - np.roll(sm, 1, axis=0)
    tan /= np.maximum(np.linalg.norm(tan, axis=1, keepdims=True), 1e-9)
    nrm = np.stack([tan[:, 1], -tan[:, 0]], axis=1)
    # ¿Hacia qué lado queda la región? Se cuenta a varias distancias y por ambos lados: el borde refinado
    # (subpíxel) puede quedar 1-2 px dentro del trazo, y mirando solo a 1 px los dos lados son tinta y
    # la orientación salía al azar (las normales quedaban apuntando hacia dentro de la pieza).
    H, W = labels.shape
    plus = minus = 0
    for d in (1.0, 2.0, 3.0, 5.0, 8.0):
        for sgn in (1.0, -1.0):
            probe = P + sgn * d * nrm
            xi = np.clip(np.round(probe[:, 0]).astype(int), 0, W - 1)
            yi = np.clip(np.round(probe[:, 1]).astype(int), 0, H - 1)
            c = int(np.count_nonzero(labels[yi, xi] == label))
            if sgn > 0:
                plus += c
            else:
                minus += c
    if plus > minus:
        nrm = -nrm
    return nrm


def thin_backing_mask(P: np.ndarray, ink: np.ndarray, labels: np.ndarray, label: int, w: float,
                      min_frac: float = 0.45, max_span_w: float = 5.0) -> np.ndarray | None:
    """Marca los tramos donde el lápiz se levantó a medias: el borde de contacto se mete en el trazo y
    detrás queda muy poca tinta (menos de ~0.45 del grosor). Esos tramos se reinterpolan como un hueco.
    Una muesca real de la pieza no se marca porque el trazo la rodea con su grosor completo."""
    n = len(P)
    if n < 10 or w <= 0:
        return None
    nrm = _outward_normals(P, labels, label)
    t = np.arange(0.0, 3.0 * w + 3.0, 0.5)
    q = P[:, None, :] + t[None, :, None] * nrm[:, None, :]
    xi = np.clip(np.round(q[..., 0]).astype(int), 0, ink.shape[1] - 1)
    yi = np.clip(np.round(q[..., 1]).astype(int), 0, ink.shape[0] - 1)
    v = ink[yi, xi]
    has = v.any(axis=1)
    a = np.argmax(v, axis=1)
    # largo de la primera racha de tinta
    after = np.where(np.arange(len(t))[None, :] >= a[:, None], v, True)
    b = np.argmin(after, axis=1)
    b = np.where(after.all(axis=1), len(t), b)
    thick = (b - a) * 0.5
    # Si detrás de la capa fina vuelve a haber tinta, es un hueco interno del trazo (el borde de
    # contacto está bien): no se marca.
    resumes = (np.arange(len(t))[None, :] > b[:, None]) & v
    # Grosor propio de ESTE contorno: con varios objetos, uno calcado con trazo fuerte y grueso sube la
    # mediana global y los calcados más suaves parecerían "lápiz levantado" en todo su recorrido.
    ok = has & ~resumes.any(axis=1)
    if ok.sum() >= 10:
        w = float(min(w, max(1.0, np.median(thick[ok]))))
    # Comparar con el grosor local del mismo trazo (mediana móvil a lo largo del anillo): una muesca
    # deja detrás bastante menos tinta que el trazo a ambos lados, aunque el lápiz sea irregular.
    from scipy.ndimage import median_filter

    win_pts = int(max(9, 6 * w)) | 1
    local = median_filter(thick, size=win_pts, mode="wrap")
    m = has & ~resumes.any(axis=1) & ((thick < min_frac * w) | ((thick < 0.6 * local) & (thick < 0.75 * w)))
    if not m.any():
        return None
    # descartar rachas largas (trazo débil de verdad) y ensanchar las cortas
    out = np.zeros(n, bool)
    grow = int(np.ceil(0.6 * w))
    idx = np.nonzero(m)[0]
    runs = np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1)
    if len(runs) > 1 and runs[0][0] == 0 and runs[-1][-1] == n - 1:
        runs[0] = np.concatenate([runs[-1], runs[0]])
        runs = runs[:-1]
    for r in runs:
        if len(r) > max_span_w * w:
            continue
        if len(r) < max(2.0, 0.75 * w):
            continue  # poro del grano del grafito, no un lápiz levantado (eso abarca al menos ~1 grosor)
        lo, hi = int(r[0]) - grow, int(r[-1]) + grow
        if r[0] > r[-1]:  # racha que da la vuelta
            hi += n
        out[np.arange(lo, hi + 1) % n] = True
    return out if out.any() else None


# ---------------------------------------------------------------------------------------------
# Interpolación de huecos del lápiz


def _angle(u, v) -> float:
    nu, nv = np.linalg.norm(u), np.linalg.norm(v)
    if nu < 1e-12 or nv < 1e-12:
        return 0.0
    return math.acos(float(np.clip(np.dot(u, v) / (nu * nv), -1, 1)))


def _side_points(P: np.ndarray, order: np.ndarray, start: int, step: int, length: float) -> np.ndarray:
    """Puntos consecutivos del anillo desde `start` en dirección `step` hasta acumular `length`."""
    n = len(order)
    pts = [P[order[start % n]]]
    acc = 0.0
    k = start
    for _ in range(n):
        k += step
        q = P[order[k % n]]
        acc += float(np.linalg.norm(q - pts[-1]))
        pts.append(q)
        if acc >= length:
            break
    return np.array(pts)


def _side_model(P, order, start, step, win, tol):
    """Modelo local de un lado del hueco: recta o arco ajustado sobre la mayor ventana (win, win/2,
    win/4) que el modelo explique con residuo < tol. Así una esquina cercana al ancla no contamina
    la tangente. Devuelve (tangente unitaria en el ancla en sentido de avance, curvatura, tipo)."""
    anchor = P[order[start % len(order)]]
    for frac in (1.0, 0.5, 0.25):
        S = _side_points(P, order, start, step, win * frac)
        if len(S) < 4:
            continue
        c, d, r = _fit_line(S)
        rmax = float(np.max(np.abs((S - c) @ np.array([-d[1], d[0]]))))
        fwd = (S[0] - S[-1]) if step < 0 else (S[-1] - S[0])
        span_len = float(np.sum(np.linalg.norm(np.diff(S, axis=0), axis=1)))
        cc, R, dev = fit_circle(S)
        dev_rms = float(np.sqrt(np.mean((np.linalg.norm(S - cc, axis=1) - R) ** 2)))
        # un arco de lado debe ser suave: barrido < ~60° en la ventana (si no, es una esquina)
        is_arc = dev < tol and R >= span_len and r > 1.8 * dev_rms + 0.002
        k_fit = (1.0 / R) if (dev < tol and R > 0) else 0.0
        if r < tol and rmax < 1.5 * tol and not is_arc:
            if np.dot(d, fwd) < 0:
                d = -d
            # se devuelve la curvatura del círculo ajustado: un arco suave casi recto en la ventana
            # sigue "explicando" el giro a través del hueco
            return d, k_fit, "recta", S
        if is_arc:
            rad = anchor - cc
            tg = np.array([-rad[1], rad[0]]) / max(np.linalg.norm(rad), 1e-12)
            if np.dot(tg, fwd) < 0:
                tg = -tg
            return tg, 1.0 / R, "arco", S
    return None, 0.0, "nada", None


def fill_masked_spans(P: np.ndarray, mask: np.ndarray, win: float = 1.0, k: int = 6,
                      corner_deg: float = 35.0, straight_tol: float = 0.025, allow_corners: bool = True,
                      grow: float = 0.0) -> np.ndarray:
    """Reemplaza los tramos del anillo que salieron de un puente (hueco del lápiz) por una curva de
    Hermite entre los bordes reales a ambos lados, con las tangentes de un modelo local (recta o arco)
    de cada lado. Si ambos lados son rectos y forman un ángulo claro, reconstruye la esquina con dos
    rectas (el lápiz suele levantarse justo en las esquinas)."""
    n = len(P)
    if mask is None or not mask.any() or mask.all() or n < 3 * k:
        return P
    P = P.copy()
    m = mask.astype(bool)
    start = int(np.argmin(m))  # un punto no enmascarado
    order = (np.arange(n) + start) % n
    i = 0
    while i < n:
        if not m[order[i]]:
            i += 1
            continue
        j = i
        while j < n and m[order[j]]:
            j += 1
        ia, ib = order[(i - 1) % n], order[j % n]
        A, B = P[ia], P[ib]
        L = float(np.linalg.norm(B - A))
        if L > 1e-9:
            ta, ka, kind_a, _ = _side_model(P, order, i - 1, -1, win, straight_tol)
            tb, kb, kind_b, _ = _side_model(P, order, j, +1, win, straight_tol)
            # ¿Muesca? El tramo se hunde respecto a su cuerda mucho más de lo que explica la curvatura de
            # los lados: se ensancha el tramo para cubrir las paredes de la muesca.
            is_corner = (kind_a == "recta" and kind_b == "recta" and ta is not None and tb is not None
                         and math.degrees(_angle(ta, tb)) > corner_deg)
            if grow > 0 and j - i >= 2 and not is_corner:
                ch = (B - A) / L
                nrm = np.array([-ch[1], ch[0]])
                depth = float(np.max(np.abs((P[order[i:j]] - A) @ nrm)))
                sag = max(ka, kb) * L * L / 8.0
                if depth - sag > 0.8 * grow:
                    extra = depth + grow
                    acc, ii = 0.0, i - 1
                    while ii > i - n // 4 and acc < extra:
                        acc += float(np.linalg.norm(P[order[ii % n]] - P[order[(ii - 1) % n]]))
                        ii -= 1
                    acc, jj = 0.0, j
                    while jj < j + n // 4 and acc < extra and jj < n - 1 + i:
                        acc += float(np.linalg.norm(P[order[(jj + 1) % n]] - P[order[jj % n]]))
                        jj += 1
                    i, j = ii + 1, jj
                    ia, ib = order[(i - 1) % n], order[j % n]
                    A, B = P[ia], P[ib]
                    L = float(np.linalg.norm(B - A))
                    ta, ka, kind_a, _ = _side_model(P, order, i - 1, -1, win, straight_tol)
                    tb, kb, kind_b, _ = _side_model(P, order, j, +1, win, straight_tol)
        span = order[np.arange(i, j) % n]
        if L > 1e-9:
            chord = (B - A) / L
            ta = chord if ta is None else ta
            tb = chord if tb is None else tb
            t = np.linspace(0, 1, len(span) + 2)[1:-1]
            X = None
            ang = math.degrees(_angle(ta, tb))
            explained = math.degrees(max(ka, kb) * (L + win))
            straight_a = kind_a == "recta" and ka * (L + win) < math.radians(8)
            straight_b = kind_b == "recta" and kb * (L + win) < math.radians(8)
            if allow_corners and straight_a and straight_b and ang > corner_deg and ang > explained + 20.0:
                X = _intersect(A, ta, B, tb)
                if X is not None and not (np.dot(X - A, ta) > -1e-6 and np.dot(B - X, tb) > -1e-6
                                          and np.linalg.norm(X - A) < 3 * L + win):
                    X = None
            if X is not None:
                l1 = np.linalg.norm(X - A)
                l2 = np.linalg.norm(B - X)
                s_ = t * (l1 + l2)
                Q = np.where((s_ <= l1)[:, None], A + (X - A) * (s_ / max(l1, 1e-12))[:, None],
                             X + (B - X) * ((s_ - l1) / max(l2, 1e-12))[:, None])
            else:
                h00 = 2 * t ** 3 - 3 * t ** 2 + 1
                h10 = t ** 3 - 2 * t ** 2 + t
                h01 = -2 * t ** 3 + 3 * t ** 2
                h11 = t ** 3 - t ** 2
                Q = h00[:, None] * A + h10[:, None] * ta * L + h01[:, None] * B + h11[:, None] * tb * L
            P[span] = Q
        i = j
    return P


# ---------------------------------------------------------------------------------------------
# Utilidades de polilíneas


def ring_length(P: np.ndarray, closed: bool = True) -> float:
    d = np.diff(np.vstack([P, P[:1]]) if closed else P, axis=0)
    return float(np.sum(np.hypot(d[:, 0], d[:, 1])))


def resample(P: np.ndarray, step: float, closed: bool = True) -> np.ndarray:
    Q = np.vstack([P, P[:1]]) if closed else P
    d = np.hypot(*np.diff(Q, axis=0).T)
    s = np.concatenate([[0], np.cumsum(d)])
    L = s[-1]
    if L <= 0:
        return P.copy()
    n = max(4, int(round(L / step)))
    if closed:
        si = np.linspace(0, L, n, endpoint=False)
    else:
        si = np.linspace(0, L, n)
    return np.stack([np.interp(si, s, Q[:, 0]), np.interp(si, s, Q[:, 1])], axis=1)


def signed_area(P: np.ndarray) -> float:
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _turn(P: np.ndarray, k: int) -> np.ndarray:
    a = np.roll(P, k, axis=0) - P
    b = np.roll(P, -k, axis=0) - P
    na = np.linalg.norm(a, axis=1)
    nb = np.linalg.norm(b, axis=1)
    cosang = np.sum(a * b, axis=1) / np.maximum(na * nb, 1e-12)
    ang = np.arccos(np.clip(cosang, -1, 1))
    return np.pi - ang  # 0 = recto, pi = vuelta completa


def detect_corners(P: np.ndarray, step: float, scale: float, min_angle_deg: float = 30.0) -> list[int]:
    """Esquinas por ángulo de giro a dos escalas: una esquina real mantiene su giro al reducir la
    escala; un arco suave lo reduce a la mitad. Así un redondeo no se confunde con una esquina."""
    n = len(P)
    k = max(2, int(round(scale / step)))
    if n < 4 * k + 2:
        return []
    t1 = _turn(P, k)
    t2 = _turn(P, max(1, k // 2))
    thr = math.radians(min_angle_deg)
    cand = (t1 > thr) & (t2 > 0.72 * t1)
    idx = []
    order = np.argsort(-t1)
    taken = np.zeros(n, bool)
    for i in order:
        if not cand[i]:
            continue
        if t1[i] <= thr:
            break
        if taken[i]:
            continue
        idx.append(int(i))
        for d in range(-k, k + 1):
            taken[(i + d) % n] = True
    return sorted(idx)


def _fit_line(Q: np.ndarray):
    c = Q.mean(axis=0)
    u, s, vt = np.linalg.svd(Q - c)
    d = vt[0]
    resid = np.abs((Q - c) @ vt[1])
    return c, d, float(np.sqrt(np.mean(resid ** 2))) if len(Q) else 0.0


def _intersect(c1, d1, c2, d2):
    A = np.array([d1, -d2]).T
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    t = np.linalg.solve(A, c2 - c1)
    return c1 + t[0] * d1


def sharpen_corners(P: np.ndarray, corners: list[int], step: float, round_zone: float, fit_len: float,
                    max_shift: float, straight_tol: float) -> tuple[np.ndarray, list[int]]:
    """Restituye esquinas vivas redondeadas por la punta del lápiz: ajusta rectas a ambos lados y
    las intersecta. Solo si ambos lados son rectos cerca de la esquina."""
    if not corners:
        return P, corners
    n = len(P)
    g = max(1, int(round(round_zone / step)))
    f = max(4, int(round(fit_len / step)))
    newP = P.copy()
    replaced = {}
    for c in corners:
        left = np.array([P[(c - g - j) % n] for j in range(f)])
        right = np.array([P[(c + g + j) % n] for j in range(f)])
        c1, d1, r1 = _fit_line(left)
        c2, d2, r2 = _fit_line(right)
        if r1 > straight_tol or r2 > straight_tol:
            continue
        X = _intersect(c1, d1, c2, d2)
        if X is None or np.linalg.norm(X - P[c]) > max_shift:
            continue
        ang = math.degrees(math.acos(min(1, abs(float(np.dot(d1, d2))))))
        if ang < 20:
            continue
        a = P[(c - g) % n]
        b = P[(c + g) % n]
        for j in range(-g + 1, g):
            frac = (j + g) / (2 * g)
            if frac <= 0.5:
                q = a + (X - a) * (frac / 0.5)
            else:
                q = X + (b - X) * ((frac - 0.5) / 0.5)
            replaced[(c + j) % n] = q
        replaced[c] = X
    for i, q in replaced.items():
        newP[i] = q
    return newP, corners


def _smooth_open(Q: np.ndarray, sigma_pts: float) -> np.ndarray:
    """Suaviza una polilínea abierta dejando fijos sus extremos (reflexión impar)."""
    if sigma_pts <= 0.3 or len(Q) < 5:
        return Q.copy()
    pad = int(min(len(Q) - 1, math.ceil(3 * sigma_pts)))
    head = 2 * Q[0] - Q[1:pad + 1][::-1]
    tail = 2 * Q[-1] - Q[-pad - 1:-1][::-1]
    ext = np.vstack([head, Q, tail])
    sm = gaussian_filter1d(ext, sigma=sigma_pts, axis=0, mode="nearest")[pad:pad + len(Q)]
    sm[0], sm[-1] = Q[0], Q[-1]
    return sm


def smooth_ring(P: np.ndarray, corners: list[int], step: float, sigma: float) -> np.ndarray:
    sp = sigma / step
    if not corners:
        return gaussian_filter1d(P, sigma=sp, axis=0, mode="wrap") if sp > 0.3 else P.copy()
    n = len(P)
    out = P.copy()
    cs = sorted(corners)
    for a, b in zip(cs, cs[1:] + [cs[0] + n]):
        idx = np.arange(a, b + 1) % n
        out[idx] = _smooth_open(P[idx], sp)
    return out


# ---------------------------------------------------------------------------------------------
# Bézier (Schneider, "An Algorithm for Automatically Fitting Digitized Curves", Graphics Gems 1990)


def _bez(ctrl, t):
    t = np.asarray(t)[:, None]
    mt = 1 - t
    return mt ** 3 * ctrl[0] + 3 * mt ** 2 * t * ctrl[1] + 3 * mt * t ** 2 * ctrl[2] + t ** 3 * ctrl[3]


def _bez_d1(ctrl, t):
    t = np.asarray(t)[:, None]
    mt = 1 - t
    return 3 * mt ** 2 * (ctrl[1] - ctrl[0]) + 6 * mt * t * (ctrl[2] - ctrl[1]) + 3 * t ** 2 * (ctrl[3] - ctrl[2])


def _bez_d2(ctrl, t):
    t = np.asarray(t)[:, None]
    return 6 * (1 - t) * (ctrl[2] - 2 * ctrl[1] + ctrl[0]) + 6 * t * (ctrl[3] - 2 * ctrl[2] + ctrl[1])


def _chord_param(Q):
    d = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(Q, axis=0).T))])
    return d / d[-1] if d[-1] > 0 else np.linspace(0, 1, len(Q))


def _generate(Q, u, t1, t2):
    p0, p3 = Q[0], Q[-1]
    b0 = (1 - u) ** 3
    b1 = 3 * u * (1 - u) ** 2
    b2 = 3 * u ** 2 * (1 - u)
    b3 = u ** 3
    A1 = b1[:, None] * t1
    A2 = b2[:, None] * t2
    C = np.array([[np.sum(A1 * A1), np.sum(A1 * A2)], [np.sum(A1 * A2), np.sum(A2 * A2)]])
    tmp = Q - (b0 + b1)[:, None] * p0 - (b2 + b3)[:, None] * p3
    X = np.array([np.sum(A1 * tmp), np.sum(A2 * tmp)])
    det = C[0, 0] * C[1, 1] - C[0, 1] * C[1, 0]
    seg = np.linalg.norm(p3 - p0)
    if abs(det) > 1e-12:
        a1 = (X[0] * C[1, 1] - X[1] * C[0, 1]) / det
        a2 = (C[0, 0] * X[1] - C[1, 0] * X[0]) / det
    else:
        a1 = a2 = seg / 3
    eps = 1e-6 * seg
    if a1 < eps or a2 < eps:
        a1 = a2 = seg / 3
    return np.array([p0, p0 + t1 * a1, p3 + t2 * a2, p3])


def _max_err(Q, ctrl, u):
    d = np.linalg.norm(_bez(ctrl, u) - Q, axis=1)
    i = int(np.argmax(d))
    return float(d[i]), i


def _reparam(Q, ctrl, u):
    p = _bez(ctrl, u) - Q
    d1 = _bez_d1(ctrl, u)
    d2 = _bez_d2(ctrl, u)
    num = np.sum(p * d1, axis=1)
    den = np.sum(d1 * d1, axis=1) + np.sum(p * d2, axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        step = np.where(np.abs(den) > 1e-12, num / np.where(np.abs(den) > 1e-12, den, 1.0), 0.0)
    nu = u - np.nan_to_num(step, nan=0.0, posinf=0.0, neginf=0.0)
    nu = np.clip(nu, 0, 1)
    nu[0], nu[-1] = 0, 1
    return np.maximum.accumulate(nu)


def _unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def _end_tangent(Q, forward: bool, k: int = 4):
    k = min(k, len(Q) - 1)
    if forward:
        return _unit(Q[k] - Q[0])
    return _unit(Q[-1 - k] - Q[-1])


def fit_cubic(Q: np.ndarray, t1: np.ndarray, t2: np.ndarray, tol: float, depth: int = 0) -> list[np.ndarray]:
    if not (np.isfinite(t1).all() and np.isfinite(t2).all()):
        t1 = t2 = None
    if t1 is None or np.linalg.norm(t1) < 1e-9 or np.linalg.norm(t2) < 1e-9:
        ch = _unit(Q[-1] - Q[0])
        t1, t2 = ch, -ch
    if len(Q) == 2:
        dist = np.linalg.norm(Q[1] - Q[0]) / 3
        return [np.array([Q[0], Q[0] + t1 * dist, Q[1] + t2 * dist, Q[1]])]
    u = _chord_param(Q)
    ctrl = _generate(Q, u, t1, t2)
    err, split = _max_err(Q, ctrl, u)
    if err < tol:
        return [ctrl]
    if err < tol * 6:
        for _ in range(6):
            u = _reparam(Q, ctrl, u)
            ctrl = _generate(Q, u, t1, t2)
            err, split = _max_err(Q, ctrl, u)
            if err < tol:
                return [ctrl]
    if depth > 40 or len(Q) < 4:
        return [ctrl]
    split = int(np.clip(split, 1, len(Q) - 2))
    tc = _unit(Q[split - 1] - Q[split + 1])
    return fit_cubic(Q[: split + 1], t1, tc, tol, depth + 1) + fit_cubic(Q[split:], -tc, t2, tol, depth + 1)


def ring_to_path(P: np.ndarray, corners: list[int], tol: float) -> list[tuple]:
    """Ajusta una trayectoria cerrada de Béziers con continuidad tangente salvo en las esquinas."""
    n = len(P)
    segs: list[tuple] = []
    if not corners:
        # Cerrada suave: arrancamos en un punto cualquiera con la misma tangente en ambos extremos.
        Q = np.vstack([P, P[:1]])
        t = _unit(P[1] - P[-1])
        for c in fit_cubic(Q, t, -t, tol):
            segs.append(("C", c[0], c[1], c[2], c[3]))
        return segs
    cs = sorted(corners)
    for a, b in zip(cs, cs[1:] + [cs[0] + n]):
        idx = np.arange(a, b + 1) % n
        Q = P[idx]
        if len(Q) < 2:
            continue
        if len(Q) <= 3:
            segs.append(("L", Q[0], Q[-1]))
            continue
        for c in fit_cubic(Q, _end_tangent(Q, True), _end_tangent(Q, False), tol):
            segs.append(("C", c[0], c[1], c[2], c[3]))
    return segs


# ---------------------------------------------------------------------------------------------
# Aplanado de trayectorias


def arc_points(p0, p1, center, radius, ccw, tol=0.005):
    a0 = math.atan2(p0[1] - center[1], p0[0] - center[0])
    a1 = math.atan2(p1[1] - center[1], p1[0] - center[0])
    if ccw:
        while a1 <= a0:
            a1 += 2 * math.pi
    else:
        while a1 >= a0:
            a1 -= 2 * math.pi
    sweep = abs(a1 - a0)
    dth = 2 * math.acos(max(-1.0, 1 - tol / max(radius, 1e-9))) if radius > tol else 0.5
    n = max(2, int(math.ceil(sweep / max(dth, 1e-3))) + 1)
    th = np.linspace(a0, a1, n)
    return np.stack([center[0] + radius * np.cos(th), center[1] + radius * np.sin(th)], axis=1)


def flatten_path(segs: list[tuple], tol: float = 0.005) -> np.ndarray:
    pts = []
    for s in segs:
        if s[0] == "L":
            pts.append(np.asarray(s[1])[None])
        elif s[0] == "A":
            pts.append(arc_points(s[1], s[2], s[3], s[4], s[5], tol)[:-1])
        else:
            ctrl = np.array(s[1:5])
            ln = np.linalg.norm(ctrl[1] - ctrl[0]) + np.linalg.norm(ctrl[2] - ctrl[1]) + np.linalg.norm(ctrl[3] - ctrl[2])
            n = int(min(400, max(4, math.ceil(math.sqrt(ln / max(tol, 1e-6)) * 0.9))))
            pts.append(_bez(ctrl, np.linspace(0, 1, n, endpoint=False)))
    if not pts:
        return np.zeros((0, 2))
    return np.vstack(pts)


def path_max_dev(segs: list[tuple], P: np.ndarray) -> float:
    """Desviación máxima (mm) entre los puntos originales y la trayectoria ajustada."""
    from shapely.geometry import LinearRing, Point  # noqa: F401  (import local para no cargar en arranque)
    from shapely import distance, points, linearrings

    F = flatten_path(segs, tol=0.002)
    if len(F) < 3:
        return float("inf")
    ring = linearrings(F)
    return float(np.max(distance(points(P), ring)))


# ---------------------------------------------------------------------------------------------
# Snap geométrico: rectas, arcos y círculos


def fit_circle(Q: np.ndarray):
    """Ajuste algebraico de Kåsa refinado con Gauss-Newton geométrico."""
    x, y = Q[:, 0], Q[:, 1]
    A = np.stack([x, y, np.ones_like(x)], axis=1)
    b = x ** 2 + y ** 2
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy = sol[0] / 2, sol[1] / 2
    r = math.sqrt(max(sol[2] + cx ** 2 + cy ** 2, 1e-12))
    c = np.array([cx, cy])
    for _ in range(10):
        d = Q - c
        dist = np.linalg.norm(d, axis=1)
        dist = np.maximum(dist, 1e-12)
        J = np.stack([-d[:, 0] / dist, -d[:, 1] / dist, -np.ones(len(Q))], axis=1)
        res = dist - r
        step, *_ = np.linalg.lstsq(J, -res, rcond=None)
        c = c + step[:2]
        r = r + step[2]
        if np.linalg.norm(step) < 1e-9:
            break
    dev = float(np.max(np.abs(np.linalg.norm(Q - c, axis=1) - r)))
    return c, abs(r), dev


def snap_primitives(P: np.ndarray, corners: list[int], tol: float, min_len: float):
    """Intenta reemplazar cada tramo entre esquinas por recta o arco. Devuelve (segmentos, informe).
    Un tramo se reemplaza solo si su desviación máxima es ≤ tol."""
    n = len(P)
    report = []
    if not corners:
        c, r, dev = fit_circle(P)
        if dev <= tol and r > min_len / 4:
            # círculo completo como dos arcos (SVG y DXF lo representan sin ambigüedad)
            ccw = signed_area(P) > 0
            a = c + np.array([r, 0.0])
            b = c - np.array([r, 0.0])
            report.append({"tipo": "círculo", "radio_mm": r, "desviacion_mm": dev, "aplicado": True})
            return [("A", a, b, c, r, ccw), ("A", b, a, c, r, ccw)], report
        report.append({"tipo": "círculo", "radio_mm": r, "desviacion_mm": dev, "aplicado": False})
        return None, report
    segs = []
    cs = sorted(corners)
    any_applied = False
    for a, b in zip(cs, cs[1:] + [cs[0] + n]):
        idx = np.arange(a, b + 1) % n
        Q = P[idx]
        length = ring_length(Q, closed=False)
        p0, p1 = Q[0], Q[-1]
        # recta
        d = _unit(p1 - p0)
        nrm = np.array([-d[1], d[0]])
        dev_line = float(np.max(np.abs((Q - p0) @ nrm))) if len(Q) > 2 else 0.0
        if dev_line <= tol and length >= min_len:
            segs.append(("L", p0, p1))
            report.append({"tipo": "recta", "largo_mm": length, "desviacion_mm": dev_line, "aplicado": True})
            any_applied = True
            continue
        if len(Q) >= 6 and length >= min_len:
            c, r, dev = fit_circle(Q)
            # El arco debe pasar por los extremos: reajustamos el radio al promedio de ambos extremos.
            if dev <= tol and r < 50 * length:
                r0 = np.linalg.norm(p0 - c)
                r1 = np.linalg.norm(p1 - c)
                if abs(r0 - r1) <= tol:
                    mid = Q[len(Q) // 2] - c
                    v0 = p0 - c
                    p1 - c
                    cross = v0[0] * mid[1] - v0[1] * mid[0]
                    ccw = cross > 0
                    segs.append(("A", p0, p1, c, (r0 + r1) / 2, ccw))
                    report.append({"tipo": "arco", "radio_mm": r, "desviacion_mm": dev, "aplicado": True})
                    any_applied = True
                    continue
            report.append({"tipo": "curva libre", "largo_mm": length,
                           "desviacion_mm": min(dev, dev_line) if len(Q) >= 6 else dev_line, "aplicado": False})
        else:
            report.append({"tipo": "tramo corto", "largo_mm": length, "desviacion_mm": dev_line, "aplicado": False})
        segs.append(None)  # tramo libre: se rellena con Bézier
    return (segs if any_applied else None), report
