[English](MANUAL.md) · **Español**

# Manual de CalcoCad

Guía completa: instalación, uso, calibración, geometría, formatos, precisión y arquitectura. El
[README](../README.es.md) tiene una guía de instalación y uso más corta.

## 1. Instalación y arranque en Windows 11

1. Descarga el proyecto (`git clone https://github.com/Parra0713/CalcoCad.git` o *Code → Download ZIP*
   en GitHub) y déjalo en cualquier carpeta, por ejemplo `Documentos\CalcoCad`.
2. Haz doble clic en **`start.bat`**.
   - La primera vez instala [uv](https://docs.astral.sh/uv/) (gestor de Python, no necesita nada previo),
     descarga Python 3.12 y las librerías. Tarda unos minutos y necesita internet **solo esa vez**.
   - Después abre el navegador en `http://127.0.0.1:8765/`. Cierra la ventana negra para salir.
3. Si `start.bat` no puede instalar uv (antivirus, política de la empresa), instálalo a mano y vuelve
   al paso 2:
   ```
   winget install --id=astral-sh.uv -e
   ```

El entorno de Python se guarda en `%LOCALAPPDATA%\CalcoCAD\venv`, fuera de la carpeta del proyecto: así
OneDrive (o el Escritorio sincronizado) no intenta subir cientos de MB de librerías. Si tenías una versión
anterior, puedes borrar la carpeta `.venv` que quedó dentro del proyecto.

Desde una terminal, en la carpeta del proyecto, también funciona `uv run calco`
(opciones: `--port 9000`, `--no-browser`; los nombres antiguos `--puerto` y `--sin-navegador` siguen
funcionando). En Linux o macOS: `./start.sh`.

El servidor solo escucha en `127.0.0.1`: nadie en tu red puede conectarse.

## 2. Uso en cinco pasos

1. **Abrir imagen**: arrastra la foto o el escaneo (JPG, PNG, TIFF, HEIC de iPhone, WEBP).
2. **Calibración**: la app prueba sola, de la referencia más precisa a la menos precisa, y muestra cuál
   usó, la escala en mm/px y la incertidumbre (±mm en 100 mm). Si nada sirve, te pide un clic.
3. **Revisa las piezas** en los dos visores (foto con vectores y máscara de trazos). En la lista puedes
   cambiar cada lazo a pieza / agujero / no es pieza. Los trazos abiertos aparecen en rojo con un botón
   **Unir**. Los tramos ámbar son huecos del lápiz que se reconstruyeron. Si una pieza no aparece
   porque su contorno quedó abierto, haz clic dentro de ella y elige **Pieza**: la app lo cierra sola.
4. **Geometría**: modo (réplica, paredes, trazo literal), holgura, suavizado, snap a rectas y arcos,
   agujeros por medida.
5. **Exportar SVG / DXF** o el **Informe** (ZIP con SVG, DXF, imagen de verificación e informe en texto y
   JSON). Puedes exportar solo las piezas marcadas en la lista. Las piezas salen enderezadas (sección 5).

Atajos: rueda = zoom, arrastrar = mover, `L` lupa (con `+`/`−` cambia 6×–10×), `F` encuadrar,
`M` medir, `U` unir, `Esc` cancelar, `Ctrl+Z` deshace la última esquina.

**Idioma**: la interfaz está en inglés y en español; el selector está en la barra superior. Al cambiar de
idioma no se recalcula nada ni se pierde la imagen abierta. Se recuerda en el navegador; la primera vez
se usa el idioma del navegador, o inglés si no hay traducción. El informe sale en el idioma de la
interfaz. Los nombres de pieza (`part_1`…) y de capa del SVG/DXF son iguales en todos los idiomas, para
que un archivo exportado no cambie según quién lo exportó.

## 3. Cómo calcar

- Fija la hoja con cinta y no muevas la pieza mientras calcas.
- Lápiz **lo más vertical posible y siempre con el mismo ángulo**, punta afilada o portaminas de 0.5 mm.
  La punta va pegada al borde de la pieza, por fuera.
- **Agujeros**: trázalos por dentro. Si el lápiz no cabe, marca el centro con una cruz pequeña; después,
  con la herramienta *Círculo* (o *Ranura*), haz clic en la cruz y escribe el diámetro medido con calibre.
- **Referencia en la misma hoja**: la plantilla con marcadores (lo mejor) o un cuadro de 20 mm dibujado
  con regla, lejos de las piezas y sin tocarlas.
- **Foto**: de frente, con luz difusa y sin la sombra del celular. Un escaneo plano es lo más preciso.
- Si levantas el lápiz, retoma en el mismo punto. Los huecos cortos se unen solos; los largos se marcan.

## 4. Calibración

| Nivel | Referencia | Cuándo | Qué corrige |
|---|---|---|---|
| 0 | **Plantilla con marcadores** (PDF desde la app: Carta, A4, A3) | Siempre que puedas | Perspectiva de toda la hoja y distorsión de lente |
| 0 | **DPI del escaneo** | Escaneos con resolución en los metadatos | Escala (se pide confirmar) |
| 0 | **Hoja de tamaño conocido** | Foto con la hoja completa sobre fondo oscuro | Perspectiva de la hoja (no la lente) |
| 1 | **Cuadro automático** (20 mm por defecto) | Cuadro dibujado con regla en la hoja | Escala; perspectiva solo si es estadísticamente significativa |
| 2 | **Clic en el cuadro** | El automático dudó | Igual que el nivel 1 |
| 3 | **4 esquinas** con lupa y ajuste subpíxel | El cuadro no se detecta | Escala y perspectiva del cuadro |
| 4 | **2 puntos** y su distancia real | No hay cuadro | Solo escala |

- **Plantilla**: está en la carpeta `templates/` y también se descarga desde la app. Imprímela al **100 %** (desactiva "Ajustar a la página") y comprueba con calibre que la
  regla impresa mide 100.0 mm. La app detecta qué plantilla es por los identificadores de los marcadores.
- **Cuadro**: el lado se mide sobre el **eje del trazo** por defecto, lo que cancela el grosor del lápiz.
  Si mediste otro borde con calibre, elige "borde interior" o "borde exterior".
- **El lado del cuadro tiene que ser el real.** La app supone 20 mm; si dibujaste uno de 40 mm y no
  cambias el campo *Lado del cuadro*, todas las piezas salen a la mitad. La app no tiene forma de
  saberlo por sí sola.
- **Escaneos sin DPI en el archivo** (muchas apps de escáner y WhatsApp los borran): escribe la resolución
  del escaneo y usa *Usar dpi*. Si escaneaste la hoja completa, el ancho en píxeles dividido por el
  ancho de la hoja en pulgadas da los dpi (Carta: 8.5 in, A4: 8.27 in).
- **Varios cuadros, o cuadros cruzados**: el cuadro se busca por sus cuatro rectas, así que se encuentra
  aunque otro cuadro o una línea lo atraviese. Si hay más de un cuadro plausible, la app no elige sola:
  los marca en azul, dice cuánto difieren sus lados y te pide un clic sobre el trazo del que mide 20 mm.
  Los lazos que forman los cuadros cruzados no aparecen como piezas.
- **Verificación cruzada**: si además de la plantilla o el escaneo hay un cuadro dibujado, la app lo
  mide y muestra cuánto dio (por ejemplo, 20.03 mm para un cuadro de 20).
- **Medir** (`M`): dos clics sobre la foto y la distancia aparece en mm con su incertidumbre, para
  compararla con tu calibre.
- **Un cuadro pequeño fija bien la escala, pero mal la perspectiva lejos de él.** La app estima con
  Monte Carlo cuánto ruido tiene la perspectiva calculada desde el cuadro y elige entre corregirla
  (homografía) o ignorarla (afinidad) con un umbral ajustado en fotos sintéticas de inclinación conocida.
  Si la foto está inclinada y las piezas quedan lejos del cuadro, lo avisa; la incertidumbre informada
  incluye la perspectiva que el ruido no deja distinguir.

## 5. Geometría y holgura

| Modo | Qué exporta | Uso |
|---|---|---|
| **Réplica** (por defecto) | Contorno de contacto y agujeros, relleno sólido | Reproducir la pieza |
| **Pared interior** | Pared de espesor `t` hacia adentro, conserva las cotas exteriores | Réplica hueca, carcasas |
| **Pared exterior** | Pared de espesor `t` hacia afuera, conserva las cotas interiores | Soportes, fundas, alojamientos |
| **Trazo literal** | Eje del trazo o su borde interior / exterior, como línea | Depuración, calcos no estándar |

**Convención de holgura: positiva = más juego en el ensamble.**

| Modo | Holgura positiva | Holgura negativa |
|---|---|---|
| Réplica | Achica el contorno exterior **y agranda los agujeros** | Ajuste a presión |
| Pared interior | Achica el contorno exterior (la pared conserva `t`) | — |
| Pared exterior | **Agranda la cavidad** para que la pieza real entre (la pared conserva `t`) | — |
| Trazo literal | No aplica | No aplica |

Por defecto: 0.00 mm en réplica y +0.15 mm en pared exterior (buen punto de partida en FDM con boquilla
de 0.4 mm). Orden de aplicación: contorno de contacto → agujeros insertados → **sesgo del lápiz** →
**holgura** → modo. El sesgo y la holgura se informan por separado.

**Sesgo del lápiz**: calca una moneda o un bloque calibrado, usa *Medir con un objeto conocido*, haz clic
dentro de su calco y escribe la medida real. La app guarda cuánto más grande (o chico) sale tu calco por
lado y lo compensa en adelante. Se puede activar, desactivar y reiniciar. El perfil se guarda en
`%APPDATA%\CalcoCAD\pencil_profile.json` (si existe el `perfil_lapiz.json` de la versión 1.3 o anterior, se
lee ese).

**Esquinas**: se detectan por ángulo de giro a dos escalas (un redondeo real no se confunde con una
esquina). Las esquinas que la punta del lápiz redondea se reconstruyen intersectando los lados rectos.
Al desplazar contornos, las uniones pueden ser afiladas (conservan vértices) o redondeadas.

**Rectas, arcos y círculos exactos** (apagado por defecto): con la casilla activa, cada tramo entre
esquinas que se desvía menos que la tolerancia se reemplaza por una recta o un arco exacto. Debajo de la
casilla se ve cuántos tramos califican y su desviación máxima **antes** de aplicarlo.

**Enderezado al exportar.** Cada pieza se gira alrededor de su centro; es un giro rígido, así que no
cambia ninguna medida. Solo cambia lo que se exporta: la vista sobre la foto sigue en su posición
original para que puedas comparar con el calco. Cómo se decide el giro, en orden:

| Forma | Criterio | Ejemplos |
|---|---|---|
| Con lados rectos | Se ajustan los tramos rectos (exterior **y agujeros**) y se agrupan por dirección módulo 90°. La familia con más longitud queda exactamente horizontal/vertical | Rectángulos, placas, piezas en L, triángulos (lado más largo), hexágonos, un disco con una ranura o un plano |
| Círculo | No tiene orientación: no se gira | Arandelas, discos |
| Curva y alargada | Eje principal de inercia horizontal o vertical | Elipses, óvalos, gotas, siluetas orgánicas |
| "Cuadrada" sin lados rectos | La orientación con la caja de menor área | Lados abombados (squircle) |
| Sin dirección dominante | No se gira | Manchas casi redondas |

- *Enderezar al exportar* aplica el giro más pequeño posible (como máximo 45°), así la pieza conserva la
  posición en que la dibujaste: lo que estaba "de pie" sigue de pie.
- *Lado largo horizontal* además gira 90° si la pieza queda más alta que ancha.
- Si al enderezar dos piezas llegaran a tocarse, se reacomodan en fila con 5 mm entre ellas. El informe
  lo avisa.
- El informe de verificación (`report.txt` / `report.json`) incluye por pieza el giro, el criterio usado,
  los lados rectos que lo decidieron y la caja exportada.
- Precisión del giro en las pruebas: ±0.01° en figuras sintéticas con ruido y ±0.15° de punta a punta
  sobre un escaneo a 300 dpi con piezas dibujadas giradas.

## 6. Qué formato usar en cada programa

| Programa | Formato | Cómo importarlo | Nota |
|---|---|---|---|
| **Fusion 360** | **DXF** | *Insertar → Insertar DXF*, elige **mm** como unidad | Usuarios de Autodesk reportan que Fusion asume 96 dpi en los SVG; el DXF respeta las unidades. Si no eliges unidad, Fusion toma cm |
| **FreeCAD** | **DXF** | *Archivo → Importar*, luego *Draft → Draft a Sketch* y *Pad* en Part Design | El importador de SVG de FreeCAD ha tenido errores de escala |
| **OrcaSlicer** | **SVG** | Agrega el SVG como pieza (o como volumen negativo) y extrúyelo | Por lo que dice su documentación, no importa DXF |
| Inkscape / láser | SVG | Abrir | `width`/`height` en mm y `viewBox` en mm |

**Importante:** la importación en OrcaSlicer, Fusion 360 y FreeCAD no está automatizada en las pruebas.
Esta tabla sale de la documentación de cada programa y de foros de usuarios, y los archivos se validan
con `ezdxf` y con un lector de XML. Para confirmarlo en tu equipo hay un archivo de prueba en
`examples/import_test/`: un **cuadrado de 50 mm con un agujero de 10 mm**. Impórtalo y mide.

Detalles de los archivos:

- **SVG**: `width="…mm" height="…mm" viewBox="0 0 … …"` (1 unidad = 1 mm), origen arriba a la izquierda y
  eje Y hacia abajo, una `<path>` cerrada por pieza con `id` (`part_1`…), `fill-rule="evenodd"` y sin trazo. Curvas
  como Bézier cúbicas (tolerancia ≤ 0.05 mm) o arcos exactos.
- **DXF**: R2010, `$INSUNITS = 4` (mm), una capa por pieza (`PART_1`…), origen abajo a la izquierda con Y hacia
  arriba (el dibujo no queda espejado). Por defecto *LWPOLYLINE* cerrada: rectas y arcos exactos
  (`bulge`), Bézier aplanadas a 0.005 mm. Opción *splines*: LINE / ARC / SPLINE con extremos coincidentes.

## 7. Precisión

### Lo que mide el software (imágenes sintéticas con verdad terreno)

Pruebas con 160 piezas sintéticas en escaneos: escuadra con muesca, filete y agujero cuadrado; curva libre
con agujero; cuadrilátero con esquina de 40°; arandela. Trazos de grosor irregular de 0.3 a 1.0 mm, hasta 3
levantadas de lápiz por pieza (huecos completos y parciales), ruido, textura de papel e iluminación
desigual. "Desviación" es la distancia máxima entre el contorno exportado y el real, en ambos sentidos.

| Captura | Desviación típica (mediana) | p95 | Máxima | Objetivo |
|---|---|---|---|---|
| Escaneo 300 dpi, trazo 0.45–0.65 mm | 0.050 mm | 0.08 mm | 0.10 mm | ≤ 0.15 mm ✓ |
| Escaneo 300 dpi, trazo fino 0.3–0.4 mm | 0.051 mm | 0.07 mm | 0.09 mm | ≤ 0.15 mm ✓ |
| Escaneo 300 dpi, trazo grueso 0.8–1.0 mm | 0.046 mm | 0.08 mm | 0.09 mm | ≤ 0.15 mm ✓ |
| Escaneo 600 dpi | 0.023 mm | 0.04 mm | 0.04 mm | — |
| Escaneo 200 dpi | 0.073 mm | 0.10 mm | 0.42 mm (1 de 32) | — |
| Foto de celular con plantilla (perspectiva + distorsión de lente) | — | — | 0.08 mm | ≤ 0.3 mm ✓ |
| Foto difícil: papel con textura fuerte, sombra de borde nítido, tachaduras, cuadros cruzados (cuadro elegido con clic) | — | — | 0.13 mm | — |

| Escala | Error medido | Criterio |
|---|---|---|
| Escaneo con DPI | < 0.1 % | < 0.5 % ✓ |
| Foto con marcadores (inclinada, con distorsión de lente) | ≤ 0.03 % | < 0.5 % ✓ |
| Foto con cuadro de 20 mm, de frente | 0.17 % (informada: ±0.8 mm en 100 mm) | — |
| Foto con cuadro de 20 mm, inclinada | 0.25–1.0 % (informada: ±1.1 mm en 100 mm) | — |
| Foto difícil (la de arriba), cuadro elegido con clic | 0.20 % (informada: ±0.7 mm en 100 mm) | — |

Tiempos en el equipo de prueba (2 núcleos virtuales, foto de 12 MP): abrir y calibrar ≈ 1–2.5 s; mover
holgura, suavizado o modo ≈ 15–65 ms; sensibilidad y unión de huecos ≈ 120–170 ms; recálculo en
resolución completa al soltar el control ≈ 2.5 s (en segundo plano). En un PC de escritorio debería ser
más rápido.

Con fotos reales (papel con textura fuerte, tachaduras, cuadros cruzados, escaneos de 700+ dpi con trazos
de intensidad distinta) las piezas salen cerradas y los cuadros quedan fuera de la lista de piezas. Ahí no
hay verdad terreno: la medida hay que confirmarla con calibre.

### Lo que agrega el calco a mano

Las cifras anteriores miden el software. El resultado real suma:

- **Error del calco: típicamente 0.2–0.5 mm** (inclinación y desgaste de la punta, papel que se mueve).
  El perfil de sesgo del lápiz compensa la parte sistemática.
- **Chaflanes y bordes redondeados**: el lápiz sigue la silueta más ancha, no el borde de la base.
- **Detalles cóncavos más estrechos que la punta** (ranuras de menos de ~0.5 mm) no se pueden calcar.
- **Fotos sin marcadores**: con solo el cuadro de 20 mm, el error de escala puede llegar al 0.5–2 % si la
  foto está inclinada y las piezas están lejos del cuadro. La app lo estima y lo avisa.
- **Hoja de tamaño conocido**: el papel tiene una tolerancia de corte de 1–2 mm (≈ 0.5–1 %) y este nivel
  no corrige la distorsión de lente.

## 8. Tecnologías elegidas

| Decisión | Elegida | Por qué | Descartada |
|---|---|---|---|
| Base y arranque | Python 3.12 + **uv** | Un comando instala Python y todo; ecosistema de geometría y visión maduro | Node + OpenCV.js: geometría (offsets, booleanas, DXF) mucho más débil |
| Servidor | **FastAPI** + Uvicorn, solo 127.0.0.1 | Ligero, API clara | Flask: sin validación ni asincronía nativa |
| Interfaz | **HTML + Canvas + JS sin compilación** | La lupa, el zoom y el snap corren en el navegador: fluidos | NiceGUI / Streamlit / Gradio: cada movimiento del ratón pasa por el servidor; PySide6: pesado y no es web |
| Traducciones | **Catálogos JSON planos** + `t()` con respaldo en inglés; los mensajes del backend se guardan como clave + parámetros | Un idioma nuevo es un archivo; cambiar de idioma no recalcula nada | gettext/Babel: archivos `.mo` compilados y herramientas extra para un catálogo pequeño |
| Imagen | Pillow + **pillow-heif**, OpenCV | EXIF, HEIC de iPhone, DPI | imageio: no lee HEIC sin extras |
| Iluminación | Cierre morfológico en escala reducida, combinado (mínimo) con un cierre a resolución completa del tamaño del trazo | Aplana sombras suaves y conserva exactos los bordes de sombras duras y manchas, sin halos | CLAHE: amplifica la textura del papel |
| Ruido del papel | Desviación robusta (MAD) sin zonas planas + mapa local que excluye los trazos | El umbral se adapta a papel con textura y a zonas en sombra | Umbral global fijo: falla con papel texturado |
| Segmentación | **Histéresis** sobre oscuridad normalizada | Conserva trazos tenues unidos a trazos fuertes | Otsu global: falla con sombras; redes neuronales: pesadas y sin datos para entrenar |
| Grosor | Transformada de distancia sobre el esqueleto, a resolución completa en tramos de trazo | Se adapta a cada lápiz | Grosor fijo |
| Grano del grafito a alta resolución | Suavizado proporcional al grosor antes de segmentar + cierre morfológico solo alrededor de los contornos que ya encontró la vista previa | La vista previa y el resultado final coinciden; los bordes no se mueven | Reducir siempre la imagen: pierde precisión en escaneos buenos |
| Huecos del lápiz | Pareo de extremos del esqueleto (distancia, dirección y esquinas) + relleno convexo + reinterpolación Hermite o reconstrucción de esquina | El contorno cruza el hueco como lo haría el trazo | Cierre morfológico global: redondea las esquinas de las piezas |
| Regla de contacto | Etiquetado de regiones **sin tinta** y su jerarquía | Una sola operación da el borde de contacto de exteriores y agujeros | Seguir el borde del trazo y decidir el lado: frágil |
| Subpíxel | Cruce de media altura del perfil de oscuridad, desde la región hacia la tinta | Independiente del deslizador de sensibilidad | Borde binario: ±0.5 px |
| Curvas | Suavizado por longitud de arco en mm + esquinas a dos escalas + Bézier de Schneider | Esquinas vivas, tolerancia en mm | Potrace: trabaja sobre el borde pixelado y sus esquinas no son en mm |
| Offsets y holgura | **Shapely 2** (GEOS) | Uniones a inglete o redondeadas, validación | pyclipper: sin predicados para la jerarquía |
| Marcadores | **AprilTag 36h11** con el detector de OpenCV + refinamiento propio por rectas de borde | Sin dependencia extra; 587 códigos con distancia de Hamming 11 | pupil-apriltags (dependencia extra); ChArUco (exige tablero lleno, ocupa el centro) |
| Cuadro de referencia | Rectas del esqueleto (Hough) agrupadas en cuadros + perfiles transversales subpíxel en cada lado | Funciona con cuadros cruzados o atravesados por otra línea | Solo regiones interiores: fallaban con cuadros superpuestos (queda como respaldo) |
| Lente | Distorsión radial k1 (y k2) elegida por **BIC** | No agrega parámetros que los datos no justifican | Calibración de cámara completa: imposible con una foto |
| Incertidumbre | **Monte Carlo** con el residuo observado | Honesta incluso al extrapolar la perspectiva | Fórmulas lineales: subestiman fuera del cuadro |
| PDF | fpdf2 | Vectorial, mm exactos, ligero | reportlab: más pesado |
| DXF | **ezdxf** | Unidades, capas, bulges y splines bien soportados | Escritura manual: fácil equivocarse |

## 9. Arquitectura

1. `start.bat` instala lo necesario la primera vez, levanta el servidor y abre el navegador.
2. `server.py` (FastAPI) mantiene las sesiones en memoria; las imágenes no salen del PC.
3. `pipeline.py`: etapas con caché: normalización → segmentación → unión de huecos → topología →
   contorno de contacto → geometría en mm.
4. Mover un control recalcula solo desde su etapa, sobre una vista previa de ≈ 1300 px.
5. Al soltar el control se recalcula a resolución completa en segundo plano; exportar siempre usa la
   resolución completa.
6. `calib/`: niveles 0–4 en cascada; todos producen el mismo objeto (px → mm con homografía y distorsión,
   incertidumbre, avisos).
7. La geometría trabaja en mm con Shapely; el píxel solo existe hasta la calibración.
8. `static/`: un canvas por visor (foto y máscara) con la misma vista, más la lupa superpuesta.
9. `export.py` y `report.py` están desacoplados del pipeline; `straighten.py` gira las piezas justo antes de exportar.
10. `i18n.py`: los mensajes viajan como clave más parámetros y se traducen al serializar el estado, en el
    idioma de cada petición (`?lang=` o `Accept-Language`).
11. `synth.py` genera calcos sintéticos con verdad terreno; `tests/` valida cada etapa.

```
src/calco/
  imaging.py      carga, EXIF, HEIC, DPI
  normalize.py    fondo, oscuridad, normalización local
  segment.py      histéresis, grosor, unión de huecos
  topology.py     lazos, profundidad, regla de contacto, roles
  curves.py       subpíxel, reinterpolación de huecos, esquinas, Bézier, snap geométrico
  geometry.py     modos, holgura, sesgo, agujeros insertados
  straighten.py   enderezado automático al exportar
  calib/          core, markers (plantilla), template (PDF), paper (hoja), square (niveles 1-3, snap),
                  quadfind (cuadros por rectas), auto
  pipeline.py     sesión y caché
  export.py       SVG y DXF
  report.py       informe de verificación
  profile.py      perfil de sesgo del lápiz
  server.py       API local
  i18n.py         traducciones: t(), mensajes como clave + parámetros, idioma de cada petición
  locales/        un JSON por idioma (en.json, es.json)
  static/         interfaz
  synth.py        generador sintético (python -m calco.synth --output carpeta)
```

## 10. Pruebas

```
uv run pytest
```

92 pruebas, agrupadas por etapas: núcleo y exportación, plantilla y nivel 0, niveles 1
a 3 con snap, modos y holgura, la API, y los casos de fotos reales que fallaron en la versión 1.0
(`tests/test_real_cases.py`), más el enderezado al exportar (`tests/test_straighten.py`) y varios
objetos con trazos de intensidad distinta, grafito poroso a 600 dpi y contornos abiertos cerrados con un
clic (`tests/test_multiple_objects.py`, que usa también las fotos reales de `examples/reales/`). Cubren los objetivos de precisión: desviación ≤ 0.15 mm a
300 dpi y ≤ 0.3 mm en fotos con plantilla, error de escala < 0.5 %, el cuadro y los marcadores y el texto
nunca como piezas, dirección de la holgura en exteriores y agujeros, contornos abiertos siempre avisados,
tiempo de respuesta de los deslizadores, y las traducciones (`tests/test_i18n.py`: mismas claves y
parámetros en todos los idiomas, ningún texto sin marcar en la interfaz, ninguna clave usada que falte). El umbral de tiempo de la prueba es 300 ms para no fallar en
equipos lentos; los tiempos medidos están en la sección 7.

Para regenerar los ejemplos (con su verdad terreno en SVG): `uv run python -m calco.synth --output examples`.

## 11. Decisiones de diseño

- **Hoja de tamaño conocido después del cuadro dibujado.** Si hay un cuadro dibujado y no elegiste un
  tamaño de hoja, la cascada prefiere el cuadro: la hoja supone un tamaño de papel (Carta por defecto, la
  proporción aparente no lo distingue bien por la perspectiva) y el cuadro es una referencia física
  explícita. Al elegir el tamaño en el panel, la hoja se usa.
- **Perspectiva en los niveles 1 y 2**: se usa la homografía completa solo si es significativa respecto
  al ruido; si no, una afinidad (más estable). En el nivel 3 se aplica igual criterio y se informa la
  ortogonalidad tras rectificar.
- **Vista previa de ≈ 1300 px** en lugar de un tamaño fijo mayor, para cumplir los tiempos de respuesta.
- **Lupa**: siempre circular, de 230 px, ampliación 6×–10× (8× por defecto) sobre la imagen completa.
- **Verificación en OrcaSlicer, Fusion 360 y FreeCAD**: documentada pero no ejecutada (ver sección 6).
- **Nombres fijos en los archivos exportados**: los id de pieza, los nombres de capa y los metadatos del
  SVG/DXF están en inglés en todos los idiomas, para que un archivo no cambie con el idioma de la interfaz.

## 12. Agregar un idioma

Las traducciones viven en `src/calco/locales/`, un archivo JSON por idioma (`en.json`, `es.json`). Cada
archivo es un diccionario plano de claves con puntos (`ui.cal.heading`, `calib.square.not_found`…) a
textos con `{parámetros}`, más una entrada `_meta` con el nombre del idioma.

1. Copia `en.json` como `<código>.json` (`fr.json`, `pt.json`…).
2. Cambia `_meta.name` (nombre en inglés) y `_meta.native_name` (el que se ve en el selector) y traduce los
   valores. No toques las claves ni los `{parámetros}`. Las claves `.one` / `.other` son el singular (se
   usa cuando el número es 1) y el plural. Un idioma con más formas de plural (ruso, árabe…) necesitaría un
   cambio pequeño en `i18n.py` y `app.js`.
3. Reinicia la app y corre `uv run pytest -q tests/test_i18n.py`.

No hace falta cambiar código: el servidor lista los archivos de la carpeta (`GET /api/i18n`). Una clave que
falte se muestra en inglés. Los números conservan el punto decimal en todos los idiomas, para que se
puedan copiar a un programa CAD. El PDF de la plantilla usa fuentes Latin-1: si el idioma tiene otros
caracteres, el PDF sale en inglés.

## 13. Limitaciones conocidas

- **Pocas fotos reales probadas** (las de `examples/reales/` más las sintéticas). El grafito real (brillo, papel arrugado) puede
  requerir ajustar la sensibilidad. Si algo falla con tus fotos, el informe de verificación ayuda a ver
  por qué.
- **Tachaduras o sombras encima del trazo**: si una zona oscura tapa parte del contorno, ese tramo no
  existe en la foto y la pieza queda abierta (se avisa en rojo para unirla).
- **Brillo especular del grafito**: se atenúa con la normalización, pero un brillo fuerte puede abrir
  huecos. Escáner o luz difusa lo evitan.
- **Tiempo de respuesta**: holgura, suavizado y modo cumplen < 150 ms; sensibilidad y unión de huecos
  quedaron en 120–170 ms en el equipo de prueba (al límite del objetivo de 150 ms).
- **Escaneo a 200 dpi**: en 1 de 32 piezas un hueco del lápiz justo en una esquina cóncava dejó 0.42 mm
  de desviación local. A 300 dpi o más no se observó.
- **Huecos en esquinas**: se reconstruye la esquina si ambos lados son rectos; en curvas se interpola
  suave. Una esquina entre curvas dentro de un hueco puede salir redondeada.
- **Papel cuadriculado**: las celdas se reconocen y se descartan, pero si la cuadrícula es oscura corta
  los trazos. Usa *Ignorar tinta de color* (no sirve con bolígrafo azul) o papel liso.
- **Trazos que se tocan**: si el trazo de un agujero toca el exterior, la zona de contacto es ambigua y
  se avisa.
- **Distorsión de lente sin plantilla**: los niveles de cuadro, hoja y 2 puntos no la corrigen.
- **Filtros de "documento" o alto contraste** (apps de escáner del celular): convierten los trazos suaves
  en puntos sueltos o los borran. Lo borrado no se puede recuperar: la app lo cierra con una recta
  (ámbar). Escanea en escala de grises o color, sin filtro.
- **Escaneos muy grandes** (≈50 MP, 700+ dpi): el cálculo a resolución completa tarda decenas de segundos
  en un equipo modesto. 600 dpi bastan de sobra.
