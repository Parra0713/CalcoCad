"""Utilidades de prueba: comparación contra verdad terreno y registro rígido."""

from __future__ import annotations

import numpy as np
import shapely
from shapely.affinity import affine_transform
from shapely.geometry import Polygon


def boundary_points(g: Polygon, step=0.05) -> np.ndarray:
    rings = [g.exterior] + list(g.interiors)
    return np.vstack([np.asarray(shapely.segmentize(r, step).coords) for r in rings])


def match(pieces_polys: list[Polygon], gt: Polygon):
    best, bi = None, 0.0
    for poly in pieces_polys:
        u = poly.union(gt).area
        if u <= 0:
            continue
        iou = poly.intersection(gt).area / u
        if iou > bi:
            bi, best = iou, poly
    return best, bi


def deviation(poly: Polygon, gt: Polygon) -> dict:
    """Desviación simétrica del contorno (mm): máxima (Hausdorff), media y p99."""
    a = boundary_points(gt)
    b = boundary_points(poly)
    d1 = shapely.distance(shapely.points(a), poly.boundary)
    d2 = shapely.distance(shapely.points(b), gt.boundary)
    d = np.concatenate([d1, d2])
    return {"max": float(d.max()), "mean": float(d.mean()), "p99": float(np.percentile(d, 99))}


def all_polys(result) -> list[Polygon]:
    out = []
    for p in result.pieces:
        out.extend(p.final.polygons)
    return out


def rigid_register(src: list[Polygon], dst: list[Polygon], scale_free: bool = False):
    """Alinea `src` con `dst` (rotación + traslación, opcionalmente escala) usando los centroides de
    las piezas emparejadas por área. Devuelve (polígonos transformados, escala estimada)."""
    pairs = []
    for g in dst:
        cand = sorted(src, key=lambda p: abs(p.area - g.area) / g.area)
        if cand and abs(cand[0].area - g.area) / g.area < 0.1:
            pairs.append((cand[0], g))
    A = np.array([[p.centroid.x, p.centroid.y] for p, _ in pairs])
    B = np.array([[g.centroid.x, g.centroid.y] for _, g in pairs])
    ca, cb = A.mean(0), B.mean(0)
    H = (A - ca).T @ (B - cb)
    U, S, Vt = np.linalg.svd(H)
    R = Vt.T @ U.T
    if np.linalg.det(R) < 0:
        Vt[-1] *= -1
        R = Vt.T @ U.T
    s = 1.0
    if scale_free:
        s = np.sum(S) / np.sum((A - ca) ** 2)
    t = cb - s * R @ ca
    m = [s * R[0, 0], s * R[0, 1], s * R[1, 0], s * R[1, 1], t[0], t[1]]
    return [affine_transform(p, m) for p in src], s
