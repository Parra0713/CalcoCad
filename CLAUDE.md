# CLAUDE.md — Calco a CAD

App web local (Python + FastAPI + canvas JS) que convierte la foto o el escaneo de un **calco a lápiz** de
una pieza real en **SVG y DXF 1:1 en mm**. Pensada para Windows 11 (también corre en Linux y macOS). El
manual del usuario está en `docs/MANUAL.md` (el README es la presentación del repo); este archivo es
para trabajar en el código.

**Idioma:** todo en español (interfaz, mensajes de error, docstrings, comentarios, nombres de pruebas en
inglés como ya están). Los mensajes al usuario dicen qué hacer, no cómo funciona por dentro.

## Comandos

```bash
uv sync                      # instala dependencias (Python 3.12, ver .python-version)
uv run calco                 # servidor en http://127.0.0.1:8765 y abre el navegador (--puerto, --sin-navegador)
uv run pytest -q             # 78 pruebas, ~2.5 min en 2 núcleos
uv run pytest -q tests/test_varios_objetos.py      # un archivo
uv run pytest -q -k porous                          # por nombre
uv run python -m calco.synth --salida ejemplos      # regenerar ejemplos sintéticos con verdad terreno
```

- En Windows se arranca con `iniciar.bat`, que pone `UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\CalcoCAD\venv`
  (si la carpeta del proyecto está en una carpeta sincronizada, el venv NO debe vivir dentro). No crees
  `.venv` dentro del proyecto en Windows.
- `uv run --frozen`: si cambias dependencias, actualiza `uv.lock` (`uv lock`). La versión vive en
  `pyproject.toml`, `src/calco/__init__.py` y la entrada `name = "calco"` de `uv.lock`.
- El frontend no se compila: `src/calco/static/{index.html,app.js,style.css}` se sirven tal cual.

## Arquitectura (flujo de datos)

```
imaging.load_image → Session (pipeline.py) → normalize → ink (histéresis) → gaps (unión de huecos)
  → topo (lazos y roles) → curves.refine_edge (subpíxel) → geometry.build_piece (mm, Shapely)
  → straighten (solo al exportar) → export (SVG/DXF) / report (ZIP)
calib/ (niveles 0-4) produce un Calibration: px → mm (homografía + distorsión) + incertidumbre
server.py: API FastAPI; state() serializa todo lo que la interfaz dibuja
```

| Módulo | Qué hace |
|---|---|
| `normalize.py` | Fondo (cierre morfológico), oscuridad `D`, `Dn` = D normalizado por el máximo local del trazo |
| `segment.py` | `hysteresis`, `stroke_width`, `close_gaps` (pareo de extremos del esqueleto, puentes, extremos sueltos) |
| `topology.py` | Regla de contacto: se etiquetan regiones SIN tinta; profundidad impar = pieza, par = agujero |
| `curves.py` | Borde subpíxel a media altura, lápiz levantado (`thin_backing_mask`), esquinas, Bézier, snap |
| `geometry.py` | Modos (réplica/paredes/literal), holgura, sesgo del lápiz, agujeros insertados |
| `pipeline.py` | `Session`: caché por etapas (LRU por tupla de parámetros), vista previa vs completa, acciones del usuario |
| `calib/` | `markers` (AprilTag plantilla), `paper` (hoja), `square`+`quadfind` (cuadro dibujado), `auto` (cascada) |
| `synth.py` | Generador de calcos sintéticos con verdad terreno (piezas, trazos, huecos, grano, poros, foto/escaneo) |

## Invariantes que no se pueden romper

1. **Regla de contacto**: el borde real de la pieza es el borde del trazo que tocó la pieza (borde interior
   del trazo exterior; borde exterior del anillo de un agujero). Sale de `topology` + `refine_edge`.
2. **Coordenadas**: centro del píxel (fila r, col c) en (x=c, y=r); borde del píxel 0 en x=-0.5. Todo lo que
   entra/sale de `Session` (clics, overlays, puentes manuales, overrides) está en px de la imagen COMPLETA.
   `to_res`/`to_full` convierten a/desde la vista previa (`Session.f` = escala de la vista previa, ~1300 px).
3. **Lo que se ve en la vista previa es lo que se exporta.** `res="full"` nunca debe perder un lazo útil que
   la vista previa tenía. `Session._preview_barrier` lo garantiza (cierre local anti-poros + eje de respaldo).
4. **Geometría en mm** a partir de la calibración; el píxel solo existe hasta `to_mm`.
5. **El suavizado anti-grano solo decide QUÉ es tinta** (topología). El borde de contacto siempre se ubica
   con el `Dn` original en `refine_edge`.
6. Una pieza problemática nunca tumba la petición: `_build_pieces` captura y la pieza lleva un aviso.
7. Servidor solo en `127.0.0.1`; las imágenes no salen del PC.

## Caché de `Session` (pipeline.py)

`self._c[...]` son LRU por clave. Si una etapa empieza a depender de un parámetro nuevo, agrégalo a SU clave
(`norm`, `ink`, `width`, `gaps`, `topo`, `pieces`), o el cambio no se verá al mover el control. `set_calibration`
y `auto_calibrate` limpian `topo` y `pieces`. `width()` se mide una vez con sensibilidad 0.5 (no depende del
deslizador) y, si la vista previa reduce mucho, a resolución completa en recortes (`_width_full_crops`).

## Lecciones (fallos reales ya corregidos; no reintroducir)

- **Grafito poroso a 600+ dpi** (v1.3): a resolución completa los poros atraviesan el trazo y el lazo se fuga
  al papel; los trazos suaves se pierden y queda solo el más fuerte. Arreglo: `grain_sigma_for` (suavizado
  ∝ grosor en `ink("full")` cuando `f < 0.95`) + `_preview_barrier`. El relleno de poros se guarda en
  `topo.pore_fill` y NO cuenta como "reconstruido".
- **Medir grosor sobre trazo poroso** da la mitad: `_crop_width_samples` suaviza y rellena poros cerrados.
- **Normales invertidas** en `curves._outward_normals`: el borde refinado queda 1-2 px dentro del trazo y la
  prueba a 1 px salía al azar. Ahora vota a varias distancias por ambos lados.
- **Grosor global vs. por contorno**: con varios objetos, el trazo más grueso sube la mediana y los suaves
  parecían "lápiz levantado" en todo su recorrido. `thin_backing_mask` usa el grosor propio del contorno y
  descarta rachas más cortas que ~0.75 grosor (poros del grano).
- **Contornos en varios fragmentos** no se marcaban como abiertos: `_open_fragment_groups`. Extremos que
  tocan el borde de la imagen (canto de la hoja) se descartan.
- **"Pieza" sobre contorno abierto**: `Session.close_around` → `_plan_close` / `_plan_close_with`. Une
  extremos del hueco más corto al más largo hasta encerrar el punto; un fragmento solo se une consigo
  mismo si es el único con extremos sueltos (si no, la cuerda recorta la pieza). Lo llama `/api/{sid}/rol`
  cuando el punto no está en ningún lazo y devuelve `mensaje_rol`.
- Texturas de papel, sombras duras, tachaduras y cuadros cruzados: ver `tests/test_real_cases.py` (v1.1).
- Con el contorno exterior abierto, los agujeros de esa pieza aparecen como "piezas" (profundidad 1). Es
  esperado: al cerrar el exterior vuelven a ser agujeros.

## Pruebas

- `tests/conftest.py` tiene fixtures de escenas sintéticas (`scan300`, `scan200`, `photo_markers`,
  `photo_square_tilt`, `scan_square`, `hard_photo`). `tests/helpers.py`: `match` (IoU), `deviation`
  (Hausdorff en mm), `rigid_register`.
- Fotos reales en `ejemplos/reales/` (las pruebas hacen `skip` si faltan). Un caso real nuevo que falle →
  agrégalo ahí con su prueba en `tests/test_varios_objetos.py` o `tests/test_real_cases.py`, y si se puede,
  una réplica sintética con verdad terreno (`synth.Scene`: `faint_pieces`, `porosity`, `gap_len_mm`, ...).
- Criterios del documento original que las pruebas vigilan: desviación ≤ 0.15 mm a 300 dpi, ≤ 0.3 mm en
  foto con plantilla, error de escala < 0.5 %, cuadro/marcadores/texto nunca como piezas, holgura en la
  dirección correcta, contornos abiertos siempre avisados, deslizadores rápidos (< 300 ms en la prueba).
- Antes de dar algo por terminado: `uv run pytest -q` completo. Confirma que una prueba nueva FALLA sin el
  arreglo.

## Depurar una imagen que falla

```python
from calco import imaging, pipeline
from calco.calib.core import from_two_points
img = imaging.load_image("ejemplos/reales/xxx.jpg")
S = pipeline.Session(img)
S.set_calibration(from_two_points((0, 0), (100, 0), 10.0, img.gray.shape))  # escala ficticia si no hay referencia
for res in ("preview", "full"):
    r = S.compute(res)
    print(res, len(r.pieces), [(l.role, l.bbox) for l in r.topo.loops if l.listed], len(r.open_groups))
# r.topo.ink: máscara de tinta; S.norm(res).D / .Dn; p.contact_px y p.rebuilt_px por pieza
```

Compara SIEMPRE vista previa contra completa; dibuja `contact_px` (rojo) y `rebuilt_px` (ámbar) sobre la
imagen para ver qué pasó. Si hay muchos tramos ámbar en un trazo sano, algo está mal (no es "normal").

## Sobre las fotos de `ejemplos/reales/`

- Escaneo a ≈730 dpi sin DPI en el archivo, la misma hoja con filtro de alto contraste y dos fotos de celular.
- El cuadro dibujado en esas hojas mide ≈40 mm (no los 20 mm por defecto): para calibrar con él hay que
  poner el lado real en *Lado del cuadro*.
- Los filtros de "documento"/alto contraste de las apps de escáner destruyen los trazos suaves.
