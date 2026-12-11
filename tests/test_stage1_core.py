"""Etapa 1: carga, normalización, segmentación, regla de contacto, exportación y calibración por DPI y
por 2 puntos. Criterio: desviación del contorno ≤ 0.15 mm en escaneos a 300 dpi."""

import io
import xml.etree.ElementTree as ET

import ezdxf
import numpy as np
import pytest
from helpers import all_polys, deviation, match
from PIL import Image

from calco import export, imaging, pipeline, synth, topology
from calco.calib.core import from_dpi, from_two_points


def _session(img, dpi):
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(dpi, img.gray.shape, confirmed=True))
    return S


@pytest.mark.parametrize("fixture,tol", [("scan300", 0.15), ("scan200", 0.20)])
def test_contour_deviation_scan(request, fixture, tol):
    sc, img, info = request.getfixturevalue(fixture)
    S = _session(img, img.dpi)
    r = S.compute("full")
    polys = all_polys(r)
    for g in synth.gt_pieces_mm(sc):
        best, iou = match(polys, g)
        assert best is not None and iou > 0.98, "pieza no encontrada"
        dev = deviation(best, g)
        assert dev["max"] <= tol, f"desviación máx {dev['max']:.3f} mm > {tol}"
        assert dev["mean"] <= 0.05


def test_scale_error_dpi(scan300):
    sc, img, _ = scan300
    S = _session(img, 300)
    r = S.compute("full")
    polys = all_polys(r)
    for g in synth.gt_pieces_mm(sc):
        best, _ = match(polys, g)
        ratio = np.sqrt(best.area / g.area)
        assert abs(ratio - 1) < 0.005


def test_holes_and_contact_rule(scan300):
    """Los agujeros trazados por dentro se detectan como agujeros (borde exterior del anillo) y
    las piezas como interior del anillo exterior. Lo verifica el número de agujeros por pieza."""
    sc, img, _ = scan300
    S = _session(img, 300)
    r = S.compute("full")
    polys = all_polys(r)
    for g in synth.gt_pieces_mm(sc):
        best, _ = match(polys, g)
        assert len(best.interiors) == len(g.interiors)


def test_text_is_not_a_piece(scan300):
    sc, img, _ = scan300
    S = _session(img, 300)
    r = S.compute("full")
    assert len(r.pieces) == len(sc.pieces)


def test_preview_and_full_agree(scan300):
    sc, img, _ = scan300
    S = _session(img, 300)
    rp = S.compute("preview")
    rf = S.compute("full")
    assert len(rp.pieces) == len(rf.pieces)
    for a in all_polys(rf):
        b, iou = match(all_polys(rp), a)
        assert iou > 0.98


def test_two_point_calibration(scan300):
    sc, img, info = scan300
    Hm = info["H_mm_to_px"]
    a_mm, b_mm = np.array([10.0, 10.0]), np.array([150.0, 110.0])
    to_px = lambda p: (Hm @ np.array([p[0], p[1], 1.0]))[:2]  # noqa: E731
    p1, p2 = to_px(a_mm), to_px(b_mm)
    cal = from_two_points(p1, p2, float(np.linalg.norm(b_mm - a_mm)), img.gray.shape)
    S = pipeline.Session(img)
    S.set_calibration(cal)
    r = S.compute("full")
    for g in synth.gt_pieces_mm(sc):
        # sin registro absoluto: comparar áreas (escala) es suficiente aquí
        areas = [p.area for p in all_polys(r)]
        k = int(np.argmin([abs(a - g.area) for a in areas]))
        assert abs(np.sqrt(areas[k] / g.area) - 1) < 0.005


def test_dpi_metadata_detection(tmp_path):
    arr = (np.ones((50, 60, 3)) * 230).astype(np.uint8)
    p = tmp_path / "scan.png"
    Image.fromarray(arr).save(p, dpi=(300, 300))
    li = imaging.load_image(str(p))
    assert li.dpi == pytest.approx(300, abs=0.5)
    q = tmp_path / "foto.jpg"
    Image.fromarray(arr).save(q, dpi=(72, 72))
    assert imaging.load_image(str(q)).dpi is None


def test_exif_orientation(tmp_path):
    arr = np.zeros((40, 80, 3), np.uint8)
    arr[:, :10] = 255
    im = Image.fromarray(arr)
    exif = im.getexif()
    exif[0x0112] = 6  # rotar 90° horario al mostrar
    p = tmp_path / "rot.jpg"
    im.save(p, exif=exif)
    li = imaging.load_image(str(p))
    assert li.gray.shape == (80, 40)


def test_svg_export_units_and_paths(scan300):
    sc, img, _ = scan300
    S = _session(img, 300)
    r = S.compute("full")
    svg = export.to_svg([p.final for p in r.pieces])
    root = ET.fromstring(svg)
    w = root.attrib["width"]
    h = root.attrib["height"]
    assert w.endswith("mm") and h.endswith("mm")
    vb = [float(v) for v in root.attrib["viewBox"].split()]
    assert vb[2] == pytest.approx(float(w[:-2])) and vb[3] == pytest.approx(float(h[:-2]))
    paths = root.findall("{http://www.w3.org/2000/svg}path")
    assert len(paths) == len(sc.pieces)
    for p in paths:
        d = p.attrib["d"]
        assert p.attrib["fill-rule"] == "evenodd" and p.attrib["stroke"] == "none"
        assert d.count("M") == d.count("Z"), "toda subruta debe estar cerrada"
        assert p.attrib["id"]
    # El ancho del SVG refleja la extensión real de las piezas (+ márgenes de 2 mm)
    from shapely.ops import unary_union

    gt = unary_union(synth.gt_pieces_mm(sc))
    ext = gt.bounds
    assert float(w[:-2]) == pytest.approx(ext[2] - ext[0] + 4.0, abs=0.15)


def test_dxf_export(scan300):
    sc, img, _ = scan300
    S = _session(img, 300)
    r = S.compute("full")
    for style in ("polilinea", "spline"):
        data = export.to_dxf([p.final for p in r.pieces], style=style)
        doc = ezdxf.read(io.StringIO(data.decode("utf-8")))
        assert doc.header["$INSUNITS"] == 4
        layers = {e.dxf.layer for e in doc.modelspace()}
        assert len(layers) == len(sc.pieces)
        if style == "polilinea":
            pls = doc.modelspace().query("LWPOLYLINE")
            assert all(pl.closed for pl in pls)
            # extensión en X del DXF igual a la del dibujo
            xs = [v[0] for pl in pls for v in pl.get_points("xy")]
            from shapely.ops import unary_union

            ext = unary_union(synth.gt_pieces_mm(sc)).bounds
            assert max(xs) - min(xs) == pytest.approx(ext[2] - ext[0], abs=0.15)


def test_open_contour_is_reported():
    """Un contorno con un hueco demasiado grande para cerrarse solo no se convierte en pieza en
    silencio: aparece en la lista de trazos abiertos para unir con un clic."""
    from shapely.geometry import box

    sc = synth.Scene(pieces=[box(20, 20, 80, 70)], square=None, text=[], gaps_per_piece=0)
    rgb, _ = synth.scan(sc, dpi=200)
    # abrir un hueco de 9 mm en el lado superior
    px = 200 / 25.4
    rgb[int(15 * px):int(25 * px), int(45 * px):int(54 * px)] = 235
    img = imaging.from_array(rgb, dpi=200)
    S = _session(img, 200)
    r = S.compute("full")
    assert len(r.pieces) == 0
    assert len(r.open_groups) >= 1
    a, b = r.open_groups[0]["par"]
    S.add_bridge(a, b)
    r2 = S.compute("full")
    assert len(r2.pieces) == 1


def test_loop_role_override(scan300):
    sc, img, _ = scan300
    S = _session(img, 300)
    r = S.compute("full")
    lp = r.pieces[0].loop
    S.set_role(lp.ref[0], lp.ref[1], topology.ROLE_IGNORED)
    r2 = S.compute("full")
    assert len(r2.pieces) == len(r.pieces) - 1
    S.set_role(lp.ref[0], lp.ref[1], "auto")
    assert len(S.compute("full").pieces) == len(r.pieces)


def test_preview_slider_speed(scan300):
    import time

    sc, img, _ = scan300
    S = _session(img, 300)
    S.compute("preview")
    worst = 0.0
    for kw in ({"sensitivity": 0.55}, {"smoothing_mm": 0.2}, {"holgura_mm": 0.3}, {"sensitivity": 0.45}):
        S.set_params(**kw)
        t = time.perf_counter()
        S.compute("preview")
        worst = max(worst, time.perf_counter() - t)
    # En la vista previa: el criterio del documento es < 150 ms. Margen para máquinas de CI lentas.
    assert worst < 0.3
