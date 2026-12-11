"""Varios objetos en la misma hoja con trazos de intensidad distinta (versión 1.3).

Fallo reportado: con varios objetos, si los trazos de uno eran más fuertes que los de los demás, el
resultado final dejaba solo el más fuerte. Durante "calculando" (vista previa) sí se veían todos, y
marcar la pieza a mano tampoco ayudaba. Causas:

1. A resolución completa (escaneos de 600+ dpi) el grafito se ve poroso: un poro que atraviesa el trazo
   une el interior de la pieza con el papel y el lazo desaparece. Los trazos suaves tienen más poros.
2. El grosor del trazo se medía sobre el trazo poroso (salía a la mitad o menos).
3. Las normales "hacia el trazo" podían salir invertidas, y la detección de lápiz levantado comparaba
   contra el grosor global (dominado por el trazo más fuerte): los objetos suaves se reinterpolaban.
4. Un contorno partido en varios fragmentos no se marcaba como abierto, y "Pieza" en el menú no hacía
   nada sobre un contorno abierto.
"""

from pathlib import Path

import numpy as np
import pytest
from helpers import all_polys, deviation, match

from calco import curves, imaging, pipeline, synth, topology
from calco.calib.core import apply_h, from_dpi, from_two_points

REALES = Path(__file__).resolve().parent.parent / "ejemplos" / "reales"


@pytest.fixture(scope="module")
def porous_600():
    """Escaneo a 600 dpi con grafito poroso; dos piezas calcadas con mano mucho más suave."""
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
    assert len(full.pieces) == len(prev.pieces), "lo que se ve en la vista previa debe salir en el resultado final"
    polys = all_polys(full)
    for g in gts:
        best, iou = match(polys, g)
        assert iou > 0.98
        assert deviation(best, g)["max"] < 0.3
    # sin tramos "reconstruidos" inventados por los poros
    assert sum(len(p.rebuilt_px) for p in full.pieces) <= 2


def test_stroke_width_is_measured_through_graphite_pores(porous_600):
    sc, img, info = porous_600
    S = pipeline.Session(img)
    sw = S.width().median_px
    # los grosores reales del generador están entre 0.45 y 0.65 mm → 10.6 a 15.4 px a 600 dpi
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
    assert len(r.open_groups) >= 2, "cada contorno con huecos largos debe marcarse en rojo"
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
        assert deviation(best, g)["max"] < 1.0  # huecos de 6-8 mm reconstruidos


def test_close_around_inside_a_closed_piece_changes_nothing(scan300):
    sc, img, info = scan300
    S = pipeline.Session(img)
    S.set_calibration(from_dpi(300, img.gray.shape, confirmed=True))
    n = len(S.compute("preview").pieces)
    lp = next(l for l in S.topo("preview").loops if l.role == topology.ROLE_PIECE)
    ref = pipeline.to_full([lp.ref], S.f)[0]
    res = S.close_around(*ref)
    assert res["ok"] and res["uniones"] == 0
    assert S.manual_bridges == []
    assert len(S.compute("preview").pieces) == n


def test_normals_point_into_the_stroke_even_if_edge_sits_inside_it():
    """El borde refinado puede quedar 1-2 px dentro del trazo: las normales deben seguir apuntando a la tinta."""
    import cv2

    ink = np.zeros((200, 200), np.uint8)
    cv2.circle(ink, (100, 100), 70, 1, thickness=12)
    labels = np.zeros((200, 200), np.int32)
    inside = np.zeros_like(ink)
    cv2.circle(inside, (100, 100), 63, 1, thickness=-1)
    labels[inside.astype(bool) & ~ink.astype(bool)] = 7
    ang = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    P = np.stack([100 + 66.0 * np.cos(ang), 100 + 66.0 * np.sin(ang)], 1)  # ~2 px dentro del trazo
    n = curves._outward_normals(P, labels, 7)
    radial = (P - 100.0) / np.linalg.norm(P - 100.0, axis=1, keepdims=True)
    assert np.mean(np.sum(n * radial, axis=1) > 0.9) > 0.99


# ------------------------------------------------------------------ fotos reales (ejemplos/reales)
def _real(name):
    p = REALES / name
    if not p.exists():
        pytest.skip(f"falta {p}")
    img = imaging.load_image(str(p))
    S = pipeline.Session(img)
    S.set_calibration(from_two_points((0, 0), (100, 0), 10.0, img.gray.shape))
    return S


def test_real_scan_with_faint_and_strong_strokes_keeps_all_four_objects():
    """Escaneo a ≈730 dpi: cuadro con trazo fuerte, llave inglesa y llave hexagonal pequeña con trazo suave."""
    S = _real("escaneo_varios_objetos.jpg")
    prev = S.compute("preview")
    full = S.compute("full")
    assert len(prev.pieces) == 4
    assert len(full.pieces) == 4, "antes de 1.3 solo quedaba el cuadro (el trazo más fuerte)"
    total = sum(sum(len(c) for c in p.contact_px) for p in full.pieces)
    rebuilt = sum(sum(len(z) for z in p.rebuilt_px) for p in full.pieces)
    assert rebuilt < 0.03 * total


def test_real_contrast_filtered_scan_pieces_closed_by_click():
    """Mismo escaneo pasado por un filtro de alto contraste: los trazos suaves quedan punteados o borrados.
    La llave inglesa y la hexagonal pequeña no se cierran solas, pero se marcan con un clic."""
    S = _real("escaneo_varios_objetos_contraste.jpg")
    assert len(S.compute("preview").pieces) == 2
    for p in ((545, 950), (770, 725)):  # dentro del mango de la llave inglesa / del brazo de la hexagonal
        res = S.close_around(*pipeline.to_full([p], S.f)[0])
        assert res["ok"], res
    assert len(S.compute("preview").pieces) == 4
    assert len(S.compute("full").pieces) == 4


def test_real_phone_photo_four_objects_and_no_false_open_contours():
    S = _real("foto_varios_objetos_hoja.jpeg")
    r = S.compute("full")
    assert len(r.pieces) == 4
    assert r.open_groups == [], "el canto de la hoja contra la mesa no es un contorno abierto"
