"""Etapa 2: plantilla con marcadores y Nivel 0 (marcadores, DPI, hoja)."""

import re

import numpy as np
import pytest
from helpers import all_polys, deviation, match

from calco import pipeline, synth, topology
from calco.calib import markers, paper
from calco.calib import template as T


@pytest.mark.parametrize("key", ["carta", "a4", "a3"])
def test_template_pdf(key):
    data = T.pdf_bytes(key)
    assert data[:5] == b"%PDF-"
    tl = T.layout(key)
    m = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", data)
    assert m, "sin MediaBox"
    w_pt, h_pt = float(m.group(1)), float(m.group(2))
    assert w_pt == pytest.approx(tl.W / 25.4 * 72, abs=0.5)
    assert h_pt == pytest.approx(tl.H / 25.4 * 72, abs=0.5)


@pytest.mark.parametrize("key", ["carta", "a4"])
def test_template_markers_detectable(key):
    tl = T.layout(key)
    pxmm = 6.0
    m = np.zeros((int(tl.H * pxmm), int(tl.W * pxmm)), np.uint8)
    tl.rasterize(m, pxmm)
    gray = 1.0 - m.astype(np.float32) / 255 * 0.9
    dets = markers.detect(gray)
    assert sorted(i for i, _ in dets) == sorted(tl.markers)


def test_markers_calibration_accuracy(photo_markers):
    from calco.calib.core import apply_h

    sc, img, info = photo_markers
    cal = markers.calibrate(img.gray)
    assert cal is not None and cal.level == "marcadores"
    assert cal.details["marcadores"] == len(T.layout("carta").markers)
    Hm, dist = info["H_mm_to_px"], info["dist"]
    g = np.stack(np.meshgrid(np.linspace(30, 185, 10), np.linspace(35, 220, 10)), -1).reshape(-1, 2)
    px = dist.distort(apply_h(Hm, g))
    err = np.linalg.norm(cal.px_to_mm(px) - g, axis=1)
    assert err.max() < 0.1
    assert cal.dist is not None and cal.dist.k1 == pytest.approx(-0.05, abs=0.01)


def test_photo_markers_end_to_end(photo_markers):
    sc, img, _ = photo_markers
    S = pipeline.Session(img)
    cal = S.auto_calibrate()
    assert cal.level == "marcadores"
    r = S.compute("full")
    # el cuadro dibujado, los marcadores, la regla y el texto nunca son piezas
    assert len(r.pieces) == len(sc.pieces)
    assert any(l.role == topology.ROLE_CALIB for l in r.topo.loops)
    polys = all_polys(r)
    for g in synth.gt_pieces_mm(sc):
        best, iou = match(polys, g)
        assert iou > 0.98
        dev = deviation(best, g)
        assert dev["max"] <= 0.3, f"desviación {dev['max']:.3f} mm"
        assert abs(np.sqrt(best.area / g.area) - 1) < 0.005
    # verificación cruzada con el cuadro de 20 mm
    assert cal.details["verificacion_cuadro_mm"] == pytest.approx(20.0, abs=0.1)


def test_dpi_is_proposed_and_pending(scan300):
    sc, img, _ = scan300
    S = pipeline.Session(img)
    cal = S.auto_calibrate()
    assert cal.level == "escaneo" and cal.pending
    cal2 = S.calib_dpi(300)
    assert not cal2.pending


def test_paper_level(photo_square_tilt):
    sc, img, _ = photo_square_tilt
    S = pipeline.Session(img)
    cal = S.calib_paper("carta")
    assert cal is not None and cal.level == "hoja"
    r = S.compute("full")
    polys = all_polys(r)
    for g in synth.gt_pieces_mm(sc):
        best, iou = match(polys, g)
        assert iou > 0.97
        assert abs(np.sqrt(best.area / g.area) - 1) < 0.01


def test_paper_detection_fails_on_full_frame_scan(scan300):
    _, img, _ = scan300
    assert paper.detect_quad(img.gray) is None


def test_piece_touching_marker_band_is_kept_and_warned():
    """Un trazo que se sale de la zona de trabajo hacia los marcadores se conserva y se avisa."""
    from shapely.geometry import box

    tl = T.layout("carta")
    x0, y0, x1, y1 = tl.work_zone
    sc = synth.Scene(paper_mm=(tl.W, tl.H), pieces=[box(x0 - 1.5, y0 + 40, x0 + 30, y0 + 70), box(x0 + 60, y0 + 40, x0 + 90, y0 + 70)],
                     square=None, text=[], template=tl, gaps_per_piece=0)
    rgb, _ = synth.scan(sc, dpi=150)
    from calco import imaging

    S = pipeline.Session(imaging.from_array(rgb))
    cal = S.auto_calibrate()
    assert cal.level == "marcadores"
    r = S.compute("full")
    assert len(r.pieces) == 2
    warned = [p for p in r.pieces if any(w.key == "piece.warn.outside_zone" for w in p.final.warnings)]
    assert len(warned) == 1
