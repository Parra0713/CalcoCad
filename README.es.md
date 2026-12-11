[English](README.md) · **Español**

# CalcoCad

Convierte el calco a lápiz de una pieza real en un **archivo SVG o DXF a escala 1:1 en milímetros**, listo
para OrcaSlicer, FreeCAD o Fusion 360.

Pon la pieza sobre una hoja, traza su contorno con un lápiz, retírala y toma una foto o un escaneo.
CalcoCad encuentra el contorno, lo pasa a milímetros y te entrega un archivo CAD para copiar la pieza o
para diseñar algo que encaje con ella: un repuesto, una tapa, un soporte, una carcasa.

Todo corre en tu propio computador. No hay cuentas, ni nube, ni subida de archivos.

<p align="center">
  <img src="docs/img/photo_template.jpg" width="46%" alt="Foto de celular inclinada de una hoja con la plantilla de marcadores y cuatro piezas calcadas, con los contornos detectados encima">
  <img src="docs/img/scan.jpg" width="52%" alt="Escaneo con cuatro piezas calcadas y sus agujeros, con los contornos detectados encima">
</p>
<p align="center"><sub>Contornos detectados en una foto con la plantilla de marcadores y en un escaneo (imágenes sintéticas de prueba). El ámbar marca donde el lápiz se levantó y la línea se reconstruyó.</sub></p>

La interfaz está en inglés y en español (selector en la barra superior), y agregar otro idioma solo
requiere un archivo traducido (ver [Agregar un idioma](#agregar-un-idioma)). El manual completo está en
[docs/MANUAL.es.md](docs/MANUAL.es.md) ([in English](docs/MANUAL.md)).

## Contenido

- [Qué hace](#qué-hace)
- [Requisitos](#requisitos)
- [Instalación](#instalación)
- [Guía paso a paso](#guía-paso-a-paso)
- [Importar los archivos en tu programa CAD](#importar-los-archivos-en-tu-programa-cad)
- [Precisión](#precisión)
- [Solución de problemas](#solución-de-problemas)
- [Estructura del proyecto y desarrollo](#estructura-del-proyecto-y-desarrollo)
- [Agregar un idioma](#agregar-un-idioma)
- [Licencia](#licencia)

## Qué hace

- **Usa el borde real de la pieza.** El borde de la pieza es el borde de la línea de lápiz que la tocó: el
  borde interior de la línea que la rodea por fuera, y el borde exterior del anillo cuando un agujero se
  traza por dentro.
- **Se calibra sola** con la referencia que encuentre en la imagen, de la más precisa a la menos precisa:
  una plantilla impresa con marcadores (corrige perspectiva y distorsión de lente), la resolución del
  escaneo, una hoja de tamaño conocido o un cuadro dibujado con regla. Si no está segura, te pide un clic,
  las 4 esquinas del cuadro o 2 puntos a una distancia conocida.
- **Repara el calco.** Cierra los huecos donde el lápiz se levantó, reconstruye las esquinas que la punta
  redondeó y marca en rojo cualquier contorno que siga abierto.
- **Admite varias piezas por hoja**, aunque unas se hayan calcado con más fuerza que otras. Ignora el
  cuadro de referencia, los marcadores y el texto escrito en la hoja.
- **Entrega geometría lista para fabricar**: réplica sólida, pared interior o exterior de espesor fijo,
  holgura para ensamble, compensación de cómo calca tu lápiz, agujeros por diámetro medido y ajuste
  opcional a rectas y arcos exactos.
- **Exporta** SVG (curvas Bézier o arcos, en mm) y DXF R2010 (polilíneas con arcos, o splines, en mm),
  con cada pieza enderezada, más un informe de verificación que incluye la incertidumbre de la escala.

## Requisitos

- Windows 11, Linux o macOS.
- Cerca de 1 GB libre en disco para Python y las librerías.
- Conexión a internet **solo la primera vez**, para descargar Python y las librerías.
- Un navegador moderno (Edge, Chrome, Firefox, Safari).
- Para calcar: papel, un lápiz bien afilado o un portaminas de 0.5 mm, y cinta. Un escáner de cama plana da
  los mejores resultados; la cámara del celular también sirve.

No necesitas instalar Python tú mismo. El lanzador instala [uv](https://docs.astral.sh/uv/), una
herramienta pequeña que descarga Python 3.12 y todas las librerías que la app necesita.

## Instalación

### Windows 11

1. **Descarga el proyecto.** Puedes:
   - hacer clic en el botón verde **Code** arriba en esta página, elegir **Download ZIP** y descomprimirlo,
     por ejemplo en `Documentos\CalcoCad`; o
   - si tienes Git: `git clone https://github.com/Parra0713/CalcoCad.git`
2. **Haz doble clic en `start.bat`** dentro de la carpeta.
   - La primera vez, una ventana negra instala uv, Python 3.12 y las librerías. Tarda unos minutos.
     Si Windows SmartScreen te avisa, elige *Más información → Ejecutar de todas formas*.
   - Al terminar, el navegador se abre en `http://127.0.0.1:8765/` con la app.
3. **Para cerrar la app**, cierra la ventana negra. La próxima vez, vuelve a hacer doble clic en
   `start.bat`; arranca en unos segundos.

Si `start.bat` no logra instalar uv (un antivirus o una política de la empresa pueden bloquearlo),
instálalo a mano desde una terminal y vuelve a ejecutar `start.bat`:

```
winget install --id=astral-sh.uv -e
```

El entorno de Python se guarda en `%LOCALAPPDATA%\CalcoCAD\venv`, fuera de la carpeta del proyecto. Así
OneDrive o un Escritorio sincronizado no intentan subir cientos de MB de librerías.

### Linux y macOS

```bash
git clone https://github.com/Parra0713/CalcoCad.git
cd CalcoCad
./start.sh
```

`start.sh` instala uv si falta, arranca la app y abre el navegador.

### Desde una terminal (cualquier sistema)

Si ya tienes uv:

```bash
uv run calco                        # arranca el servidor y abre el navegador
uv run calco --port 9000            # usar otro puerto
uv run calco --no-browser           # no abrir el navegador
```

Las opciones antiguas `--puerto` y `--sin-navegador` siguen funcionando. El servidor solo escucha en
`127.0.0.1`, así que nadie más en tu red puede conectarse.

## Guía paso a paso

### 1. Prepara la referencia

La app necesita algo de tamaño conocido en la misma hoja para saber cuántos milímetros mide un píxel.
Elige una:

| Referencia | Precisión | Cómo |
|---|---|---|
| **Plantilla con marcadores** (la mejor) | Corrige perspectiva y distorsión de lente | Imprime `templates/calco_template_letter.pdf` (Carta), `_a4.pdf` o `_a3.pdf`, o descárgala desde la app. Imprime al **100 %** (desactiva "Ajustar a la página") y verifica con calibre que la regla impresa mida 100.0 mm. Calca las piezas dentro del recuadro. |
| **Escáner** | Muy buena | Un escaneo de cama plana ya tiene una resolución conocida (dpi). No hace falta otra referencia. |
| **Cuadro dibujado** | Buena si la foto se toma de frente | Dibuja un cuadro con regla en la hoja, lejos de las piezas. 20 mm es el tamaño por defecto; sirve cualquier tamaño si luego escribes su medida. |
| **Hoja completa** | Regular | Fotografía la hoja entera sobre un fondo oscuro. La app usa el tamaño del papel (Carta, A4, A3 o personalizado). |

### 2. Calca la pieza

- Pega la hoja a la mesa con cinta y no dejes que la pieza se mueva mientras calcas.
- Sostén el lápiz **lo más vertical posible y con el mismo ángulo en todo el recorrido**, con la punta
  apoyada contra la pieza, por fuera.
- **Agujeros:** trázalos por dentro. Si el lápiz no cabe, marca el centro con una crucecita; después
  agregarás el agujero por su diámetro medido.
- Si levantas el lápiz, retoma en el mismo punto. Los huecos cortos se cierran solos y los largos se
  muestran en rojo para que los unas.
- Puedes calcar varias piezas en la misma hoja. Deja unos milímetros entre ellas.

### 3. Captura la imagen

- **Escáner:** escanea en escala de grises o color, de 300 a 600 dpi. No uses filtros de "documento" ni de
  alto contraste: convierten las líneas suaves de lápiz en puntos o las borran.
- **Celular:** fotografía desde arriba, de frente, con luz suave y pareja y sin la sombra del celular sobre
  la hoja. Deja dentro del cuadro la plantilla completa (o el cuadro y todas las piezas).

Formatos aceptados: JPG, PNG, TIFF, HEIC (iPhone) y WEBP.

### 4. Abre la imagen

Haz clic en **Abrir imagen** o arrastra el archivo a la ventana. Verás dos vistas lado a lado: la foto con
los contornos detectados y la **Máscara de trazos**, que muestra en blanco lo que la app considera lápiz.

Para moverte: rueda del mouse para hacer zoom, arrastrar para desplazarte, `F` para encuadrar la imagen,
`L` para la lupa (`+` y `−` cambian su aumento de 6× a 10×).

El selector de idioma está en la barra superior; cambiar de idioma no cierra la imagen abierta.

### 5. Revisa la calibración

El panel **Calibración** muestra qué referencia se usó, la escala en mm/px y la incertidumbre (± mm en
100 mm). La lista **Intentos automáticos** explica lo que la app probó.

Ajústala si hace falta:

- **Cuadro dibujado:** escribe su lado real en **Lado del cuadro (mm)**. La app supone 20 mm. Si tu cuadro
  mide 40 mm y dejas 20, todas las piezas salen a la mitad. Por defecto el lado se mide sobre el eje del
  trazo; si mediste otro borde con calibre, cambia **Medir el lado sobre** al borde interior o exterior.
- **Escaneo sin dpi en el archivo** (muchas apps de escáner y de mensajería lo quitan): abre **Escaneo y
  hoja**, escribe la resolución en **Resolución (dpi)** y haz clic en **Usar dpi**. Si escaneaste la hoja
  completa, el ancho de la imagen en píxeles dividido entre el ancho de la hoja en pulgadas da los dpi
  (Carta: 8.5 in, A4: 8.27 in).
- **Hoja completa:** elige el tamaño en **Hoja** y haz clic en **Usar la hoja**.
- **Se encontraron varios cuadros:** se dibujan en azul. Usa **Clic en cuadro** y haz clic sobre la línea
  del cuadro que quieres.
- **No se encontró nada:** usa **4 esquinas** (haz clic en las esquinas del cuadro; la lupa ayuda a
  ubicarlas) o **2 puntos** (haz clic en dos puntos y escribe la distancia real entre ellos).
- **Automática** vuelve a ejecutar la búsqueda automática.

Para comprobar la escala, usa la herramienta **Medir** (tecla `M`): haz clic en dos puntos y compara la
distancia con tu calibre.

### 6. Revisa las piezas detectadas

La lista **Piezas** muestra cada contorno cerrado que se encontró. Colores sobre la foto:

| Color | Significado |
|---|---|
| Verde azulado | pieza exportada |
| Línea fina blanca u oscura | borde de contacto, antes de aplicar la holgura (se activa con **Contorno de contacto**) |
| Ámbar | tramo reconstruido (donde el lápiz se levantó) |
| Azul | referencia de calibración |
| Magenta | unión agregada por ti o por la app |
| Rojo | contorno abierto que todavía hay que unir |

Lo que puedes hacer:

- **Cambiar qué es un contorno.** Con la herramienta **Mover**, haz clic en un contorno y elige **Pieza**,
  **Agujero**, **No es pieza** o **Automático**. También se puede cambiar desde la lista.
- **Una pieza no apareció** porque su contorno está abierto: haz clic dentro de la pieza calcada y elige
  **Pieza**. La app une los extremos sueltos de alrededor, del hueco más corto al más largo, hasta
  cerrarlo. Las uniones se ven en ámbar, y **Quitar uniones manuales** las deshace.
- **Unir un hueco tú mismo:** usa **Unir** (tecla `U`) y haz clic en los dos extremos de la línea abierta.
  Los contornos abiertos de la lista también tienen un botón para unir.
- **Se detecta de más o de menos:** en **Detección del trazo**, sube la **Sensibilidad** para un lápiz
  suave, o bájala si la textura del papel aparece como lápiz. **Unir huecos de hasta … veces el grosor**
  controla qué tan largo puede ser un hueco para cerrarse solo. **Pieza mínima (mm)** oculta las marcas
  pequeñas. **Ignorar tinta de color** ayuda en papel cuadriculado con líneas de color.

### 7. Agrega agujeros por medida (opcional)

Para agujeros demasiado pequeños para calcarlos, o para lograr un diámetro exacto: en **Agujeros por
medida**, escribe el diámetro o el ancho en mm y luego:

- **Círculo**: haz clic en el centro del agujero. Se ajusta a la crucecita que dibujaste.
- **Ranura**: haz clic en los dos centros de la ranura.

### 8. Define la geometría

En el panel **Geometría**:

| Modo | Exporta | Úsalo para |
|---|---|---|
| **Réplica** (por defecto) | Contorno de contacto y agujeros, como sólido | Reproducir la pieza |
| **Pared interior** | Una pared de espesor `t` hacia adentro, conserva las medidas exteriores | Copias huecas, carcasas |
| **Pared exterior** | Una pared de espesor `t` hacia afuera, conserva las medidas interiores | Soportes, fundas, encajes |
| **Trazo literal** | La propia línea de lápiz como línea | Depurar, calcos poco comunes |

- **Holgura**: positiva significa más juego en el ensamble. En modo réplica un valor positivo achica el
  contorno y agranda los agujeros; uno negativo da un ajuste a presión. Valores por defecto: 0.00 mm en
  réplica y +0.15 mm en pared exterior, un buen punto de partida para impresión FDM con boquilla de 0.4 mm.
- **Suavizado**: quita el temblor pequeño del lápiz. Las esquinas siguen vivas.
- **Rectas, arcos y círculos exactos**: reemplaza los tramos casi rectos o circulares por exactos, dentro
  de la **Tolerancia**. Antes de activarlo, el panel muestra cuántos tramos califican y su desviación
  máxima.
- **Esquinas al desplazar**: afiladas o redondeadas, para los desplazamientos de pared y holgura.

### 9. Compensa tu lápiz (opcional, recomendado)

Cada persona calca un poco más grande o más pequeño que la pieza real. Para medirlo una vez:

1. Calca una moneda o un bloque de medida conocida y abre la imagen.
2. En **Sesgo del lápiz**, haz clic en **Medir con un objeto conocido**, haz clic dentro de su calco, elige
   círculo o rectángulo y escribe la medida real (por ejemplo `23.3` o `20 × 20`).
3. La app guarda el sesgo y lo aplica desde entonces mientras **Compensar** esté marcado. **Reiniciar** lo
   borra.

El perfil se guarda en `%APPDATA%\CalcoCAD\pencil_profile.json` en Windows (el `perfil_lapiz.json` de
versiones anteriores se sigue leyendo).

### 10. Exporta

Arriba a la derecha:

- Elige el giro: **Enderezar al exportar** (por defecto), **Enderezar, lado largo horizontal** o
  **Exportar sin girar**. Enderezar es un giro rígido, así que ninguna medida cambia.
- Para DXF, elige **DXF con polilíneas** (por defecto) o **DXF con splines**.
- Haz clic en **Exportar SVG**, **Exportar DXF** o **Informe** (un ZIP con el SVG, el DXF, una imagen de
  verificación y un informe en texto y JSON con la escala, su incertidumbre y los detalles de cada pieza).
  El informe sale en el idioma de la interfaz; los nombres de las piezas (`part_1`…) y de las capas en el
  SVG/DXF son iguales en todos los idiomas.

Si solo quieres algunas piezas, selecciónalas en la lista antes de exportar.

## Importar los archivos en tu programa CAD

| Programa | Formato | Cómo |
|---|---|---|
| **Fusion 360** | DXF | *Insert → Insert DXF* y elige **mm** como unidad. Si dejas la unidad sin definir, Fusion usa cm. Evita el SVG en Fusion: supone 96 dpi. |
| **FreeCAD** | DXF | *File → Import*, luego *Draft → Draft to Sketch* y *Pad* en Part Design. |
| **OrcaSlicer** | SVG | Agrega el SVG como pieza (o como volumen negativo) y extrúyelo. |
| Inkscape, cortadoras láser | SVG | Ábrelo. El ancho, el alto y el viewBox están en mm. |

Para probar tu programa, importa `examples/import_test/square_50mm_hole_10mm.dxf` (o `.svg`): es un
cuadrado de 50 mm con un agujero de 10 mm. Mídelo después de importarlo.

## Precisión

Medida sobre imágenes sintéticas donde se conoce la forma verdadera:

| Captura | Desviación máxima del contorno |
|---|---|
| Escaneo a 300 dpi | cerca de 0.10 mm |
| Escaneo a 600 dpi | cerca de 0.04 mm |
| Foto de celular con la plantilla de marcadores | cerca de 0.08 mm |

| Referencia de escala | Error de escala |
|---|---|
| Escaneo con dpi | menos de 0.1 % |
| Foto de celular con marcadores (inclinada, con distorsión de lente) | menos de 0.03 % |
| Foto de celular con un cuadro de 20 mm, de frente | cerca de 0.2 % |
| Foto de celular con un cuadro de 20 mm, inclinada | 0.25 a 1 % |

El calco en sí agrega error, normalmente de 0.2 a 0.5 mm, por el ángulo del lápiz, el desgaste de la punta
y el papel que se mueve. El perfil de sesgo del lápiz quita la parte sistemática. Un lápiz sigue la silueta
más ancha de la pieza, así que los chaflanes y los bordes redondeados salen con su medida más ancha, y las
ranuras más angostas que la punta del lápiz (cerca de 0.5 mm) no se pueden calcar.

## Solución de problemas

| Problema | Qué hacer |
|---|---|
| Falta una pieza | Haz clic dentro de ella y elige **Pieza**. Si sigue faltando, sube la **Sensibilidad** o une los extremos rojos con **Unir**. |
| Las piezas salen de un tamaño equivocado | Revisa la calibración: el lado real del cuadro en **Lado del cuadro**, o los dpi del escaneo. Mide una distancia conocida con **Medir**. |
| La textura del papel o las sombras se detectan como lápiz | Baja la **Sensibilidad**, sube la **Pieza mínima** o usa una luz más suave. Un escáner lo evita. |
| Tramos ámbar largos en una línea limpia | La línea es demasiado suave en la imagen. Escanea sin filtros o calca un poco más fuerte. |
| Un agujero aparece como una pieza aparte | El contorno exterior está abierto. Ciérralo y el agujero vuelve a ser agujero. |
| El cuadro de calibración aparece como pieza | Vuelve a ejecutar **Automática** o usa **Clic en cuadro** sobre su línea. |
| Los escaneos muy grandes (cerca de 50 MP) van lentos | El procesamiento a resolución completa tarda decenas de segundos en un PC modesto. 600 dpi es más que suficiente. |
| `start.bat` se cierra con un error | Instala uv con `winget install --id=astral-sh.uv -e` y vuelve a intentarlo. Lee el mensaje de la ventana negra antes de cerrarla. |

Hay más detalles de cada opción, de las decisiones de diseño y de las limitaciones conocidas en el
[manual](docs/MANUAL.es.md).

## Estructura del proyecto y desarrollo

```
src/calco/          la aplicación: procesamiento de imagen, calibración, geometría, exportación, servidor local
src/calco/static/   interfaz web (HTML + canvas + JavaScript sin dependencias ni compilación)
src/calco/locales/  traducciones de la interfaz, un archivo JSON por idioma
tests/              pruebas con escenas sintéticas (verdad terreno conocida) y fotos reales
examples/           imágenes de ejemplo, salidas de ejemplo y el archivo de prueba de importación
templates/          plantillas de calibración en PDF (Carta, A4, A3)
docs/               manual e imágenes
```

Entorno de desarrollo:

```bash
uv sync                                          # instala las dependencias (Python 3.12)
uv run pytest -q                                 # 92 pruebas, de 3 a 4 minutos
uv run python -m calco.synth --output examples   # regenera los ejemplos sintéticos
```

Librerías principales: FastAPI, OpenCV, NumPy, SciPy, scikit-image, Shapely, ezdxf, Pillow y fpdf2. El
código y los comentarios están en inglés. [CLAUDE.md](CLAUDE.md) tiene notas para trabajar en el código
(arquitectura, invariantes, claves de caché y errores ya corregidos), y [CHANGELOG.md](CHANGELOG.md) lista
los cambios de cada versión.

## Agregar un idioma

1. Copia `src/calco/locales/en.json` como `src/calco/locales/<código>.json`, donde `<código>` es el código
   del idioma (`fr`, `pt`, `de`…).
2. Cambia `_meta.name` (el nombre del idioma en inglés) y `_meta.native_name` (su nombre propio, el que se
   ve en el selector), y traduce cada valor. Deja los `{parámetros}` como están. Las claves que terminan en
   `.one` / `.other` son el singular y el plural.
3. Reinicia la app: el idioma aparece en el selector. Corre `uv run pytest -q tests/test_i18n.py` para
   comprobar que el archivo tiene las mismas claves y parámetros que el inglés.

No hace falta cambiar código. Una clave que falte se muestra en inglés. El PDF de la plantilla usa fuentes
limitadas a Latin-1, así que un idioma con otros caracteres recibe el texto del PDF en inglés.

## Licencia

[MIT](LICENSE).
