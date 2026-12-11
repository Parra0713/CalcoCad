"""Cases taken from real photos that failed (version 1.0):

1. Strongly textured paper and flat areas (scribbles): the noise was estimated on the flat areas,
   the threshold ended up very low and the whole texture turned into "stroke".
2. Sharp edges of shadows and scribbles: the smoothed background left a halo that looked like a stroke.
3. Two overlapping reference squares: no loop was a square and the calibration did not see them.
4. An internal error (a ring with fewer than 4 points) when moving a control brought down the whole request.
"""

import numpy as np
import pytest
from helpers import all_polys, deviation, match, rigid_register

from calco import geometry, pipeline, synth, topology
from calco.calib.core import apply_h, from_two_points


def _scale_err(polys, gt):
    C = [np.array(min(polys, key=lambda q: abs(q.area - g.area)).centroid.coords[0]) for g in gt]
    G = [np.array(g.centroid.coords[0]) for g in gt]
    return max(abs(np.linalg.norm(C[i] - C[j]) / np.linalg.norm(G[i] - G[j]) - 1)
               for i in range(len(G)) for j in range(i + 1, len(G)))


def test_textured_paper_masks_and_shadow_edges_are_not_ink(hard_photo):
    sc, img, _ = hard_photo
    S = pipeline.Session(img)
    S.set_calibration(from_two_points((0, 0), (1000, 0), 100.0, img.gray.shape))
    r = S.compute("preview")
    # no false "strokes": no loose end to join and the ink is a small fraction of the image
    assert r.open_groups == []
    assert r.topo.ink.mean() < 0.03
    pieces_and_squares = [l for l in r.topo.loops if l.role == topology.ROLE_PIECE and l.listed]
    assert len(pieces_and_squares) >= len(sc.pieces)


def test_overlapping_squares_are_found_and_user_picks_one(hard_photo):
    sc, img, info = hard_photo
    S = pipeline.Session(img)
    cal = S.auto_calibrate()
    assert cal is None, "dos cuadros plausibles: no debe elegir solo"
    assert len(S.square_candidates) == 2
    assert S.calib_log[-1]["reason"].key == "calib.log.many_squares"
    # click on the stroke of the 20 mm square (top side)
    (cx, cy), side, _ = sc.square
    p = apply_h(info["H_mm_to_px"], np.array([[cx - 6.0, cy - side / 2]]))[0]
    res = S.calib_click(*p)
    assert res is not None
    cal = S.calib_confirm_click()
    assert cal.level == "click"
    r = S.compute("full")
    # the loops of the two crossed squares are not parts
    assert len(r.pieces) == len(sc.pieces)
    polys = all_polys(r)
    err = _scale_err(polys, synth.gt_pieces_mm(sc))
    assert err < 0.01
    assert 100 * err <= cal.uncertainty_mm(100.0), "the reported uncertainty must cover the error"
    reg, _ = rigid_register(polys, synth.gt_pieces_mm(sc))
    for g in synth.gt_pieces_mm(sc):
        best, iou = match(reg, g)
        assert iou > 0.97
        assert deviation(best, g)["max"] < 0.3


def test_click_on_the_other_square_picks_that_one(hard_photo):
    sc, img, info = hard_photo
    S = pipeline.Session(img)
    S.auto_calibrate()
    (cx, cy), side, _ = sc.extra_squares[0]
    p = apply_h(info["H_mm_to_px"], np.array([[cx + side / 2, cy + 4.0]]))[0]
    res = S.calib_click(*p)
    sides = sorted(c["side_px"] for c in S.square_candidates)
    assert res is not None and res["side_px"] == pytest.approx(sides[0], rel=0.01)


def test_degenerate_contour_does_not_crash():
    p = geometry.GeomParams()
    to_mm = lambda q: np.asarray(q, float)  # noqa: E731
    for ring in (np.array([[1.0, 1.0]]), np.array([[1.0, 1.0], [1.0, 1.0], [1.0, 1.0]]),
                 np.array([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [3.0, 0.0]])):
        fp = geometry.build_piece(1, 1, ring, [], p, [], to_mm)
        assert fp.polygons == [] and fp.warnings


def test_override_on_tiny_loop_is_ignored():
    ink = np.zeros((60, 60), bool)
    ink[10:50, 10:50] = True
    ink[12:48, 12:48] = False  # ring
    ink[29:32, 29] = True
    ink[29:32, 31] = True
    ink[29, 29:32] = True
    ink[31, 29:32] = True  # small ring with a 1 px gap in the middle
    t = topology.build(ink, 2.0)
    tiny = [l for l in t.loops if l.area_px < 5]
    assert tiny, "the test case must have a tiny loop"
    topology.apply_overrides(t, [(30.0, 30.0, topology.ROLE_PIECE)])
    assert all(l.role != topology.ROLE_PIECE for l in tiny)


def test_session_survives_role_override_then_sensitivity_change(scan300):
    from calco.calib.core import from_dpi

    sc, img, _ = scan300
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(300, img.gray.shape, confirmed=True))
    # mark any paper point as a part and then move the sensitivity a lot
    S.set_role(900.0, 700.0, topology.ROLE_PIECE)
    for sens in (0.1, 0.5, 0.95):
        S.set_params(sensitivity=sens)
        S.compute("preview")
        S.compute("full")
