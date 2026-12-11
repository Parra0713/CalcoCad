"""Stage 3: Levels 1 to 3 (automatic square, click with zoom, 4 corners), snap and magnifier."""

import numpy as np
import pytest
from helpers import all_polys, deviation, match, rigid_register

from calco import pipeline, synth, topology
from calco.calib import square


def _scale_err(r, sc):
    """Scale error per part (square calibration uses its own origin: the area is compared)."""
    polys = all_polys(r)
    errs = []
    for g in synth.gt_pieces_mm(sc):
        best = min(polys, key=lambda p: abs(p.area - g.area))
        errs.append(abs(np.sqrt(best.area / g.area) - 1))
    return max(errs)


def test_level1_auto_square_scan(scan_square):
    sc, img, _ = scan_square
    S = pipeline.Session(img)
    cal = S.auto_calibrate()
    assert cal.level == "auto" and cal.confidence >= 0.5
    r = S.compute("full")
    assert len(r.pieces) == len(sc.pieces), "the square must not show up as a part"
    assert any(l.role == topology.ROLE_CALIB for l in r.topo.loops)
    assert _scale_err(r, sc) < 0.005
    reg, _ = rigid_register(all_polys(r), synth.gt_pieces_mm(sc))
    for g in synth.gt_pieces_mm(sc):
        best, _ = match(reg, g)
        assert deviation(best, g)["max"] < 0.2


def test_level1_tilted_photo_uses_perspective_and_warns(photo_square_tilt):
    sc, img, _ = photo_square_tilt
    S = pipeline.Session(img)
    cal = S.auto_calibrate()
    assert cal.level == "auto"
    assert cal.details["model"] == "projective"
    assert any(w.key == "calib.warn.tilted" for w in cal.warnings)
    r = S.compute("full")
    assert _scale_err(r, sc) < 0.01


@pytest.mark.parametrize("conv,expected", [("centerline", 20.0), ("interior", 19.5), ("exterior", 20.5)])
def test_square_convention(scan_square, conv, expected):
    """With a 0.5 mm stroke, measuring on the inner/outer edge changes the side by ±0.5 mm."""
    sc, img, _ = scan_square
    S = pipeline.Session(img)
    S.set_params(square_convention=conv, ref_size_mm=20.0)
    cal = S.auto_calibrate()
    q = np.array(cal.details["squares"]["centerline"])
    mm = cal.px_to_mm(q)
    side = np.mean([np.linalg.norm(mm[(i + 1) % 4] - mm[i]) for i in range(4)])
    # the stroke centre line really measures 20 mm: with another convention the scale shifts
    assert side == pytest.approx(20.0 * 20.0 / expected, rel=0.004)


def test_level2_click_on_square_stroke(scan_square):
    sc, img, info = scan_square
    S = pipeline.Session(img)
    Hm = info["H_mm_to_px"]
    (cx, cy), side, w = sc.square
    # click on the stroke of the square's top side
    p = Hm @ np.array([cx + 3.0, cy - side / 2, 1.0])
    cand = S.calib_click(p[0], p[1])
    assert cand is not None
    cal = S.calib_confirm_click()
    assert cal.level == "click"
    r = S.compute("full")
    assert len(r.pieces) == len(sc.pieces)
    assert _scale_err(r, sc) < 0.005


def test_level3_four_corners_with_snap(scan_square):
    sc, img, info = scan_square
    S = pipeline.Session(img)
    Hm = info["H_mm_to_px"]
    (cx, cy), side, w = sc.square
    h = side / 2
    rng = np.random.default_rng(1)
    pts = []
    for dx, dy in ((-h, -h), (h, -h), (h, h), (-h, h)):
        true = (Hm @ np.array([cx + dx, cy + dy, 1.0]))[:2]
        click = true + rng.uniform(-4, 4, 2)
        sn = square.snap_corner(img.gray, click[0], click[1], S.width().median_px)
        assert sn["snap"]
        assert np.hypot(sn["x"] - true[0], sn["y"] - true[1]) < 0.6
        pts.append((sn["x"], sn["y"]))
    cal = S.calib_corners(pts)
    assert cal.level == "corners"
    assert cal.details["orthogonality_max_dev_deg"] < 0.5
    r = S.compute("full")
    assert len(r.pieces) == len(sc.pieces)
    assert _scale_err(r, sc) < 0.005


def test_snap_stroke_centers(scan_square):
    sc, img, info = scan_square
    S = pipeline.Session(img)
    Hm = info["H_mm_to_px"]
    (cx, cy), side, w = sc.square
    true = (Hm @ np.array([cx - side / 2, cy + 2.0, 1.0]))[:2]  # on the centre line of the left side
    sn = square.snap_stroke(img.gray, true[0] + 5, true[1], S.width().median_px)
    assert sn["snap"] and abs(sn["x"] - true[0]) < 0.7


def test_two_point_measure_tool(scan_square):
    sc, img, info = scan_square
    S = pipeline.Session(img)
    S.calib_dpi(300)
    Hm = info["H_mm_to_px"]
    a = (Hm @ np.array([10.0, 10.0, 1.0]))[:2]
    b = (Hm @ np.array([110.0, 10.0, 1.0]))[:2]
    m = S.measure(a, b)
    assert m["mm"] == pytest.approx(100.0, abs=0.05)
    assert m["uncertainty_mm"] > 0
