"""Nivel 0 (hoja de tamaño conocido): detecta los 4 bordes del papel sobre un fondo más oscuro y
rectifica la hoja completa con el tamaño elegido (A4, Carta, A3 o personalizado)."""

from __future__ import annotations

import cv2
import numpy as np
from scipy.ndimage import map_coordinates

from ..i18n import msg
from .core import Calibration

SIZES = {"carta": (215.9, 279.4), "a4": (210.0, 297.0), "a3": (297.0, 420.0)}
LABELS = {"carta": "calib.paper.letter", "a4": "calib.paper.a4", "a3": "calib.paper.a3", "personalizado": "calib.paper.custom"}


def label(size_key: str):
    """Translatable label of a sheet size (the key itself if it is not a known size)."""
    return msg(LABELS[size_key]) if size_key in LABELS else size_key


def _order(q: np.ndarray) -> np.ndarray:
    """Ordena 4 puntos: arriba-izq, arriba-der, abajo-der, abajo-izq."""
    c = q.mean(0)
    ang = np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0])
    q = q[np.argsort(ang)]  # empieza en arriba-izq aprox (ángulo más negativo)
    s = q.sum(1)
    k = int(np.argmin(s))
    return np.roll(q, -k, axis=0)


def detect_quad(gray: np.ndarray) -> np.ndarray | None:
    """Cuadrilátero aproximado de la hoja (px completos) o None si la hoja llena la imagen."""
    h, w = gray.shape
    s = min(1.0, 1000.0 / max(h, w))
    small = cv2.resize(gray, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    u8 = (np.clip(small, 0, 1) * 255).astype(np.uint8)
    u8 = cv2.GaussianBlur(u8, (0, 0), 2)
    thr, bw = cv2.threshold(u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    c = max(cnts, key=cv2.contourArea)
    area = cv2.contourArea(c)
    if area < 0.15 * small.shape[0] * small.shape[1]:
        return None
    hull = cv2.convexHull(c)
    peri = cv2.arcLength(hull, True)
    approx = None
    for eps in (0.01, 0.02, 0.03, 0.05):
        a = cv2.approxPolyDP(hull, eps * peri, True)
        if len(a) == 4:
            approx = a.reshape(4, 2).astype(float)
            break
    if approx is None:
        return None
    # Si toca el borde de la imagen en más de una esquina, la hoja no se ve completa.
    margin = 3
    touching = np.sum((approx[:, 0] < margin) | (approx[:, 1] < margin) | (approx[:, 0] > small.shape[1] - margin) | (approx[:, 1] > small.shape[0] - margin))
    if touching >= 2:
        return None
    full = (approx + 0.5) / s - 0.5
    return _order(full)


def _refine_side(gray, a, b, r):
    L = float(np.linalg.norm(b - a))
    u = (b - a) / L
    n = np.array([u[1], -u[0]])
    ts = np.linspace(0.1, 0.9, max(20, int(L / 4)))
    base = a[None] + ts[:, None] * (b - a)[None]
    off = np.arange(-r, r + 1e-9, 0.5)
    q = base[:, None, :] + off[None, :, None] * n[None, None, :]
    prof = map_coordinates(gray, [q[..., 1].ravel(), q[..., 0].ravel()], order=1, mode="nearest").reshape(len(ts), len(off))
    k = max(2, len(off) // 5)
    inside = np.median(prof[:, :k], axis=1)
    outside = np.median(prof[:, -k:], axis=1)
    pts = []
    for i in range(len(ts)):
        if inside[i] - outside[i] < 0.08:
            continue
        lvl = 0.5 * (inside[i] + outside[i])
        p = prof[i]
        below = p < lvl
        idx = np.nonzero(~below[:-1] & below[1:])[0]
        if idx.size == 0:
            continue
        j = idx[0]
        t = off[j] + (p[j] - lvl) / max(p[j] - p[j + 1], 1e-9) * (off[1] - off[0])
        pts.append(base[i] + t * n)
    if len(pts) < 8:
        return None
    P = np.array(pts)
    for _ in range(3):
        c = P.mean(0)
        _, _, vt = np.linalg.svd(P - c)
        res = (P - c) @ vt[1]
        mad = np.median(np.abs(res)) * 1.4826 + 1e-6
        keep = np.abs(res) < 3 * mad
        if keep.all() or keep.sum() < 8:
            break
        P = P[keep]
    c = P.mean(0)
    _, _, vt = np.linalg.svd(P - c)
    res = (P - c) @ vt[1]
    return c, vt[0], float(np.sqrt(np.mean(res ** 2)))


def refine_quad(gray: np.ndarray, q: np.ndarray):
    h, w = gray.shape
    r = max(6.0, 0.006 * max(h, w))
    lines = []
    # el papel está "dentro": con el orden horario (Y abajo) la normal (u_y, -u_x) apunta afuera
    for i in range(4):
        res = _refine_side(gray, q[i], q[(i + 1) % 4], r)
        if res is None:
            return None, None
        lines.append(res)
    out = []
    for i in range(4):
        c1, d1, _ = lines[(i - 1) % 4]
        c2, d2, _ = lines[i]
        A = np.array([d1, -d2]).T
        if abs(np.linalg.det(A)) < 1e-9:
            return None, None
        t = np.linalg.solve(A, c2 - c1)
        out.append(c1 + t[0] * d1)
    return np.array(out), max(l[2] for l in lines)


def calibrate(gray: np.ndarray, size_key: str = "auto", custom: tuple | None = None) -> Calibration | None:
    q = detect_quad(gray)
    if q is None:
        return None
    rq, resid = refine_quad(gray, q)
    if rq is None:
        return None
    # lados opuestos promediados: el más corto es el ancho del papel
    s01 = (np.linalg.norm(rq[1] - rq[0]) + np.linalg.norm(rq[2] - rq[3])) / 2
    s12 = (np.linalg.norm(rq[2] - rq[1]) + np.linalg.norm(rq[3] - rq[0])) / 2
    aspect = max(s01, s12) / min(s01, s12)
    guessed = None
    if size_key in ("auto", None, ""):
        # la proporción aparente es solo una pista (la perspectiva la altera); por defecto Carta
        guessed = "a4" if abs(aspect - 1.414) < abs(aspect - 1.294) - 0.02 else "carta"
        size_key = guessed
    if size_key == "personalizado" and custom and custom[0] > 0 and custom[1] > 0:
        W, H = sorted(custom)
    else:
        W, H = SIZES.get(size_key, SIZES["carta"])
    if s01 <= s12:
        dst = np.array([[0, 0], [W, 0], [W, H], [0, H]], float)
    else:
        dst = np.array([[0, 0], [H, 0], [H, W], [0, W]], float)
    Hm = cv2.getPerspectiveTransform(rq.astype(np.float32), dst.astype(np.float32)).astype(float)
    cal = Calibration(level="hoja", H=Hm)
    # Tolerancia de corte del papel (~±1.5 mm) como distribución uniforme + localización de bordes
    cal.sigma_rel = (1.5 / np.sqrt(3)) / max(W, H)
    mpp = float(np.sqrt(abs(np.linalg.det(Hm[:2, :2]))))
    cal.sigma_abs = max(0.05, (resid or 0.5) * mpp)
    cal.confidence = 0.7 if guessed is None else 0.55
    cal.pending = guessed is not None
    inset = 3.0
    zone = dst + np.array([[inset, inset], [-inset, inset], [-inset, -inset], [inset, -inset]])
    dense = []
    for i in range(4):
        a, b = zone[i], zone[(i + 1) % 4]
        for t in np.linspace(0, 1, 20, endpoint=False):
            dense.append(a + (b - a) * t)
    cal.work_zone_px = cal.mm_to_px(np.array(dense))
    cal.details.update({"hoja": label(size_key), "hoja_clave": size_key, "esquinas_px": rq.tolist(),
                        "proporcion_aparente": round(float(aspect), 3), "centro_px": tuple(rq.mean(0))})
    cal.warnings.append(msg("calib.warn.sheet_scale", sheet=label(size_key)))
    if guessed:
        cal.warnings.append(msg("calib.warn.sheet_guessed", sheet=label(guessed)))
    return cal
