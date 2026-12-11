"""Several objects on the same sheet with strokes of different strength (version 1.3).

Reported failure: with several objects, if one had stronger strokes than the others, the final
result kept only the strongest one. While "computing" (the preview) they all showed, and
marking the part by hand did not help either. Causes:

1. At full resolution (scans at 600+ dpi) graphite looks porous: a pore running through the stroke
   connects the inside of the part with the paper and the loop disappears. Soft strokes have more pores.
2. The stroke width was measured on the porous stroke (it came out at half or less).
3. The normals "towards the stroke" could come out reversed, and the lifted-pencil detection compared
   against the global width (dominated by the strongest stroke): the soft objects were re-interpolated.
4. An outline broken into several fragments was not marked as open, and "Part" in the menu did
   nothing on an open outline.
"""

from pathlib import Path

import numpy as np
import pytest
from helpers import all_polys, deviation, match

from calco import curves, imaging, pipeline, synth, topology
from calco.calib.core import apply_h, from_dpi, from_two_points

REALES = Path(__file__).resolve().parent.parent / "examples" / "reales"


@pytest.fixture(scope="module")
def porous_600():
    """600 dpi scan with porous graphite; two parts traced with a much softer hand."""
    sc = synth.Scene(square=None, text=[], faint_pieces=(1, 3), porosity=0.55, gaps_per_piece=0, seed=11,
                     graphite_tone=(0.2, 0.35))
    rgb, info = synth.scan(sc, dpi=600, seed=12)
    return sc, imaging.from_array(rgb, dpi=600), info


def test_porous_highres_scan_keeps_every_piece(porous_600):
    sc, img, info = porous_600
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(600, img.gray.shape, confirmed=True))
    gts = synth.gt_pieces_mm(sc)
    prev = S.compute("preview")
    full = S.compute("full")
    assert len(prev.pieces) == len(gts)
    assert len(full.pieces) == len(prev.pieces), "what the preview shows must be in the final result"
    polys = all_polys(full)
    for g in gts:
        best, iou = match(polys, g)
        assert iou > 0.98
        assert deviation(best, g)["max"] < 0.3
    # no "rebuilt" sections invented by the pores
    assert sum(len(p.rebuilt_px) for p in full.pieces) <= 2


def test_stroke_width_is_measured_through_graphite_pores(porous_600):
    sc, img, info = porous_600
    S = pipeline.Session(img)
    sw = S.width().median_px
    # the generator's real widths are between 0.45 and 0.65 mm → 10.6 to 15.4 px at 600 dpi
    assert 7.0 <= sw <= 16.0, f"grosor medido {sw:.1f} px"


@pytest.fixture(scope="module")
def long_gaps():
    sc = synth.Scene(square=None, text=[], pieces=[synth.shape_bracket(), synth.shape_blob()], gaps_per_piece=2,
                     gap_len_mm=(6.0, 8.0), seed=21)
    rgb, info = synth.scan(sc, dpi=300, seed=3)
    return sc, imaging.from_array(rgb, dpi=300), info


def test_open_contours_are_reported_and_closed_with_a_click(long_gaps):
    sc, img, info = long_gaps
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(300, img.gray.shape, confirmed=True))
    r = S.compute("preview")
    assert len(r.open_groups) >= 2, "every outline with long gaps must be marked in red"
    gts = synth.gt_pieces_mm(sc)
    for g in gts:
        p = g.representative_point()
        c = apply_h(info["H_mm_to_px"], np.array([[p.x, p.y]]))[0]
        res = S.close_around(*c)
        assert res["ok"], res
    for res_name in ("preview", "full"):
        r = S.compute(res_name)
        assert r.open_groups == []
        assert len(r.pieces) == len(gts)
    polys = all_polys(r)
    for g in gts:
        best, iou = match(polys, g)
        assert iou > 0.99
        assert deviation(best, g)["max"] < 1.0  # 6-8 mm gaps rebuilt


def test_close_around_inside_a_closed_piece_changes_nothing(scan300):
    sc, img, info = scan300
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(300, img.gray.shape, confirmed=True))
    n = len(S.compute("preview").pieces)
    lp = next(l for l in S.topo("preview").loops if l.role == topology.ROLE_PIECE)
    ref = pipeline.to_full([lp.ref], S.f)[0]
    res = S.close_around(*ref)
    assert res["ok"] and res["joins"] == 0
    assert S.manual_bridges == []
    assert len(S.compute("preview").pieces) == n


def test_normals_point_into_the_stroke_even_if_edge_sits_inside_it():
    """The refined edge can sit 1-2 px inside the stroke: the normals must still point at the ink."""
    import cv2

    ink = np.zeros((200, 200), np.uint8)
    cv2.circle(ink, (100, 100), 70, 1, thickness=12)
    labels = np.zeros((200, 200), np.int32)
    inside = np.zeros_like(ink)
    cv2.circle(inside, (100, 100), 63, 1, thickness=-1)
    labels[inside.astype(bool) & ~ink.astype(bool)] = 7
    ang = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    P = np.stack([100 + 66.0 * np.cos(ang), 100 + 66.0 * np.sin(ang)], 1)  # ~2 px inside the stroke
    n = curves._outward_normals(P, labels, 7)
    radial = (P - 100.0) / np.linalg.norm(P - 100.0, axis=1, keepdims=True)
    assert np.mean(np.sum(n * radial, axis=1) > 0.9) > 0.99


# ------------------------------------------------------------------ real photos (examples/reales)
def _real(name):
    p = REALES / name
    if not p.exists():
        pytest.skip(f"falta {p}")
    img = imaging.load_image(str(p))
    S = pipeline.Session(img)
    S.set_calibration(from_two_points((0, 0), (100, 0), 10.0, img.gray.shape))
    return S


def test_real_scan_with_faint_and_strong_strokes_keeps_all_four_objects():
    """Scan at ≈730 dpi: a square with a strong stroke, an adjustable wrench and a small hex key with a soft stroke."""
    S = _real("escaneo_varios_objetos.jpg")
    prev = S.compute("preview")
    full = S.compute("full")
    assert len(prev.pieces) == 4
    assert len(full.pieces) == 4, "before 1.3 only the square was left (the strongest stroke)"
    total = sum(sum(len(c) for c in p.contact_px) for p in full.pieces)
    rebuilt = sum(sum(len(z) for z in p.rebuilt_px) for p in full.pieces)
    assert rebuilt < 0.03 * total


def test_real_contrast_filtered_scan_pieces_closed_by_click():
    """Same scan through a high-contrast filter: the soft strokes end up dotted or erased.
    The adjustable wrench and the small hex key do not close by themselves, but are marked with a click."""
    S = _real("escaneo_varios_objetos_contraste.jpg")
    assert len(S.compute("preview").pieces) == 2
    for p in ((545, 950), (770, 725)):  # inside the handle of the adjustable wrench / the arm of the hex key
        res = S.close_around(*pipeline.to_full([p], S.f)[0])
        assert res["ok"], res
    assert len(S.compute("preview").pieces) == 4
    assert len(S.compute("full").pieces) == 4


def test_real_phone_photo_four_objects_and_no_false_open_contours():
    S = _real("foto_varios_objetos_hoja.jpeg")
    r = S.compute("full")
    assert len(r.pieces) == 4
    assert r.open_groups == [], "the edge of the sheet against the table is not an open outline"
