"""Local API: open, calibrate, change parameters, export and template."""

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
    r = client.post("/api/open", files={"file": ("calco.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    return r.json(), info


@pytest.fixture(scope="module")
def monkeypatch_mod():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_open_and_state(client, opened):
    st, _ = opened
    assert st["calibration"]["level"] == "scan" and st["calibration"]["pending_confirmation"]
    assert len(st["pieces"]) == 4
    sid = st["sid"]
    assert client.get(f"/api/{sid}/image").status_code == 200
    m = client.get(f"/api/{sid}/mask.png")
    assert m.status_code == 200 and m.headers["content-type"] == "image/png"
    full = client.get(f"/api/{sid}/state?res=full").json()
    assert full["res"] == "full" and len(full["pieces"]) == 4


def test_params_and_export(client, opened):
    st, _ = opened
    sid = st["sid"]
    r = client.post(f"/api/{sid}/calibrate/dpi", json={"dpi": 300})
    assert r.json()["calibration"]["pending_confirmation"] is False
    r = client.post(f"/api/{sid}/params", json={"clearance_mm": 0.2, "mode": "replica"})
    assert r.json()["params"]["clearance_mm"] == 0.2
    svg = client.get(f"/api/{sid}/export.svg")
    assert svg.status_code == 200 and b'width="' in svg.content and b"mm" in svg.content
    dxf = client.get(f"/api/{sid}/export.dxf?style=spline")
    assert dxf.status_code == 200 and b"SECTION" in dxf.content
    z = client.get(f"/api/{sid}/report.zip")
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert {"pieces.svg", "pieces.dxf", "check.png", "report.json", "report.txt"} <= set(names)
    one = client.get(f"/api/{sid}/export.svg?pieces=part_1")
    assert one.content.count(b"<path") == 1
    client.post(f"/api/{sid}/params", json={"clearance_mm": 0.0})


def test_snap_measure_and_holes(client, opened):
    st, info = opened
    sid = st["sid"]
    Hm = info["H_mm_to_px"]
    a = (Hm @ np.array([10.0, 10.0, 1.0]))[:2].tolist()
    b = (Hm @ np.array([60.0, 10.0, 1.0]))[:2].tolist()
    m = client.post(f"/api/{sid}/measure", json={"p1": a, "p2": b}).json()
    assert m["mm"] == pytest.approx(50.0, abs=0.05)
    s = client.post(f"/api/{sid}/snap", json={"x": a[0], "y": a[1], "type": "stroke"}).json()
    assert "x" in s
    c = (Hm @ np.array([40.0, 26.0, 1.0]))[:2].tolist()
    r = client.post(f"/api/{sid}/hole", json={"type": "circle", "c1": c, "size": 4.0}).json()
    assert len(r["holes"]) == 1
    hid = r["holes"][0]["id"]
    assert client.delete(f"/api/{sid}/hole/{hid}").json()["holes"] == []


def test_template_pdf(client):
    r = client.get("/api/template.pdf?size=a4")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200 and 'data-i18n="app.name"' in r.text
    assert client.get("/static/app.js").status_code == 200


def test_unknown_session(client):
    assert client.get("/api/nada/state").status_code == 404


def test_role_piece_on_open_contour_closes_it(client, tmp_path_factory):
    """"Part" in the menu on an open outline closes it with manual joins and reports it."""
    sc = synth.Scene(square=None, text=[], pieces=[synth.shape_blob(), synth.shape_triangle()], gaps_per_piece=2,
                     gap_len_mm=(6.0, 8.0), seed=22)
    rgb, info = synth.scan(sc, dpi=300, seed=3)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG", dpi=(300, 300))
    st = client.post("/api/open", files={"file": ("abierto.png", buf.getvalue(), "image/png")}).json()
    sid = st["sid"]
    n0 = len(st["pieces"])
    assert n0 < 2 and st["open"]
    made = 0
    for g in synth.gt_pieces_mm(sc):
        p = g.representative_point()
        x, y = (np.array([p.x, p.y]) * info["px_per_mm"] - 0.5).tolist()
        r = client.post(f"/api/{sid}/role", json={"x": x, "y": y, "role": "piece"}).json()
        assert r["role_message"]["ok"], r["role_message"]
        made += r["role_message"]["joins"]
    assert made >= 1
    assert len(r["pieces"]) == 2 and r["open"] == []
    # "Remove manual joins" leaves it as it was
    r = client.delete(f"/api/{sid}/joins").json()
    assert len(r["pieces"]) == n0


def test_role_menu_and_role_validation(client, opened):
    """The role menu must send a valid role, and a request without one must not crash the server."""
    st, _ = opened
    sid = st["sid"]
    r = client.post(f"/api/{sid}/role", json={"x": 10.0, "y": 10.0})
    assert r.status_code == 400
    r = client.post(f"/api/{sid}/role", json={"x": 10.0, "y": 10.0, "role": "banana"})
    assert r.status_code == 400
    r = client.post(f"/api/{sid}/role", json={"x": 10.0, "y": 10.0, "role": "auto"})
    assert r.status_code == 200


def test_every_dataset_read_in_js_has_a_data_attribute():
    """Every `x.dataset.foo` that app.js reads must be written as `data-foo` in index.html or in the HTML
    that app.js builds. A rename on one side only (data-rol vs dataset.role) broke the role menu in 1.4.0."""
    import re
    from pathlib import Path

    static = Path(__file__).resolve().parent.parent / "src" / "calco" / "static"
    js = (static / "app.js").read_text(encoding="utf-8")
    html = (static / "index.html").read_text(encoding="utf-8")
    reads = set(re.findall(r"\.dataset\.([A-Za-z0-9_]+)\b(?!\s*=[^=])", js))
    written = set(re.findall(r"\bdata-([a-z0-9-]+)\s*=", html + js))
    written |= set(re.findall(r"\.dataset\.([A-Za-z0-9_]+)\s*=[^=]", js))
    to_attr = lambda name: re.sub(r"[A-Z]", lambda m: "-" + m.group(0).lower(), name)  # noqa: E731
    missing = sorted(n for n in reads if to_attr(n) not in written and n not in written)
    assert not missing, f"app.js reads dataset.{missing} but no element sets data-{[to_attr(m) for m in missing]}"
