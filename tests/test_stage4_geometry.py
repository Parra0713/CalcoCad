"""Stage 4: geometry modes, clearance convention, pencil bias, inserted holes and geometric
snap."""

import math

import numpy as np
import pytest
from helpers import all_polys, match
from shapely.geometry import Point, Polygon

from calco import export, imaging, pipeline, synth
from calco.calib.core import from_dpi


@pytest.fixture(scope="module")
def sess(scan300, tmp_path_factory, monkeypatch_module):
    monkeypatch_module.setenv("CALCO_CONFIG_DIR", str(tmp_path_factory.mktemp("cfg")))
    sc, img, info = scan300
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(300, img.gray.shape, confirmed=True))
    return sc, S, info


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def _bracket(S, sc):
    r = S.compute("full")
    g = synth.gt_pieces_mm(sc)[0]
    best, iou = match(all_polys(r), g)
    return r, best


def _reset(S):
    S.set_params(mode="replica", clearance_mm=0.0, wall_mm=2.0, snap_enabled=False, bias_enabled=False, join="mitre")
    S.inserted = []


def _hd(a, b):
    """Maximum symmetric distance between outlines (vectorised; hausdorff with densify is very slow)."""
    from helpers import deviation

    return deviation(a, b)["max"]


def test_replica_positive_clearance_shrinks_outer_and_grows_holes(sess):
    sc, S, _ = sess
    _reset(S)
    _, P0 = _bracket(S, sc)
    S.set_params(clearance_mm=0.2)
    _, P1 = _bracket(S, sc)
    # outer outline inwards, holes outwards, exactly 0.2 mm
    assert Polygon(P0.exterior).contains(Polygon(P1.exterior))
    for h0 in P0.interiors:
        h1 = max(P1.interiors, key=lambda h: Polygon(h).intersection(Polygon(h0)).area)
        assert Polygon(h1).area > Polygon(h0).area
        assert Polygon(h1).contains(Polygon(h0))
    assert _hd(P1, P0.buffer(-0.2, join_style="mitre")) < 0.06
    # negative clearance: press fit (the other way round)
    S.set_params(clearance_mm=-0.2)
    _, P2 = _bracket(S, sc)
    assert Polygon(P2.exterior).contains(Polygon(P0.exterior))
    _reset(S)


def test_wall_exterior_cavity_grows_with_clearance(sess):
    sc, S, _ = sess
    _reset(S)
    _, P0 = _bracket(S, sc)
    S.set_params(mode="outer_wall", wall_mm=2.0, clearance_mm=0.15)
    r = S.compute("full")
    wall = max(all_polys(r), key=lambda p: p.intersection(P0.buffer(3)).area)
    cavity = Polygon(wall.interiors[0])
    # the cavity is the part's outline enlarged by 0.15 mm (the real part goes in with play)
    assert cavity.contains(Polygon(P0.exterior))
    assert _hd(cavity, Polygon(P0.exterior).buffer(0.15, join_style="mitre")) < 0.06
    # the wall keeps its thickness
    outer = Polygon(wall.exterior)
    assert _hd(outer, cavity.buffer(2.0, join_style="mitre")) < 0.06
    _reset(S)


def test_wall_interior_keeps_outer_dims(sess):
    sc, S, _ = sess
    _reset(S)
    _, P0 = _bracket(S, sc)
    S.set_params(mode="inner_wall", wall_mm=1.5, clearance_mm=0.0)
    r = S.compute("full")
    shell = max(all_polys(r), key=lambda p: p.area)
    assert _hd(Polygon(shell.exterior), Polygon(P0.exterior)) < 0.06
    assert shell.area < P0.area * 0.8
    S.set_params(clearance_mm=0.2)
    r = S.compute("full")
    shell2 = max(all_polys(r), key=lambda p: p.area)
    assert Polygon(shell.exterior).contains(Polygon(shell2.exterior))
    _reset(S)


def test_literal_mode_ignores_clearance(sess):
    sc, S, _ = sess
    _reset(S)
    S.set_params(mode="literal", literal_edge="centerline", clearance_mm=0.5)
    r = S.compute("full")
    assert r.pieces and all(not p.final.fill for p in r.pieces)
    svg = export.to_svg([p.final for p in r.pieces])
    assert 'fill="none"' in svg
    _reset(S)


def test_inserted_circle_and_slot(sess):
    sc, S, info = sess
    _reset(S)
    Hm = info["H_mm_to_px"]
    to_px = lambda x, y: (Hm @ np.array([x, y, 1.0]))[:2]  # noqa: E731
    c = to_px(40.0, 26.0)  # material of the bracket's top arm
    S.add_hole("circle", c, 4.0)
    a, b = to_px(33.5, 47.0), to_px(33.5, 57.0)  # vertical arm (away from the square hole)
    S.add_hole("slot", a, 3.0, b)
    r, P = _bracket(S, sc)
    holes = [Polygon(h) for h in P.interiors]
    circ = [h for h in holes if h.contains(Point(40.0, 26.0))]
    assert circ and circ[0].area == pytest.approx(math.pi * 4.0, rel=0.01)
    slot = [h for h in holes if h.contains(Point(33.5, 52.0))]
    assert slot and slot[0].area == pytest.approx(10 * 3 + math.pi * 1.5 ** 2, rel=0.02)
    # the inserted hole is exported as exact arcs
    fp = [p.final for p in r.pieces if p.final.polygons and p.final.polygons[0].equals_exact(P, 1e-9)][0]
    arcs = [s for rings in fp.paths for ring in rings for s in ring if s[0] == "A"]
    assert any(abs(s[4] - 2.0) < 0.01 for s in arcs)
    # positive clearance also enlarges the inserted holes
    S.set_params(clearance_mm=0.1)
    _, P2 = _bracket(S, sc)
    circ2 = [Polygon(h) for h in P2.interiors if Polygon(h).contains(Point(40.0, 26.0))][0]
    assert circ2.area == pytest.approx(math.pi * 2.1 ** 2, rel=0.01)
    _reset(S)


def test_geometric_snap(sess):
    sc, S, _ = sess
    _reset(S)
    r = S.compute("full")
    rep = [e for p in r.pieces for e in p.final.snap_report]
    assert any(e["type"] == "line" and e["candidate"] for e in rep)
    assert not any(e["applied"] for e in rep), "off by default"
    S.set_params(snap_enabled=True, snap_tol_mm=0.05)
    r = S.compute("full")
    kinds = {s[0] for p in r.pieces for rings in p.final.paths for ring in rings for s in ring}
    assert "L" in kinds and "A" in kinds
    # the triangle ends up as 4 exact lines
    tri = [p.final for p in r.pieces if abs(p.final.polygons[0].area - synth.gt_pieces_mm(sc)[2].area) < 5][0]
    assert all(s[0] == "L" for s in tri.paths[0][0])
    _reset(S)


def test_pencil_bias_profile(tmp_path, monkeypatch):
    """Tracing a 20 mm disc with a pencil that leaves the stroke 0.15 mm outside → measured bias 0.15 mm,
    and once it is on the copy comes out at 20 mm."""
    monkeypatch.setenv("CALCO_CONFIG_DIR", str(tmp_path))
    disc_traced = Point(60, 60).buffer(10.15, quad_segs=128)  # the pencil ran 0.15 mm outside
    sc = synth.Scene(paper_mm=(120, 120), pieces=[disc_traced], square=None, text=[], gaps_per_piece=0)
    rgb, info = synth.scan(sc, dpi=300)
    img = imaging.from_array(rgb, dpi=300)
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(300, img.gray.shape, confirmed=True))
    c = (info["H_mm_to_px"] @ np.array([60.0, 60.0, 1.0]))[:2]
    res = S.measure_pencil_bias(c[0], c[1], "circle", [20.0])
    assert res["measurement"]["bias_mm"] == pytest.approx(0.15, abs=0.03)
    r = S.compute("full")
    poly = all_polys(r)[0]
    d = 2 * math.sqrt(poly.area / math.pi)
    assert d == pytest.approx(20.0, abs=0.06)
    S.reset_pencil_bias()
    r = S.compute("full")
    d0 = 2 * math.sqrt(all_polys(r)[0].area / math.pi)
    assert d0 == pytest.approx(20.3, abs=0.06)


def test_legacy_pencil_profile_is_read(tmp_path, monkeypatch):
    """A profile saved by 1.3 or earlier (perfil_lapiz.json, Spanish keys) still loads."""
    import json

    from calco import profile

    monkeypatch.setenv("CALCO_CONFIG_DIR", str(tmp_path))
    old = {"sesgo_mm": 0.12, "activo": True, "mediciones": [
        {"tipo": "circulo", "medido_mm": [20.24], "real_mm": [20.0], "sesgo_mm": 0.12, "desviacion_forma_mm": 0.01,
         "fecha": "2025-01-01 10:00"}]}
    (tmp_path / "perfil_lapiz.json").write_text(json.dumps(old), encoding="utf-8")
    d = profile.load()
    assert d["bias_mm"] == 0.12 and d["enabled"] is True
    m = d["measurements"][0]
    assert m["type"] == "circle" and m["measured_mm"] == [20.24] and m["date"] == "2025-01-01 10:00"
    # new measurements go to the new file; the old one is left untouched
    profile.add_measurement({"type": "circle", "measured_mm": [20.1], "real_mm": [20.0], "bias_mm": 0.05})
    assert (tmp_path / "pencil_profile.json").exists()
    assert len(profile.load()["measurements"]) == 2
    assert json.loads((tmp_path / "perfil_lapiz.json").read_text(encoding="utf-8")) == old
