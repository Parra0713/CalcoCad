"""Automatic straightening on export: direction from the shape, rigid rotation (measurements do not
change) and an end-to-end result from a scan with parts drawn rotated."""

import io
import math
import re
import zipfile
import json

import numpy as np
import pytest
from shapely import affinity
from shapely.geometry import Point, Polygon, box

from calco import curves, export, geometry, imaging, pipeline, straighten, synth
from calco.calib.core import from_dpi

RNG = np.random.default_rng(0)


def _noisy(g, s=0.02):
    """Resampled outline with noise (as it comes out of the already smoothed tracing, or worse)."""
    R = curves.resample(np.asarray(g.exterior.coords)[:-1], 0.1)
    holes = [curves.resample(np.asarray(h.coords)[:-1], 0.1) for h in g.interiors]
    return Polygon(R + RNG.normal(0, s, R.shape), [h + RNG.normal(0, s, h.shape) for h in holes])


def _box_after(g, o):
    b = affinity.rotate(g, o.angle_deg, origin=o.center).bounds
    return b[2] - b[0], b[3] - b[1]


@pytest.mark.parametrize("name, g, method, size", [
    ("rectangle 7°", affinity.rotate(box(0, 0, 60, 30), 7), "straight_edges", (60, 30)),
    ("rectangle 38°", affinity.rotate(box(0, 0, 60, 30), 38), "straight_edges", (60, 30)),
    ("rounded square −12°", affinity.rotate(box(0, 0, 40, 40).buffer(-5).buffer(5), -12), "straight_edges", (40, 40)),
    ("L-shaped part −20°", affinity.rotate(Polygon([(0, 0), (50, 0), (50, 10), (10, 10), (10, 40), (0, 40)]), -20), "straight_edges", (50, 40)),
    ("triangle 10°", affinity.rotate(Polygon([(0, 0), (50, 0), (20, 30)]), 10), "straight_edges", (50, 30)),
    ("disc with a slot 15°", affinity.rotate(Point(0, 0).buffer(25, quad_segs=128).difference(box(-8, -2, 8, 2)), 15), "straight_edges", (50, 50)),
    ("D shape 30°", affinity.rotate(Point(0, 0).buffer(20, quad_segs=128).intersection(box(-30, -30, 30, 14)), 30), "straight_edges", (40, 34)),
    ("ellipse 25°", affinity.rotate(affinity.scale(Point(0, 0).buffer(10, quad_segs=128), 3, 1), 25), "principal_axis", (60, 20)),
])
def test_orientation_by_shape(name, g, method, size):
    o = straighten.analyze([_noisy(g)], "auto")
    assert o.method == method, name
    w, h = _box_after(g, o)
    assert w == pytest.approx(size[0], abs=0.1) and h == pytest.approx(size[1], abs=0.1), (name, o.angle_deg)
    assert abs(o.angle_deg) <= 45.0 + 1e-9  # smallest rotation


def test_circle_is_not_rotated():
    o = straighten.analyze([_noisy(Point(3, 4).buffer(20, quad_segs=128))], "auto")
    assert o.method == "circle" and o.angle_deg == 0.0


def test_horizontal_mode_puts_long_side_horizontal():
    g = affinity.rotate(box(0, 0, 20, 70), 6)  # tall and slightly rotated
    o = straighten.analyze([_noisy(g)], "horizontal")
    w, h = _box_after(g, o)
    assert w == pytest.approx(70, abs=0.1) and h == pytest.approx(20, abs=0.1)
    o2 = straighten.analyze([_noisy(g)], "auto")
    w2, h2 = _box_after(g, o2)
    assert h2 == pytest.approx(70, abs=0.1)  # smallest rotation: still standing
    assert straighten.analyze([g], "no").angle_deg == 0.0


def _piece(poly, output="bezier"):
    p = geometry.GeomParams(output=output, smoothing_mm=0.1)
    R = np.asarray(poly.exterior.coords)[:-1]
    holes = [np.asarray(h.coords)[:-1] for h in poly.interiors]
    return geometry.build_piece(1, 1, R, holes, p, [], lambda q: q)


@pytest.mark.parametrize("output", ["bezier", "polyline"])
def test_rotation_is_rigid_on_exported_paths(output):
    # rounded rectangle with a circular hole, rotated 11°
    base = box(10, 10, 70, 40).buffer(-4).buffer(4).difference(Point(25, 25).buffer(5, quad_segs=96))
    fp = _piece(affinity.rotate(base, 11, origin=(40, 25)), output)
    [out], [o], _ = straighten.straighten([fp], "auto")
    assert o.angle_deg == pytest.approx(-11.0, abs=0.05)
    # paths (lines, arcs and Bézier curves) and polygons rotate together
    for rings_a, rings_b, poly in zip(fp.paths, out.paths, out.polygons):
        for sa, sb in zip(rings_a, rings_b):
            Fa = curves.flatten_path(sa, 0.01)
            Fb = curves.flatten_path(sb, 0.01)
            assert curves.ring_length(Fa) == pytest.approx(curves.ring_length(Fb), rel=1e-3)
            assert abs(curves.signed_area(Fa)) == pytest.approx(abs(curves.signed_area(Fb)), rel=1e-4)
        F = curves.flatten_path(rings_b[0], 0.01)
        assert Polygon(F).symmetric_difference(Polygon(poly.exterior)).area < 0.02 * 60
    w, h = export.frame_for([out]).width - 4, export.frame_for([out]).height - 4
    assert w == pytest.approx(60, abs=0.1) and h == pytest.approx(30, abs=0.1)
    # the circular hole is still a 10 mm circle
    hole = max(out.polygons[0].interiors, key=lambda r: Polygon(r).area)
    assert 2 * math.sqrt(Polygon(hole).area / math.pi) == pytest.approx(10.0, abs=0.05)


def test_overlapping_pieces_are_relaid():
    a = _piece(affinity.rotate(box(0, 0, 60, 10), 40, origin=(30, 5)))
    b = _piece(box(50, 2, 56, 8))  # fits next to the tilted bar, but not next to the straight bar
    outs, _, relaid = straighten.straighten([a, b], "auto")
    assert relaid
    ga, gb = Polygon(outs[0].polygons[0]), Polygon(outs[1].polygons[0])
    assert ga.distance(gb) >= 4.9


# ------------------------------------------------------------------------------- end to end
@pytest.fixture(scope="module")
def tilted(tmp_path_factory):
    import os
    os.environ.setdefault("CALCO_CONFIG_DIR", str(tmp_path_factory.mktemp("cfg")))
    plate = affinity.rotate(box(20, 20, 80, 50).difference(Point(35, 35).buffer(4, quad_segs=96)), 9, origin=(50, 35))
    oval = affinity.rotate(affinity.scale(Point(130, 40).buffer(10, quad_segs=128), 2.5, 1), -22)
    sc = synth.Scene(paper_mm=(185.0, 100.0), pieces=[plate, oval], square=None, text=[])
    rgb, info = synth.scan(sc, dpi=300)
    img = imaging.from_array(rgb, name="girada.png", dpi=300)
    S = pipeline.Session(img, sid="straighten-test")
    S.set_calibration(from_dpi(300, img.gray.shape, confirmed=True))
    return S


def test_end_to_end_tilted_scan(tilted):
    S = tilted
    r = S.compute("full")
    finals = [pr.final for pr in r.pieces]
    assert len(finals) == 2
    outs, orients, _ = straighten.straighten(finals, "auto")
    by = sorted(zip(outs, orients), key=lambda t: t[0].bounds[0])
    (plate, op), (oval, oo) = by
    assert op.method == "straight_edges" and op.angle_deg == pytest.approx(-9.0, abs=0.15)
    b = plate.bounds
    assert b[2] - b[0] == pytest.approx(60.0, abs=0.2) and b[3] - b[1] == pytest.approx(30.0, abs=0.2)
    assert oo.method == "principal_axis" and oo.angle_deg == pytest.approx(22.0, abs=0.5)
    b = oval.bounds
    assert b[2] - b[0] == pytest.approx(50.0, abs=0.25) and b[3] - b[1] == pytest.approx(20.0, abs=0.25)


def test_server_export_straightened(tilted):
    from fastapi.testclient import TestClient

    from calco import server

    S = tilted
    server._sessions[S.id] = S
    c = TestClient(server.app)
    st = c.post(f"/api/{S.id}/params", json={"straighten": "auto"}).json()
    plate = min(st["pieces"], key=lambda p: p["ref"][0])
    assert plate["straightening"]["method"] == "straight_edges"
    assert plate["straightened_box_mm"][0] == pytest.approx(60, abs=0.3)

    def svg_size(q):
        t = c.get(f"/api/{S.id}/export.svg?pieces={plate['name']}").text
        w = float(re.search(r'width="([\d.]+)mm"', t).group(1))
        h = float(re.search(r'height="([\d.]+)mm"', t).group(1))
        return w - 4, h - 4

    w, h = svg_size("auto")
    assert w == pytest.approx(60, abs=0.2) and h == pytest.approx(30, abs=0.2)
    c.post(f"/api/{S.id}/params", json={"straighten": "no"})
    w2, h2 = svg_size("no")
    assert w2 > 63 and h2 > 38  # not rotated: the box of the tilted part is larger
    c.post(f"/api/{S.id}/params", json={"straighten": "auto"})
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/{S.id}/report.zip").content))
    d = json.loads(z.read("report.json"))
    assert all(p["straightening"] is not None for p in d["pieces"])
    assert "orientation:" in z.read("report.txt").decode()
    # the same report in Spanish when the request asks for it
    z_es = zipfile.ZipFile(io.BytesIO(c.get(f"/api/{S.id}/report.zip", headers={"Accept-Language": "es"}).content))
    assert "orientación:" in z_es.read("report.txt").decode()
    d_es = json.loads(z_es.read("report.json"))
    assert [p["box_mm"] for p in d_es["pieces"]] == [p["box_mm"] for p in d["pieces"]]


def test_squircle_without_straight_sides_uses_min_box():
    t = np.linspace(0, 2 * np.pi, 720, endpoint=False)
    n = 3.0  # superellipse |x|^n + |y|^n = 1: bulging sides, no straight sections
    x = 20 * np.sign(np.cos(t)) * np.abs(np.cos(t)) ** (2 / n)
    y = 20 * np.sign(np.sin(t)) * np.abs(np.sin(t)) ** (2 / n)
    g = affinity.rotate(Polygon(np.c_[x, y]), 17, origin=(0, 0))
    o = straighten.analyze([g], "auto")
    assert o.method in ("min_rect", "straight_edges")
    w, h = _box_after(g, o)
    assert w == pytest.approx(40, abs=0.15) and h == pytest.approx(40, abs=0.15)
