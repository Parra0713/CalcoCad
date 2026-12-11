# CalcoCad

Turn a pencil tracing of a real part into a **1:1 SVG or DXF file in millimetres**, ready for
OrcaSlicer, FreeCAD or Fusion 360.

Put the part on a sheet of paper, draw around it with a pencil, lift it off and take a photo or a scan.
CalcoCad finds the outline, converts it to millimetres and gives you a CAD file you can use to copy the
part or to design something that fits it: a spare part, a cap, a bracket, a case.

Everything runs on your own computer. There is no account, no cloud and no upload.

<p align="center">
  <img src="docs/img/foto_plantilla.jpg" width="46%" alt="Tilted phone photo of a sheet with the marker template and four traced parts, with the detected outlines drawn on top">
  <img src="docs/img/escaneo.jpg" width="52%" alt="Scan with four traced parts and their holes, with the detected outlines drawn on top">
</p>
<p align="center"><sub>Outlines detected on a photo with the marker template and on a scan (synthetic test images). Amber marks the spots where the pencil was lifted and the line was rebuilt.</sub></p>

> **Language note.** The app interface and the full manual ([docs/MANUAL.md](docs/MANUAL.md)) are in
> Spanish. This guide gives every button name as it appears on screen, followed by its English meaning.

## Contents

- [What it does](#what-it-does)
- [Requirements](#requirements)
- [Installation](#installation)
- [Step-by-step guide](#step-by-step-guide)
- [Importing the files into your CAD program](#importing-the-files-into-your-cad-program)
- [Accuracy](#accuracy)
- [Troubleshooting](#troubleshooting)
- [Project layout and development](#project-layout-and-development)
- [License](#license)

## What it does

- **Uses the real edge of the part.** The edge of the part is the edge of the pencil line that touched
  it: the inner edge of the line around the outside, and the outer edge of the ring when a hole is traced
  from the inside.
- **Calibrates itself** with whatever reference it finds in the image, from the most accurate to the
  least: a printed template with markers (corrects perspective and lens distortion), the scan resolution,
  a sheet of known size, or a square drawn with a ruler. If it is unsure, it asks you for a click, the
  4 corners of the square, or 2 points at a known distance.
- **Repairs the tracing.** It closes the gaps where the pencil was lifted, rebuilds corners that the pencil
  tip rounded off, and marks in red any outline that is still open.
- **Handles several parts per sheet**, even when some were traced harder than others. It ignores the
  reference square, the markers and any text written on the sheet.
- **Produces geometry ready to make**: solid copy, inner or outer wall of fixed thickness, clearance for
  assembly, compensation for how your pencil traces, holes by measured diameter, and optional fitting to
  exact lines and arcs.
- **Exports** SVG (Bézier curves or arcs, in mm) and DXF R2010 (polylines with arcs, or splines, in mm),
  with every part rotated straight, plus a check report that includes the scale uncertainty.

## Requirements

- Windows 11, Linux or macOS.
- About 1 GB of free disk space for Python and the libraries.
- An internet connection **the first time only**, to download Python and the libraries.
- A modern browser (Edge, Chrome, Firefox, Safari).
- To trace: paper, a sharp pencil or a 0.5 mm mechanical pencil, and tape. A flatbed scanner gives the best
  results; a phone camera also works.

You do not need to install Python yourself. The launcher installs [uv](https://docs.astral.sh/uv/), a
small tool that downloads Python 3.12 and every library the app needs.

## Installation

### Windows 11

1. **Download the project.** Either:
   - click the green **Code** button at the top of this page, choose **Download ZIP** and extract it, for
     example to `Documents\CalcoCad`; or
   - if you have Git: `git clone https://github.com/Parra0713/CalcoCad.git`
2. **Double-click `iniciar.bat`** inside the folder.
   - The first time, a black window installs uv, Python 3.12 and the libraries. This takes a few minutes.
     If Windows SmartScreen warns you, choose *More info → Run anyway*.
   - When it is done, your browser opens at `http://127.0.0.1:8765/` with the app.
3. **To close the app**, close the black window. Next time, double-click `iniciar.bat` again; it starts in a
   few seconds.

If `iniciar.bat` cannot install uv (an antivirus or a company policy can block it), install uv by hand
from a terminal and then run `iniciar.bat` again:

```
winget install --id=astral-sh.uv -e
```

The Python environment is stored in `%LOCALAPPDATA%\CalcoCAD\venv`, outside the project folder. That way
OneDrive or a synced Desktop does not try to upload hundreds of MB of libraries.

### Linux and macOS

```bash
git clone https://github.com/Parra0713/CalcoCad.git
cd CalcoCad
./iniciar.sh
```

`iniciar.sh` installs uv if it is missing, then starts the app and opens the browser.

### Running from a terminal (any system)

If you already have uv:

```bash
uv run calco                          # starts the server and opens the browser
uv run calco --puerto 9000            # use another port
uv run calco --sin-navegador          # do not open the browser
```

The server only listens on `127.0.0.1`, so nobody else on your network can connect to it.

## Step-by-step guide

### 1. Prepare the reference

The app needs something of known size on the same sheet to know how many millimetres a pixel is.
Pick one:

| Reference | Accuracy | How |
|---|---|---|
| **Marker template** (best) | Corrects perspective and lens distortion | Print `plantillas/plantilla_calco_carta.pdf` (Letter), `_a4.pdf` or `_a3.pdf`, or download it from the app. Print at **100 %** (turn off "Fit to page") and check with a caliper that the printed ruler measures 100.0 mm. Trace your parts inside the frame. |
| **Scanner** | Very good | A flatbed scan already has a known resolution (dpi). No extra reference needed. |
| **Drawn square** | Good if the photo is taken straight on | Draw a square with a ruler on the sheet, away from the parts. 20 mm is the default size; any size works if you type it in later. |
| **Whole sheet** | Fair | Photograph the entire sheet on a dark background. The app uses the paper size (Letter, A4, A3 or custom). |

### 2. Trace the part

- Tape the sheet to the table and do not let the part move while you trace.
- Hold the pencil **as upright as you can and at the same angle all the way round**, with the tip pressed
  against the part, on the outside.
- **Holes:** trace them from the inside. If the pencil does not fit, mark the centre with a small cross;
  later you will add the hole by its measured diameter.
- If you lift the pencil, start again at the same spot. Short gaps are closed automatically and long ones
  are shown in red so you can join them.
- You can trace several parts on the same sheet. Leave a few millimetres between them.

### 3. Capture the image

- **Scanner:** scan in grayscale or colour, at 300 to 600 dpi. Do not use "document" or high-contrast
  filters: they turn light pencil lines into dots or erase them.
- **Phone:** shoot straight down, with soft, even light and without the phone's shadow on the sheet. Keep
  the whole template (or the square and all the parts) in the frame.

Accepted formats: JPG, PNG, TIFF, HEIC (iPhone) and WEBP.

### 4. Open the image

Click **Abrir imagen** (*Open image*) or drag the file onto the window. You will see two views side by
side: the photo with the detected outlines, and the **Máscara de trazos** (*stroke mask*), which shows in
white what the app considers pencil.

Moving around: mouse wheel to zoom, drag to pan, `F` to fit the image, `L` for the magnifier (`+` and `−`
change its zoom from 6× to 10×).

### 5. Check the calibration

The **Calibración** (*Calibration*) panel shows which reference was used, the scale in mm/px and the
uncertainty (± mm over 100 mm). The **Intentos automáticos** (*automatic attempts*) list explains what the
app tried.

Adjust it if needed:

- **Drawn square:** type its real side in **Lado del cuadro (mm)** (*square side*). The app assumes 20 mm.
  If your square is 40 mm and you leave 20, every part comes out at half size. By default the side is
  measured along the centre line of the pencil stroke; if you measured another edge with a caliper,
  change **Medir el lado sobre** (*measure the side on*) to the inner or outer edge.
- **Scan without dpi in the file** (many scanner apps and messaging apps remove it): open **Escaneo y hoja**
  (*scan and sheet*), type the resolution in **Resolución (dpi)** and click **Usar dpi** (*use dpi*). If you
  scanned the whole sheet, the image width in pixels divided by the sheet width in inches gives the dpi
  (Letter: 8.5 in, A4: 8.27 in).
- **Whole sheet:** choose the size in **Hoja** (*sheet*) and click **Usar la hoja** (*use the sheet*).
- **Several squares found:** they are drawn in blue. Use **Clic en cuadro** (*click on square*) and click on
  the line of the square you want.
- **Nothing was found:** use **4 esquinas** (*4 corners*: click the corners of the square, the magnifier
  helps you place them) or **2 puntos** (*2 points*: click two points and type the real distance between
  them).
- **Automática** (*automatic*) runs the automatic search again.

To check the scale, use the **Medir** (*measure*, key `M`) tool: click two points and compare the distance
with your caliper.

### 6. Review the detected parts

The **Piezas** (*parts*) list shows every closed outline found. Colours on the photo:

| Colour | Meaning |
|---|---|
| Teal | exported part |
| Thin white or dark line | contact edge, before clearance is applied (toggle with **Contorno de contacto**) |
| Amber | rebuilt section (where the pencil was lifted) |
| Blue | calibration reference |
| Magenta | join added by you or by the app |
| Red | open outline that still needs joining |

What you can do:

- **Change what an outline is.** With the **Mover** (*move*) tool, click an outline and choose **Pieza**
  (*part*), **Agujero** (*hole*), **No es pieza** (*not a part*) or **Automático** (*automatic*). You can also
  change it from the list.
- **A part did not appear** because its outline is open: click inside the traced part and choose **Pieza**.
  The app joins the loose ends around it, from the shortest gap to the longest, until it is closed. The
  joins show in amber, and **Quitar uniones manuales** (*remove manual joins*) undoes them.
- **Join a single gap yourself:** use **Unir** (*join*, key `U`) and click the two ends of the open line.
  Open outlines in the list also have a join button.
- **Too much or too little is detected:** in **Detección del trazo** (*stroke detection*), raise the
  **Sensibilidad** (*sensitivity*) for light pencil, or lower it if paper texture shows up as pencil.
  **Unir huecos de hasta … veces el grosor** (*join gaps up to … times the stroke width*) controls how long
  a gap can be and still be closed automatically. **Pieza mínima (mm)** (*minimum part size*) hides small
  marks. **Ignorar tinta de color** (*ignore coloured ink*) helps on squared paper with coloured lines.

### 7. Add holes by size (optional)

For holes too small to trace, or to get an exact diameter: in **Agujeros por medida** (*holes by size*),
type the diameter or width in mm, then:

- **Círculo** (*circle*): click the centre of the hole. It snaps to the small cross you drew.
- **Ranura** (*slot*): click the two centres of the slot.

### 8. Set the geometry

In the **Geometría** (*geometry*) panel:

| Mode | Exports | Use it for |
|---|---|---|
| **Réplica** (*copy*, default) | Contact outline and holes, as a solid | Reproducing the part |
| **Pared interior** (*inner wall*) | A wall of thickness `t` inwards, keeps the outside dimensions | Hollow copies, shells |
| **Pared exterior** (*outer wall*) | A wall of thickness `t` outwards, keeps the inside dimensions | Holders, sleeves, sockets |
| **Trazo literal** (*literal stroke*) | The pencil line itself as a line | Debugging, non-standard tracings |

- **Holgura** (*clearance*): positive means more play in the assembly. In copy mode a positive value
  shrinks the outline and enlarges the holes; a negative value gives a press fit. Defaults: 0.00 mm in
  copy mode and +0.15 mm in outer-wall mode, a good start for FDM printing with a 0.4 mm nozzle.
- **Suavizado** (*smoothing*): removes the pencil's small wobble. Corners stay sharp.
- **Rectas, arcos y círculos exactos** (*exact lines, arcs and circles*): replaces nearly straight or
  circular sections with exact ones, within the **Tolerancia** (*tolerance*). Before you turn it on, the
  panel shows how many sections qualify and their maximum deviation.
- **Esquinas al desplazar** (*corners when offsetting*): sharp or rounded, for wall and clearance offsets.

### 9. Compensate your pencil (optional, recommended)

Every person traces a little bigger or smaller than the real part. To measure it once:

1. Trace a coin or a block whose size you know, and open the image.
2. In **Sesgo del lápiz** (*pencil bias*), click **Medir con un objeto conocido** (*measure with a known
   object*), click inside its tracing, choose circle or rectangle and type the real size (for example
   `23.3` or `20 × 20`).
3. The app saves the bias and applies it from then on when **Compensar** (*compensate*) is ticked.
   **Reiniciar** (*reset*) deletes it.

The profile is saved in `%APPDATA%\CalcoCAD\perfil_lapiz.json` on Windows.

### 10. Export

At the top right:

- Choose the rotation: **Enderezar al exportar** (*straighten on export*, default), **Enderezar, lado largo
  horizontal** (*straighten with the long side horizontal*) or **Exportar sin girar** (*export without
  rotating*). Straightening is a rigid rotation, so no dimension changes.
- For DXF, choose **DXF con polilíneas** (*polylines*, default) or **DXF con splines**.
- Click **Exportar SVG**, **Exportar DXF** or **Informe** (*report*: a ZIP with the SVG, the DXF, a check
  image and a text and JSON report with the scale, its uncertainty and the details of each part).

If you only want some parts, select them in the list before exporting.

## Importing the files into your CAD program

| Program | Format | How |
|---|---|---|
| **Fusion 360** | DXF | *Insert → Insert DXF* and choose **mm** as the unit. If you leave the unit unset, Fusion uses cm. Avoid SVG in Fusion: it assumes 96 dpi. |
| **FreeCAD** | DXF | *File → Import*, then *Draft → Draft to Sketch* and *Pad* in Part Design. |
| **OrcaSlicer** | SVG | Add the SVG as a part (or as a negative volume) and extrude it. |
| Inkscape, laser cutters | SVG | Open it. Width, height and viewBox are in mm. |

To test your program, import `ejemplos/prueba_importacion/cuadrado_50mm_agujero_10mm.dxf` (or `.svg`):
it is a 50 mm square with a 10 mm hole. Measure it after importing.

## Accuracy

Measured on synthetic images where the true shape is known:

| Capture | Maximum outline deviation |
|---|---|
| 300 dpi scan | about 0.10 mm |
| 600 dpi scan | about 0.04 mm |
| Phone photo with the marker template | about 0.08 mm |

| Scale reference | Scale error |
|---|---|
| Scan with dpi | under 0.1 % |
| Phone photo with markers (tilted, with lens distortion) | under 0.03 % |
| Phone photo with a 20 mm square, straight on | about 0.2 % |
| Phone photo with a 20 mm square, tilted | 0.25 to 1 % |

The tracing itself adds error, usually 0.2 to 0.5 mm, from the pencil angle, tip wear and the paper
moving. The pencil bias profile removes the systematic part. A pencil follows the widest silhouette of the
part, so chamfers and rounded edges come out at their widest size, and slots narrower than the pencil tip
(about 0.5 mm) cannot be traced.

## Troubleshooting

| Problem | What to do |
|---|---|
| A part is missing | Click inside it and choose **Pieza**. If it is still missing, raise **Sensibilidad** or join the red ends with **Unir**. |
| Parts come out at the wrong size | Check the calibration: the real side of the square in **Lado del cuadro**, or the dpi of the scan. Measure a known distance with **Medir**. |
| Paper texture or shadows are detected as pencil | Lower **Sensibilidad**, raise **Pieza mínima**, or use softer light. A scanner avoids this. |
| Long amber sections on a clean line | The line is too faint in the image. Scan without filters, or trace a bit harder. |
| A hole shows up as a separate part | The outside outline is open. Close it and the hole becomes a hole again. |
| The calibration square is listed as a part | Run **Automática** again, or use **Clic en cuadro** on its line. |
| Very large scans (around 50 MP) are slow | Full-resolution processing takes tens of seconds on a modest PC. 600 dpi is more than enough. |
| `iniciar.bat` closes with an error | Install uv with `winget install --id=astral-sh.uv -e` and try again. Read the message in the black window before closing it. |

More details on every option, the design decisions and the known limitations are in the Spanish
[manual](docs/MANUAL.md).

## Project layout and development

```
src/calco/          the application: image pipeline, calibration, geometry, export, local server
src/calco/static/   web interface (HTML + canvas + plain JavaScript, no build step)
tests/              tests with synthetic scenes (known ground truth) and real photos
ejemplos/           sample images, sample outputs and the import test file
plantillas/         calibration templates in PDF (Letter, A4, A3)
docs/               manual and images
```

Development setup:

```bash
uv sync                                          # install dependencies (Python 3.12)
uv run pytest -q                                 # 78 tests, about 2 to 3 minutes
uv run python -m calco.synth --salida ejemplos   # regenerate the synthetic samples
```

Main libraries: FastAPI, OpenCV, NumPy, SciPy, scikit-image, Shapely, ezdxf, Pillow and fpdf2. The code,
comments and interface are in Spanish. [CLAUDE.md](CLAUDE.md) has notes for working on the code
(architecture, invariants, cache keys and bugs already fixed), and [CHANGELOG.md](CHANGELOG.md) lists the
changes in each version.

## License

[MIT](LICENSE).
