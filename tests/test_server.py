"""API local: abrir, calibrar, cambiar parámetros, exportar y plantilla."""

import io
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from calco import synth
from calco.server import app


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(scope="module")
def opened(client, tmp_path_factory, monkeypatch_mod):
    monkeypatch_mod.setenv("CALCO_CONFIG_DIR", str(tmp_path_factory.mktemp("cfg")))
    sc = synth.Scene(square=None)
    rgb, info = synth.scan(sc, dpi=300)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG", dpi=(300, 300))
    r = client.post("/api/abrir", files={"archivo": ("calco.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    return r.json(), info


@pytest.fixture(scope="module")
def monkeypatch_mod():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_open_and_state(client, opened):
    st, _ = opened
    assert st["calibracion"]["nivel"] == "escaneo" and st["calibracion"]["pendiente_confirmar"]
    assert len(st["piezas"]) == 4
    sid = st["sid"]
    assert client.get(f"/api/{sid}/imagen").status_code == 200
    m = client.get(f"/api/{sid}/mascara.png")
    assert m.status_code == 200 and m.headers["content-type"] == "image/png"
    full = client.get(f"/api/{sid}/estado?res=full").json()
    assert full["res"] == "full" and len(full["piezas"]) == 4


def test_params_and_export(client, opened):
    st, _ = opened
    sid = st["sid"]
    r = client.post(f"/api/{sid}/calibrar/dpi", json={"dpi": 300})
    assert r.json()["calibracion"]["pendiente_confirmar"] is False
    r = client.post(f"/api/{sid}/parametros", json={"holgura_mm": 0.2, "mode": "replica"})
    assert r.json()["parametros"]["holgura_mm"] == 0.2
    svg = client.get(f"/api/{sid}/exportar.svg")
    assert svg.status_code == 200 and b'width="' in svg.content and b"mm" in svg.content
    dxf = client.get(f"/api/{sid}/exportar.dxf?estilo=spline")
    assert dxf.status_code == 200 and b"SECTION" in dxf.content
    z = client.get(f"/api/{sid}/informe.zip")
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert {"piezas.svg", "piezas.dxf", "verificacion.png", "informe.json", "informe.txt"} <= set(names)
    one = client.get(f"/api/{sid}/exportar.svg?piezas=pieza_1")
    assert one.content.count(b"<path") == 1
    client.post(f"/api/{sid}/parametros", json={"holgura_mm": 0.0})


def test_snap_measure_and_holes(client, opened):
    st, info = opened
    sid = st["sid"]
    Hm = info["H_mm_to_px"]
    a = (Hm @ np.array([10.0, 10.0, 1.0]))[:2].tolist()
    b = (Hm @ np.array([60.0, 10.0, 1.0]))[:2].tolist()
    m = client.post(f"/api/{sid}/medir", json={"p1": a, "p2": b}).json()
    assert m["mm"] == pytest.approx(50.0, abs=0.05)
    s = client.post(f"/api/{sid}/snap", json={"x": a[0], "y": a[1], "tipo": "trazo"}).json()
    assert "x" in s
    c = (Hm @ np.array([40.0, 26.0, 1.0]))[:2].tolist()
    r = client.post(f"/api/{sid}/agujero", json={"tipo": "circulo", "c1": c, "medida": 4.0}).json()
    assert len(r["agujeros"]) == 1
    hid = r["agujeros"][0]["id"]
    assert client.delete(f"/api/{sid}/agujero/{hid}").json()["agujeros"] == []


def test_template_pdf(client):
    r = client.get("/api/plantilla.pdf?tamano=a4")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200 and 'data-i18n="app.name"' in r.text
    assert client.get("/static/app.js").status_code == 200


def test_unknown_session(client):
    assert client.get("/api/nada/estado").status_code == 404


def test_role_piece_on_open_contour_closes_it(client, tmp_path_factory):
    """«Pieza» en el menú sobre un contorno abierto lo cierra con uniones manuales y lo informa."""
    sc = synth.Scene(square=None, text=[], pieces=[synth.shape_blob(), synth.shape_triangle()], gaps_per_piece=2,
                     gap_len_mm=(6.0, 8.0), seed=22)
    rgb, info = synth.scan(sc, dpi=300, seed=3)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG", dpi=(300, 300))
    st = client.post("/api/abrir", files={"archivo": ("abierto.png", buf.getvalue(), "image/png")}).json()
    sid = st["sid"]
    n0 = len(st["piezas"])
    assert n0 < 2 and st["abiertos"]
    made = 0
    for g in synth.gt_pieces_mm(sc):
        p = g.representative_point()
        x, y = (np.array([p.x, p.y]) * info["px_per_mm"] - 0.5).tolist()
        r = client.post(f"/api/{sid}/rol", json={"x": x, "y": y, "rol": "pieza"}).json()
        assert r["mensaje_rol"]["ok"], r["mensaje_rol"]
        made += r["mensaje_rol"]["uniones"]
    assert made >= 1
    assert len(r["piezas"]) == 2 and r["abiertos"] == []
    # «Quitar uniones manuales» lo deja como estaba
    r = client.delete(f"/api/{sid}/uniones").json()
    assert len(r["piezas"]) == n0
