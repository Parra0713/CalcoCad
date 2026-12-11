"""Generador de calcos sintéticos con verdad terreno, para las pruebas automáticas.

Modelo del lápiz (lo que hace realmente una punta de radio w/2 apoyada contra la pieza):
- Contorno exterior: la punta recorre la pieza por fuera. El borde del trazo que toca la pieza
  es el CIERRE morfológico de la pieza con un disco de radio w/2: las esquinas convexas quedan
  vivas y las cóncavas se redondean con radio w/2 (la punta no entra en ellas).
- Agujero trazado por dentro: el borde que toca el material es la APERTURA del agujero.
- El borde exterior del trazo (el que no toca nada) tiene grosor irregular.
Todo en mm sobre el papel (Y hacia abajo); la imagen se renderiza con supermuestreo.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np
import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box

from .calib.core import Distortion, apply_h


# ----------------------------------------------------------------------------- formas de prueba
def shape_bracket(x0=20.0, y0=20.0) -> Polygon:
    """Escuadra en L con muesca, filete, agujero redondo y agujero cuadrado."""
    outer = Polygon([(0, 0), (60, 0), (60, 18), (34, 18), (34, 26), (28, 26), (28, 18), (18, 18), (18, 45), (0, 45)])
    # filete en la esquina exterior (0,45) → redondeo de 5 mm
    fil = box(0, 40, 5, 45).difference(Point(5, 40).buffer(5, quad_segs=64))
    outer = outer.difference(fil)
    hole1 = Point(48, 9).buffer(3.5, quad_segs=64)
    hole2 = box(5, 25, 11, 31)
    g = outer.difference(hole1).difference(hole2)
    return translate(g, x0, y0)


def shape_blob(cx=125.0, cy=45.0, r=22.0, seed=3) -> Polygon:
    rng = np.random.default_rng(seed)
    th = np.linspace(0, 2 * np.pi, 720, endpoint=False)
    rad = r * (1 + 0.18 * np.sin(3 * th + 0.4) + 0.08 * np.cos(5 * th + rng.uniform(0, 6)) - 0.12 * np.exp(-((th - 4.4) ** 2) / 0.05))
    pts = np.stack([cx + rad * np.cos(th), cy + rad * np.sin(th)], axis=1)
    g = Polygon(pts)
    return g.difference(Point(cx + 3, cy - 2).buffer(6, quad_segs=64))


def shape_triangle(x0=95.0, y0=78.0) -> Polygon:
    """Cuadrilátero con una esquina aguda (~40°)."""
    g = Polygon([(0, 30), (40, 30), (14, 8), (4, 12)])
    return translate(g, x0, y0)


def shape_washer(cx=40.0, cy=95.0) -> Polygon:
    return Point(cx, cy).buffer(7.0, quad_segs=96).difference(Point(cx, cy).buffer(3.0, quad_segs=64))


def default_pieces() -> list[Polygon]:
    return [shape_bracket(), shape_blob(), shape_triangle(), shape_washer()]


# ----------------------------------------------------------------------------- trazo de lápiz
def _perturb_ring(poly: Polygon, amp: float, rng, outward: bool, step: float = 0.05) -> Polygon:
    ring = np.asarray(poly.exterior.coords)[:-1]
    per = LineString(np.vstack([ring, ring[:1]])).length
    n = max(64, int(per / step))
    s = np.linspace(0, per, n, endpoint=False)
    ls = LineString(np.vstack([ring, ring[:1]]))
    P = np.array([ls.interpolate(v).coords[0] for v in s])
    sm = np.roll(P, -1, 0) - np.roll(P, 1, 0)
    nrm = np.stack([sm[:, 1], -sm[:, 0]], 1)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
    # orientar la normal hacia fuera del polígono
    test = Point(*(P[0] + 0.01 * nrm[0]))
    if poly.contains(test):
        nrm = -nrm
    if not outward:
        nrm = -nrm
    k = np.fft.rfftfreq(n, d=per / n)
    spec = rng.normal(size=k.size) + 1j * rng.normal(size=k.size)
    spec *= np.exp(-(k / 0.35) ** 2)  # irregularidad de longitud de onda ~ 3 mm
    noise = np.fft.irfft(spec, n)
    noise = noise / (np.max(np.abs(noise)) + 1e-12)
    Q = P + (amp * noise)[:, None] * nrm
    return Polygon(Q).buffer(0)


def pencil_stroke(piece: Polygon, w: float, rng, gaps: int = 1, gap_len=(0.5, 1.4)) -> shapely.Geometry:
    """Región de grafito alrededor de una pieza (exterior por fuera, agujeros por dentro)."""
    outer_filled = Polygon(piece.exterior)
    contact_out = outer_filled.buffer(w / 2, quad_segs=32).buffer(-w / 2, quad_segs=32)
    far = _perturb_ring(outer_filled.buffer(w, quad_segs=32), 0.3 * w, rng, outward=True)
    strokes = [far.difference(contact_out)]
    for it in piece.interiors:
        H = Polygon(it)
        contact_in = H.buffer(-w / 2, quad_segs=32).buffer(w / 2, quad_segs=32)
        inner = H.buffer(-w, quad_segs=32)
        if inner.is_empty or inner.area < 0.2:
            strokes.append(contact_in)
            continue
        inner = _perturb_ring(inner if isinstance(inner, Polygon) else max(inner.geoms, key=lambda g: g.area), 0.25 * w, rng, outward=False)
        strokes.append(contact_in.difference(inner))
    g = shapely.union_all(strokes)
    # huecos: el lápiz se levantó
    for _ in range(gaps):
        line = outer_filled.buffer(w / 2).exterior
        s = rng.uniform(0, line.length)
        c = line.interpolate(s)
        L = rng.uniform(*gap_len)
        g = g.difference(Point(c.x, c.y).buffer(L / 2))
    return g


def drawn_square(center, side, w, angle_deg=0.0) -> Polygon:
    sq = box(center[0] - side / 2, center[1] - side / 2, center[0] + side / 2, center[1] + side / 2)
    ring = sq.buffer(w / 2, join_style="mitre").difference(sq.buffer(-w / 2, join_style="mitre"))
    return rotate(ring, angle_deg, origin=center)


# ----------------------------------------------------------------------------- rasterización
def _fill(mask: np.ndarray, geom, scale: float, value=255):
    """Rellena una geometría en mm sobre un lienzo de `scale` px/mm (bordes de píxel en enteros).
    Cada polígono se dibuja en un lienzo propio y se combina con un máximo: así los agujeros de un
    polígono no borran otro polígono que esté dentro de ellos (p. ej. el trazo de un agujero)."""
    if geom.is_empty:
        return
    polys = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
    SH = 8
    H, W = mask.shape
    for p in polys:
        if not isinstance(p, Polygon) or p.is_empty:
            continue
        x0, y0, x1, y1 = p.bounds
        X0, Y0 = max(0, int(x0 * scale) - 2), max(0, int(y0 * scale) - 2)
        X1, Y1 = min(W, int(x1 * scale) + 3), min(H, int(y1 * scale) + 3)
        if X1 <= X0 or Y1 <= Y0:
            continue
        tmp = np.zeros((Y1 - Y0, X1 - X0), np.uint8)
        off = np.array([X0, Y0], float)
        ext = np.round((np.asarray(p.exterior.coords) * scale - 0.5 - off) * (1 << SH)).astype(np.int64)
        cv2.fillPoly(tmp, [ext.astype(np.int32)], value, lineType=cv2.LINE_8, shift=SH)
        for it in p.interiors:
            ii = np.round((np.asarray(it.coords) * scale - 0.5 - off) * (1 << SH)).astype(np.int64)
            cv2.fillPoly(tmp, [ii.astype(np.int32)], 0, lineType=cv2.LINE_8, shift=SH)
        np.maximum(mask[Y0:Y1, X0:X1], tmp, out=mask[Y0:Y1, X0:X1])


@dataclass
class Scene:
    paper_mm: tuple[float, float] = (185.0, 120.0)
    pieces: list[Polygon] = field(default_factory=default_pieces)
    stroke_w: tuple[float, float] = (0.45, 0.65)
    gaps_per_piece: int = 1
    gap_len_mm: tuple[float, float] = (0.5, 1.4)  # largo de cada hueco del lápiz
    square: tuple | None = ((165.0, 95.0), 20.0, 0.5)  # (centro, lado, grosor) eje del trazo
    text: list[tuple] = field(default_factory=lambda: [((60.0, 112.0), "M3 x2")])
    template: object | None = None  # TemplateLayout (marcadores) dibujado en el papel
    graphite_tone: tuple[float, float] = (0.30, 0.55)
    seed: int = 0
    extra_squares: list[tuple] = field(default_factory=list)  # más cuadros (centro, lado, grosor), p. ej. superpuestos
    # Piezas calcadas con mano más suave (índices en `pieces`) y su tono de grafito (más claro = más débil).
    faint_pieces: tuple = ()
    faint_tone: tuple[float, float] = (0.72, 0.80)
    # Grafito poroso como se ve en escaneos de 600+ dpi: fracción del trazo donde el papel queda a la vista
    # y tamaño típico del poro (mm).
    porosity: float = 0.0
    pore_mm: float = 0.035


def render_paper(scene: Scene, px_per_mm: float, ss: int = 3) -> tuple[np.ndarray, dict]:
    """Papel con trazos, en escala de grises float [0,1], a `px_per_mm` (bordes de píxel en enteros)."""
    rng = np.random.default_rng(scene.seed)
    W, H = scene.paper_mm
    S = px_per_mm * ss
    shape_hi = (int(round(H * S)), int(round(W * S)))
    stroke_hi = np.zeros(shape_hi, np.uint8)
    faint_hi = np.zeros(shape_hi, np.uint8) if scene.faint_pieces else None
    widths = []
    for _i, pc in enumerate(scene.pieces):
        w = rng.uniform(*scene.stroke_w)
        widths.append(w)
        _fill(faint_hi if _i in scene.faint_pieces else stroke_hi, pencil_stroke(pc, w, rng, scene.gaps_per_piece, scene.gap_len_mm), S)
    if scene.square is not None:
        c, side, w = scene.square
        _fill(stroke_hi, drawn_square(c, side, w), S)
    for c, side, w in scene.extra_squares:
        _fill(stroke_hi, drawn_square(c, side, w), S)
    for (x, y), txt in scene.text:
        cv2.putText(stroke_hi, txt, (int(x * S), int(y * S)), cv2.FONT_HERSHEY_SIMPLEX, 4.0 * S / 22.0, 255,
                    max(1, int(0.4 * S)), cv2.LINE_AA)
    ink_hi = np.zeros(shape_hi, np.uint8)
    if scene.template is not None:
        scene.template.rasterize(ink_hi, S)
    shape_lo = (int(round(H * px_per_mm)), int(round(W * px_per_mm)))
    size_lo = (shape_lo[1], shape_lo[0])
    alpha = cv2.resize(stroke_hi, size_lo, interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    alpha_f = cv2.resize(faint_hi, size_lo, interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0 if faint_hi is not None else None
    print_alpha = cv2.resize(ink_hi, size_lo, interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    del stroke_hi, ink_hi, faint_hi
    # papel con textura suave y grafito con grano
    paper = 0.93 + 0.012 * cv2.GaussianBlur(rng.normal(size=shape_lo).astype(np.float32), (0, 0), 1.2)
    tone_field = cv2.resize(rng.uniform(*scene.graphite_tone, size=(8, 8)).astype(np.float32), size_lo, interpolation=cv2.INTER_CUBIC)
    grain = 0.05 * cv2.GaussianBlur(rng.normal(size=shape_lo).astype(np.float32), (0, 0), 0.7)
    tone = np.clip(tone_field + grain, 0.15, 0.8)
    if scene.porosity > 0:
        # el grafito se deposita en las crestas del papel: poros de papel limpio dentro del trazo
        sig = max(0.5, scene.pore_mm * px_per_mm / 2.0)
        nz = cv2.GaussianBlur(rng.normal(size=shape_lo).astype(np.float32), (0, 0), sig)
        cover = (nz > np.quantile(nz, scene.porosity)).astype(np.float32)
        cover = cv2.GaussianBlur(cover, (0, 0), 0.5)
        alpha = alpha * cover
        if alpha_f is not None:
            alpha_f = alpha_f * cover
    img = paper * (1 - alpha) + tone * alpha
    if alpha_f is not None:
        ftone = cv2.resize(rng.uniform(*scene.faint_tone, size=(8, 8)).astype(np.float32), size_lo, interpolation=cv2.INTER_CUBIC)
        img = img * (1 - alpha_f) + np.clip(ftone + 0.6 * grain, 0.5, 0.9) * alpha_f
    img = img * (1 - print_alpha) + 0.06 * print_alpha
    return img.astype(np.float32), {"widths": widths}


def scan(scene: Scene, dpi: float = 300.0, noise: float = 0.006, blur: float = 0.5, seed: int = 1) -> tuple[np.ndarray, dict]:
    """Escaneo: proyección ortogonal exacta, iluminación casi uniforme. Devuelve uint8 RGB."""
    rng = np.random.default_rng(seed)
    pxmm = dpi / 25.4
    img, info = render_paper(scene, pxmm)
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    illum = 1.0 - 0.025 * (xx / w) - 0.015 * (yy / h)
    img = img * illum
    if blur > 0:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    img = img + rng.normal(0, noise, img.shape).astype(np.float32)
    u8 = np.clip(img * 255, 0, 255).astype(np.uint8)
    info.update({"px_per_mm": pxmm, "H_mm_to_px": np.array([[pxmm, 0, -0.5], [0, pxmm, -0.5], [0, 0, 1.0]])})
    return np.stack([u8] * 3, -1), info


def photo(scene: Scene, size=(3000, 2250), tilt=0.06, rot_deg=4.0, fill=0.82, k1=-0.04, shadow=True,
          noise=0.012, jpeg_q=90, seed=2, paper_density=18.0, texture: float = 0.0,
          hard_shadow: list | None = None, flat_masks: list | None = None) -> tuple[np.ndarray, dict]:
    """Foto de celular: perspectiva, distorsión de lente, sombra, viñeteo, ruido y JPEG.

    Extras para reproducir fotos reales difíciles:
    - texture: desviación de una textura de papel granulada (≈ 0.015 en fotos reales de celular).
    - hard_shadow: polígonos (mm del papel) con sombra de borde nítido (factor 0.82).
    - flat_masks: [(polígono en mm del papel, gris)] rellenos planos digitales (tachaduras de privacidad,
      objetos encima de la hoja)."""
    rng = np.random.default_rng(seed)
    W, H = scene.paper_mm
    paper, info = render_paper(scene, paper_density, ss=2)
    iw, ih = size
    sc = fill * min(iw / W, ih / H)
    cx, cy = iw / 2, ih / 2
    th = math.radians(rot_deg)
    R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
    corners_mm = np.array([[0, 0], [W, 0], [W, H], [0, H]], float)
    base = (corners_mm - [W / 2, H / 2]) * sc
    # perspectiva: el borde superior se aleja (más angosto), con un poco de asimetría lateral
    persp = np.array([[1 - tilt, 1 - 0.6 * tilt], [1 - tilt, 1 - 0.6 * tilt], [1 + tilt, 1 + 0.4 * tilt], [1 + tilt, 1 + 0.4 * tilt]])
    persp[1] *= 1 - 0.3 * tilt
    persp[2] *= 1 - 0.3 * tilt
    img_pts = (base * persp) @ R.T + [cx, cy]
    Hm = cv2.getPerspectiveTransform(corners_mm.astype(np.float32), img_pts.astype(np.float32)).astype(float)
    dist = Distortion(k1=k1, k2=0.0, cx=cx, cy=cy, f=max(iw, ih)) if k1 else None
    yy, xx = np.mgrid[0:ih, 0:iw].astype(np.float64)
    pts = np.stack([xx.ravel(), yy.ravel()], 1)
    if dist is not None:
        pts = dist.undistort(pts)
    mm = apply_h(np.linalg.inv(Hm), pts)
    mapx = (mm[:, 0] * paper_density - 0.5).reshape(ih, iw).astype(np.float32)
    mapy = (mm[:, 1] * paper_density - 0.5).reshape(ih, iw).astype(np.float32)
    table = 0.28 + 0.03 * cv2.GaussianBlur(rng.normal(size=(ih, iw)).astype(np.float32), (0, 0), 3)
    warped = cv2.remap(paper, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=-1)
    img = np.where(warped < 0, table, warped).astype(np.float32)
    # iluminación: gradiente + viñeteo + sombra suave de la mano/celular
    yy, xx = np.mgrid[0:ih, 0:iw].astype(np.float32)
    illum = 0.92 + 0.10 * (xx / iw) - 0.06 * (yy / ih)
    r2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (0.6 * max(iw, ih)) ** 2
    illum *= 1 - 0.18 * r2
    if shadow:
        sh = np.exp(-(((xx - 0.25 * iw) / (0.22 * iw)) ** 2 + ((yy - 0.85 * ih) / (0.18 * ih)) ** 2))
        illum *= 1 - 0.28 * sh
    def to_img(poly_mm):
        q = apply_h(Hm, np.asarray(poly_mm, float))
        if dist is not None:
            q = dist.distort(q)
        return np.round(q).astype(np.int32)

    if hard_shadow:
        m = np.zeros((ih, iw), np.float32)
        for poly in hard_shadow:
            cv2.fillPoly(m, [to_img(poly)], 1.0)
        m = cv2.GaussianBlur(m, (0, 0), 2.0)
        illum *= 1 - 0.18 * m
    if texture > 0:
        t = cv2.GaussianBlur(rng.normal(size=(ih, iw)).astype(np.float32), (0, 0), 1.0)
        t = t / (t.std() + 1e-9) * texture
        img = img + np.where(warped < 0, 0.0, t).astype(np.float32)
    img = img * illum
    img = cv2.GaussianBlur(img, (0, 0), 0.7)
    img = img + rng.normal(0, noise, img.shape).astype(np.float32)
    for poly, val in flat_masks or []:
        cv2.fillPoly(img, [to_img(poly)], float(val))
    u8 = np.clip(img * 255, 0, 255).astype(np.uint8)
    rgb = np.stack([u8, u8, (u8.astype(np.float32) * 0.97).astype(np.uint8)], -1)  # papel ligeramente cálido
    if jpeg_q:
        ok, enc = cv2.imencode(".jpg", rgb[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, jpeg_q])
        rgb = cv2.imdecode(enc, cv2.IMREAD_COLOR)[..., ::-1].copy()
    info.update({"H_mm_to_px": Hm, "dist": dist, "paper_corners_px": img_pts})
    return rgb, info


def gt_pieces_mm(scene: Scene) -> list[Polygon]:
    return list(scene.pieces)


def ellipse_mm(cx: float, cy: float, a: float, b: float, n: int = 90) -> np.ndarray:
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.stack([cx + a * np.cos(t), cy + b * np.sin(t)], 1)


def hard_case(seed: int = 4, size=(2448, 3264), fill: float = 1.3, tilt: float = 0.005) -> tuple[Scene, np.ndarray, dict]:
    """Réplica de una foto real difícil: papel con textura fuerte, tachaduras planas (una dentro de una
    pieza), sombra de borde nítido que cruza piezas y dos cuadros de referencia superpuestos (el de
    20 mm y otro de 19 mm). La foto está girada 180°."""
    pcs = [translate(g, 25, 30) for g in default_pieces()]
    sc = Scene(paper_mm=(215.9, 279.4), pieces=pcs, square=((160.0, 200.0), 20.0, 0.5),
               text=[((40.0, 200.0), "M3 x2")], gaps_per_piece=1, seed=seed,
               extra_squares=[((165.0, 206.0), 19.0, 0.8)])
    masks = [(ellipse_mm(198.0, 24.0, 22.0, 13.0), 0.62),      # tachadura grande sobre la hoja
             (ellipse_mm(30.0, 235.0, 25.0, 30.0), 0.60),      # otra que llega al borde de la foto
             (ellipse_mm(71.0, 59.0, 3.5, 2.5), 0.80)]          # tachadura clara dentro de una pieza
    shadow = [np.array([[0.0, 115.0], [120.0, 100.0], [140.0, 279.4], [0.0, 279.4]])]
    rgb, info = photo(sc, size=size, tilt=tilt, rot_deg=180.0, fill=fill, k1=0.0, paper_density=16.0, seed=seed,
                      texture=0.018, hard_shadow=shadow, flat_masks=masks)
    return sc, rgb, info


def template_scene(key: str = "carta", square: bool = True, seed: int = 0, gaps: int = 1) -> Scene:
    """Escena sobre la plantilla de marcadores: piezas dentro de la zona de trabajo."""
    from .calib import template as T

    tl = T.layout(key)
    x0, y0, x1, y1 = tl.work_zone
    dx, dy = x0 + 8.0, y0 + 6.0
    pcs = [translate(g, dx - 20.0, dy - 20.0) for g in default_pieces()]
    sq = ((x1 - 22.0, y1 - 22.0), 20.0, 0.5) if square else None
    return Scene(paper_mm=(tl.W, tl.H), pieces=pcs, square=sq, text=[((x0 + 10.0, y1 - 8.0), "M3")],
                 template=tl, seed=seed, gaps_per_piece=gaps)


# ----------------------------------------------------------------------------- línea de comandos
def _gt_svg(scene: Scene) -> str:
    """Verdad terreno en SVG (mm) para comparar a ojo con la salida."""
    from .export import _f

    W, H = scene.paper_mm
    paths = []
    for i, g in enumerate(scene.pieces, 1):
        d = []
        for ring in [g.exterior] + list(g.interiors):
            c = np.asarray(ring.coords)[:-1]
            d.append("M" + " L".join(f"{_f(x)} {_f(y)}" for x, y in c) + " Z")
        paths.append(f'  <path id="verdad_{i}" d="{" ".join(d)}" fill="#000" fill-rule="evenodd"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{_f(W)}mm" height="{_f(H)}mm" viewBox="0 0 {_f(W)} {_f(H)}">\n'
            + "\n".join(paths) + "\n</svg>\n")


def main(argv=None):  # pragma: no cover - utilidad
    """Genera imágenes de ejemplo con su verdad terreno: python -m calco.synth --salida ejemplos"""
    import argparse
    from pathlib import Path

    from PIL import Image

    ap = argparse.ArgumentParser(description="Generador de calcos sintéticos con verdad terreno")
    ap.add_argument("--salida", default="ejemplos")
    a = ap.parse_args(argv)
    out = Path(a.salida)
    out.mkdir(parents=True, exist_ok=True)

    sc = Scene(square=((165.0, 95.0), 20.0, 0.5))
    rgb, _ = scan(sc, dpi=300)
    Image.fromarray(rgb).save(out / "escaneo_300dpi.png", dpi=(300, 300))
    (out / "escaneo_300dpi_verdad.svg").write_text(_gt_svg(sc), encoding="utf-8")

    sc = template_scene("carta", square=True)
    rgb, _ = photo(sc, size=(3024, 4032), tilt=0.07, rot_deg=3, fill=0.86, k1=-0.05, paper_density=18.0)
    Image.fromarray(rgb).save(out / "foto_plantilla_carta.jpg", quality=90)
    (out / "foto_plantilla_carta_verdad.svg").write_text(_gt_svg(sc), encoding="utf-8")

    pcs = [translate(g, 25, 30) for g in default_pieces()]
    sc = Scene(paper_mm=(215.9, 279.4), pieces=pcs, square=((160.0, 200.0), 20.0, 0.5), text=[((40.0, 200.0), "M3 x2")], gaps_per_piece=2)
    rgb, _ = photo(sc, size=(3024, 4032), tilt=0.04, rot_deg=-2, fill=0.86, k1=-0.02, paper_density=18.0, seed=5)
    Image.fromarray(rgb).save(out / "foto_cuadro_20mm.jpg", quality=90)
    (out / "foto_cuadro_20mm_verdad.svg").write_text(_gt_svg(sc), encoding="utf-8")
    print(f"Ejemplos escritos en {out.resolve()}")


if __name__ == "__main__":  # pragma: no cover
    main()
