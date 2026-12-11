import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from calco import i18n, imaging, synth  # noqa: E402

# A translation key missing in English is a bug: fail the test instead of showing the bare key.
i18n.STRICT = True


@pytest.fixture(scope="session")
def scan300():
    sc = synth.Scene(square=None)
    rgb, info = synth.scan(sc, dpi=300)
    return sc, imaging.from_array(rgb, dpi=300), info


@pytest.fixture(scope="session")
def scan200():
    sc = synth.Scene(square=None, seed=5)
    rgb, info = synth.scan(sc, dpi=200, seed=7)
    return sc, imaging.from_array(rgb, dpi=200), info


@pytest.fixture(scope="session")
def photo_markers():
    sc = synth.template_scene("carta", square=True)
    rgb, info = synth.photo(sc, size=(2448, 3264), tilt=0.07, rot_deg=3, fill=0.86, k1=-0.05, paper_density=16.0)
    return sc, imaging.from_array(rgb), info


@pytest.fixture(scope="session")
def photo_square_tilt():
    from shapely.affinity import translate

    pcs = [translate(g, 25, 30) for g in synth.default_pieces()]
    sc = synth.Scene(paper_mm=(215.9, 279.4), pieces=pcs, square=((160.0, 200.0), 20.0, 0.5), text=[((40.0, 200.0), "M3 x2")])
    rgb, info = synth.photo(sc, size=(2448, 3264), tilt=0.05, rot_deg=3, fill=0.86, k1=0.0, paper_density=16.0, seed=3)
    return sc, imaging.from_array(rgb), info


@pytest.fixture(scope="session")
def scan_square():
    sc = synth.Scene(square=((165.0, 95.0), 20.0, 0.5), seed=2)
    rgb, info = synth.scan(sc, dpi=300, seed=3)
    return sc, imaging.from_array(rgb, dpi=None), info


@pytest.fixture(scope="session")
def hard_photo():
    """Réplica de una foto real difícil: textura fuerte, tachaduras planas, sombra de borde nítido y dos
    cuadros de referencia superpuestos; la hoja no entra completa."""
    sc, rgb, info = synth.hard_case()
    return sc, imaging.from_array(rgb), info
