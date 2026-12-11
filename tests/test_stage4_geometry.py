"""Etapa 4: modos de geometría, convención de holgura, sesgo del lápiz, agujeros insertados y snap
geométrico."""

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
    S.set_params(mode="replica", holgura_mm=0.0, wall_mm=2.0, snap_enabled=False, bias_enabled=False, join="mitre")
    S.inserted = []


def _hd(a, b):
    """Distancia simétrica máxima entre contornos (vectorizada; hausdorff con densify es lentísimo)."""
    from helpers import deviation

    return deviation(a, b)["max"]


def test_replica_positive_clearance_shrinks_outer_and_grows_holes(sess):
    sc, S, _ = sess
    _reset(S)
    _, P0 = _bracket(S, sc)
    S.set_params(holgura_mm=0.2)
    _, P1 = _bracket(S, sc)
    # contorno exterior hacia adentro, agujeros hacia afuera, exactamente 0.2 mm
    assert Polygon(P0.exterior).contains(Polygon(P1.exterior))
    for h0 in P0.interiors:
        h1 = max(P1.interiors, key=lambda h: Polygon(h).intersection(Polygon(h0)).area)
        assert Polygon(h1).area > Polygon(h0).area
        assert Polygon(h1).contains(Polygon(h0))
    assert _hd(P1, P0.buffer(-0.2, join_style="mitre")) < 0.06
    # holgura negativa: ajuste a presión (al revés)
    S.set_params(holgura_mm=-0.2)
    _, P2 = _bracket(S, sc)
    assert Polygon(P2.exterior).contains(Polygon(P0.exterior))
    _reset(S)


def test_wall_exterior_cavity_grows_with_clearance(sess):
    sc, S, _ = sess
    _reset(S)
    _, P0 = _bracket(S, sc)
    S.set_params(mode="pared_exterior", wall_mm=2.0, holgura_mm=0.15)
    r = S.compute("full")
    wall = max(all_polys(r), key=lambda p: p.intersection(P0.buffer(3)).area)
    cavity = Polygon(wall.interiors[0])
    # la cavidad es la silueta de la pieza agrandada 0.15 mm (la pieza real entra con juego)
    assert cavity.contains(Polygon(P0.exterior))
    assert _hd(cavity, Polygon(P0.exterior).buffer(0.15, join_style="mitre")) < 0.06
    # la pared mantiene su espesor
    outer = Polygon(wall.exterior)
    assert _hd(outer, cavity.buffer(2.0, join_style="mitre")) < 0.06
    _reset(S)


def test_wall_interior_keeps_outer_dims(sess):
    sc, S, _ = sess
    _reset(S)
    _, P0 = _bracket(S, sc)
    S.set_params(mode="pared_interior", wall_mm=1.5, holgura_mm=0.0)
    r = S.compute("full")
    shell = max(all_polys(r), key=lambda p: p.area)
    assert _hd(Polygon(shell.exterior), Polygon(P0.exterior)) < 0.06
    assert shell.area < P0.area * 0.8
    S.set_params(holgura_mm=0.2)
    r = S.compute("full")
    shell2 = max(all_polys(r), key=lambda p: p.area)
    assert Polygon(shell.exterior).contains(Polygon(shell2.exterior))
    _reset(S)


def test_literal_mode_ignores_clearance(sess):
    sc, S, _ = sess
    _reset(S)
    S.set_params(mode="literal", literal_edge="eje", holgura_mm=0.5)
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
    c = to_px(40.0, 26.0)  # material del brazo superior de la escuadra
    S.add_hole("circulo", c, 4.0)
    a, b = to_px(33.5, 47.0), to_px(33.5, 57.0)  # brazo vertical (lejos del agujero cuadrado)
    S.add_hole("ranura", a, 3.0, b)
    r, P = _bracket(S, sc)
    holes = [Polygon(h) for h in P.interiors]
    circ = [h for h in holes if h.contains(Point(40.0, 26.0))]
    assert circ and circ[0].area == pytest.approx(math.pi * 4.0, rel=0.01)
    slot = [h for h in holes if h.contains(Point(33.5, 52.0))]
    assert slot and slot[0].area == pytest.approx(10 * 3 + math.pi * 1.5 ** 2, rel=0.02)
    # el agujero insertado se exporta como arcos exactos
    fp = [p.final for p in r.pieces if p.final.polygons and p.final.polygons[0].equals_exact(P, 1e-9)][0]
    arcs = [s for rings in fp.paths for ring in rings for s in ring if s[0] == "A"]
    assert any(abs(s[4] - 2.0) < 0.01 for s in arcs)
    # holgura positiva agranda también los agujeros insertados
    S.set_params(holgura_mm=0.1)
    _, P2 = _bracket(S, sc)
    circ2 = [Polygon(h) for h in P2.interiors if Polygon(h).contains(Point(40.0, 26.0))][0]
    assert circ2.area == pytest.approx(math.pi * 2.1 ** 2, rel=0.01)
    _reset(S)


def test_geometric_snap(sess):
    sc, S, _ = sess
    _reset(S)
    r = S.compute("full")
    rep = [e for p in r.pieces for e in p.final.snap_report]
    assert any(e["tipo"] == "recta" and e["candidato"] for e in rep)
    assert not any(e["aplicado"] for e in rep), "apagado por defecto"
    S.set_params(snap_enabled=True, snap_tol_mm=0.05)
    r = S.compute("full")
    kinds = {s[0] for p in r.pieces for rings in p.final.paths for ring in rings for s in ring}
    assert "L" in kinds and "A" in kinds
    # el triángulo queda como 4 rectas exactas
    tri = [p.final for p in r.pieces if abs(p.final.polygons[0].area - synth.gt_pieces_mm(sc)[2].area) < 5][0]
    assert all(s[0] == "L" for s in tri.paths[0][0])
    _reset(S)


def test_pencil_bias_profile(tmp_path, monkeypatch):
    """Calcar un disco de 20 mm con un lápiz que deja el trazo 0.15 mm afuera → sesgo medido 0.15 mm,
    y al activarlo la réplica sale de 20 mm."""
    monkeypatch.setenv("CALCO_CONFIG_DIR", str(tmp_path))
    disc_traced = Point(60, 60).buffer(10.15, quad_segs=128)  # el lápiz pasó 0.15 mm afuera
    sc = synth.Scene(paper_mm=(120, 120), pieces=[disc_traced], square=None, text=[], gaps_per_piece=0)
    rgb, info = synth.scan(sc, dpi=300)
    img = imaging.from_array(rgb, dpi=300)
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(300, img.gray.shape, confirmed=True))
    c = (info["H_mm_to_px"] @ np.array([60.0, 60.0, 1.0]))[:2]
    res = S.measure_pencil_bias(c[0], c[1], "circulo", [20.0])
    assert res["medicion"]["sesgo_mm"] == pytest.approx(0.15, abs=0.03)
    r = S.compute("full")
    poly = all_polys(r)[0]
    d = 2 * math.sqrt(poly.area / math.pi)
    assert d == pytest.approx(20.0, abs=0.06)
    S.reset_pencil_bias()
    r = S.compute("full")
    d0 = 2 * math.sqrt(all_polys(r)[0].area / math.pi)
    assert d0 == pytest.approx(20.3, abs=0.06)
