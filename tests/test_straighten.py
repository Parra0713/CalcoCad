"""Enderezado automático al exportar: dirección según la forma, giro rígido (sin cambiar medidas) y
resultado de punta a punta desde un escaneo con piezas dibujadas giradas."""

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
    """Contorno remuestreado con ruido (como sale del calco ya suavizado, o peor)."""
    R = curves.resample(np.asarray(g.exterior.coords)[:-1], 0.1)
    holes = [curves.resample(np.asarray(h.coords)[:-1], 0.1) for h in g.interiors]
    return Polygon(R + RNG.normal(0, s, R.shape), [h + RNG.normal(0, s, h.shape) for h in holes])


def _box_after(g, o):
    b = affinity.rotate(g, o.angle_deg, origin=o.center).bounds
    return b[2] - b[0], b[3] - b[1]


@pytest.mark.parametrize("name, g, method, size", [
    ("rectángulo 7°", affinity.rotate(box(0, 0, 60, 30), 7), "rectas", (60, 30)),
    ("rectángulo 38°", affinity.rotate(box(0, 0, 60, 30), 38), "rectas", (60, 30)),
    ("cuadrado redondeado −12°", affinity.rotate(box(0, 0, 40, 40).buffer(-5).buffer(5), -12), "rectas", (40, 40)),
    ("pieza en L −20°", affinity.rotate(Polygon([(0, 0), (50, 0), (50, 10), (10, 10), (10, 40), (0, 40)]), -20), "rectas", (50, 40)),
    ("triángulo 10°", affinity.rotate(Polygon([(0, 0), (50, 0), (20, 30)]), 10), "rectas", (50, 30)),
    ("disco con ranura 15°", affinity.rotate(Point(0, 0).buffer(25, quad_segs=128).difference(box(-8, -2, 8, 2)), 15), "rectas", (50, 50)),
    ("forma D 30°", affinity.rotate(Point(0, 0).buffer(20, quad_segs=128).intersection(box(-30, -30, 30, 14)), 30), "rectas", (40, 34)),
    ("elipse 25°", affinity.rotate(affinity.scale(Point(0, 0).buffer(10, quad_segs=128), 3, 1), 25), "eje_principal", (60, 20)),
])
def test_orientation_by_shape(name, g, method, size):
    o = straighten.analyze([_noisy(g)], "auto")
    assert o.method == method, name
    w, h = _box_after(g, o)
    assert w == pytest.approx(size[0], abs=0.1) and h == pytest.approx(size[1], abs=0.1), (name, o.angle_deg)
    assert abs(o.angle_deg) <= 45.0 + 1e-9  # giro mínimo


def test_circle_is_not_rotated():
    o = straighten.analyze([_noisy(Point(3, 4).buffer(20, quad_segs=128))], "auto")
    assert o.method == "circulo" and o.angle_deg == 0.0


def test_horizontal_mode_puts_long_side_horizontal():
    g = affinity.rotate(box(0, 0, 20, 70), 6)  # alto y algo girado
    o = straighten.analyze([_noisy(g)], "horizontal")
    w, h = _box_after(g, o)
    assert w == pytest.approx(70, abs=0.1) and h == pytest.approx(20, abs=0.1)
    o2 = straighten.analyze([_noisy(g)], "auto")
    w2, h2 = _box_after(g, o2)
    assert h2 == pytest.approx(70, abs=0.1)  # giro mínimo: sigue de pie
    assert straighten.analyze([g], "no").angle_deg == 0.0


def _piece(poly, output="bezier"):
    p = geometry.GeomParams(output=output, smoothing_mm=0.1)
    R = np.asarray(poly.exterior.coords)[:-1]
    holes = [np.asarray(h.coords)[:-1] for h in poly.interiors]
    return geometry.build_piece(1, 1, R, holes, p, [], lambda q: q)


@pytest.mark.parametrize("output", ["bezier", "polilinea"])
def test_rotation_is_rigid_on_exported_paths(output):
    # rectángulo redondeado con un agujero circular, girado 11°
    base = box(10, 10, 70, 40).buffer(-4).buffer(4).difference(Point(25, 25).buffer(5, quad_segs=96))
    fp = _piece(affinity.rotate(base, 11, origin=(40, 25)), output)
    [out], [o], _ = straighten.straighten([fp], "auto")
    assert o.angle_deg == pytest.approx(-11.0, abs=0.05)
    # trayectorias (rectas, arcos y Bézier) y polígonos giran juntos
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
    # el agujero circular sigue siendo un círculo de 10 mm
    hole = max(out.polygons[0].interiors, key=lambda r: Polygon(r).area)
    assert 2 * math.sqrt(Polygon(hole).area / math.pi) == pytest.approx(10.0, abs=0.05)


def test_overlapping_pieces_are_relaid():
    a = _piece(affinity.rotate(box(0, 0, 60, 10), 40, origin=(30, 5)))
    b = _piece(box(50, 2, 56, 8))  # cabe junto a la barra inclinada, pero no junto a la barra derecha
    outs, _, relaid = straighten.straighten([a, b], "auto")
    assert relaid
    ga, gb = Polygon(outs[0].polygons[0]), Polygon(outs[1].polygons[0])
    assert ga.distance(gb) >= 4.9


# ------------------------------------------------------------------------------- de punta a punta
@pytest.fixture(scope="module")
def tilted(tmp_path_factory):
    import os
    os.environ.setdefault("CALCO_CONFIG_DIR", str(tmp_path_factory.mktemp("cfg")))
    plate = affinity.rotate(box(20, 20, 80, 50).difference(Point(35, 35).buffer(4, quad_segs=96)), 9, origin=(50, 35))
    oval = affinity.rotate(affinity.scale(Point(130, 40).buffer(10, quad_segs=128), 2.5, 1), -22)
    sc = synth.Scene(paper_mm=(185.0, 100.0), pieces=[plate, oval], square=None, text=[])
    rgb, info = synth.scan(sc, dpi=300)
    img = imaging.from_array(rgb, name="girada.png", dpi=300)
    S = pipeline.Session(img, sid="prueba-enderezar")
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
    assert op.method == "rectas" and op.angle_deg == pytest.approx(-9.0, abs=0.15)
    b = plate.bounds
    assert b[2] - b[0] == pytest.approx(60.0, abs=0.2) and b[3] - b[1] == pytest.approx(30.0, abs=0.2)
    assert oo.method == "eje_principal" and oo.angle_deg == pytest.approx(22.0, abs=0.5)
    b = oval.bounds
    assert b[2] - b[0] == pytest.approx(50.0, abs=0.25) and b[3] - b[1] == pytest.approx(20.0, abs=0.25)


def test_server_export_straightened(tilted):
    from fastapi.testclient import TestClient

    from calco import server

    S = tilted
    server._sessions[S.id] = S
    c = TestClient(server.app)
    st = c.post(f"/api/{S.id}/parametros", json={"straighten": "auto"}).json()
    plate = min(st["piezas"], key=lambda p: p["ref"][0])
    assert plate["enderezado"]["metodo"] == "rectas"
    assert plate["caja_enderezada_mm"][0] == pytest.approx(60, abs=0.3)

    def svg_size(q):
        t = c.get(f"/api/{S.id}/exportar.svg?piezas={plate['nombre']}").text
        w = float(re.search(r'width="([\d.]+)mm"', t).group(1))
        h = float(re.search(r'height="([\d.]+)mm"', t).group(1))
        return w - 4, h - 4

    w, h = svg_size("auto")
    assert w == pytest.approx(60, abs=0.2) and h == pytest.approx(30, abs=0.2)
    c.post(f"/api/{S.id}/parametros", json={"straighten": "no"})
    w2, h2 = svg_size("no")
    assert w2 > 63 and h2 > 38  # sin girar: la caja de la pieza inclinada es mayor
    c.post(f"/api/{S.id}/parametros", json={"straighten": "auto"})
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/{S.id}/informe.zip").content))
    d = json.loads(z.read("informe.json"))
    assert all(p["enderezado"] is not None for p in d["piezas"])
    assert "orientation:" in z.read("informe.txt").decode()
    # the same report in Spanish when the request asks for it
    z_es = zipfile.ZipFile(io.BytesIO(c.get(f"/api/{S.id}/informe.zip", headers={"Accept-Language": "es"}).content))
    assert "orientación:" in z_es.read("informe.txt").decode()
    d_es = json.loads(z_es.read("informe.json"))
    assert [p["caja_mm"] for p in d_es["piezas"]] == [p["caja_mm"] for p in d["piezas"]]


def test_squircle_without_straight_sides_uses_min_box():
    t = np.linspace(0, 2 * np.pi, 720, endpoint=False)
    n = 3.0  # superelipse |x|^n + |y|^n = 1: lados abombados, sin tramos rectos
    x = 20 * np.sign(np.cos(t)) * np.abs(np.cos(t)) ** (2 / n)
    y = 20 * np.sign(np.sin(t)) * np.abs(np.sin(t)) ** (2 / n)
    g = affinity.rotate(Polygon(np.c_[x, y]), 17, origin=(0, 0))
    o = straighten.analyze([g], "auto")
    assert o.method in ("rectangulo_minimo", "rectas")
    w, h = _box_after(g, o)
    assert w == pytest.approx(40, abs=0.15) and h == pytest.approx(40, abs=0.15)
