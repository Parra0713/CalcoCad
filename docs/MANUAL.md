**English** · [Español](MANUAL.es.md)

# CalcoCad manual

Full guide: installation, use, calibration, geometry, formats, accuracy and architecture. The
[README](../README.md) has a shorter installation and usage guide.

## 1. Installing and starting on Windows 11

1. Download the project (`git clone https://github.com/Parra0713/CalcoCad.git` or *Code → Download ZIP*
   on GitHub) and put it in any folder, for example `Documents\CalcoCad`.
2. Double-click **`start.bat`**.
   - The first time it installs [uv](https://docs.astral.sh/uv/) (a Python manager that needs nothing
     beforehand), downloads Python 3.12 and the libraries. It takes a few minutes and needs internet
     **only that time**.
   - Then it opens the browser at `http://127.0.0.1:8765/`. Close the black window to quit.
3. If `start.bat` cannot install uv (antivirus, company policy), install it by hand and go back to
   step 2:
   ```
   winget install --id=astral-sh.uv -e
   ```

The Python environment is stored in `%LOCALAPPDATA%\CalcoCAD\venv`, outside the project folder, so
OneDrive (or a synced Desktop) does not try to upload hundreds of MB of libraries. If you had an older
version, you can delete the `.venv` folder left inside the project.

From a terminal, in the project folder, `uv run calco` also works (options: `--port 9000`,
`--no-browser`; the old names `--puerto` and `--sin-navegador` still work). On Linux or macOS:
`./start.sh`.

The server only listens on `127.0.0.1`: nobody on your network can connect to it.

## 2. Use in five steps

1. **Open image**: drag in the photo or the scan (JPG, PNG, TIFF, iPhone HEIC, WEBP).
2. **Calibration**: the app tries on its own, from the most accurate reference to the least, and shows
   which one it used, the scale in mm/px and the uncertainty (±mm over 100 mm). If nothing works, it
   asks you for a click.
3. **Check the parts** in the two views (photo with vectors and stroke mask). In the list you can change
   each loop to part / hole / not a part. Open strokes show in red with a **Join** button. Amber
   sections are pencil gaps that were rebuilt. If a part does not appear because its outline is open,
   click inside it and choose **Part**: the app closes it on its own.
4. **Geometry**: mode (copy, walls, literal stroke), clearance, smoothing, snapping to lines and arcs,
   holes by size.
5. **Export SVG / DXF** or the **Report** (a ZIP with SVG, DXF, a check image and a text and JSON
   report). You can export only the parts ticked in the list. Parts come out straightened (section 5).

Shortcuts: wheel = zoom, drag = pan, `L` magnifier (`+`/`−` change it between 6× and 10×), `F` fit,
`M` measure, `U` join, `Esc` cancel, `Ctrl+Z` undoes the last corner.

**Language**: the interface is in English and Spanish; the selector is in the top bar. Switching language
recomputes nothing and keeps the open image. The choice is remembered in the browser; the first time,
the browser's language is used, or English if there is no translation for it. The report follows the
interface language. Part names (`part_1`…) and SVG/DXF layer names are the same in every language, so an
exported file does not depend on who exported it.

## 3. How to trace

- Tape the sheet down and do not move the part while you trace.
- Hold the pencil **as upright as possible and always at the same angle**, with a sharp tip or a 0.5 mm
  mechanical pencil. The tip stays against the edge of the part, on the outside.
- **Holes**: trace them from the inside. If the pencil does not fit, mark the centre with a small cross;
  later, with the *Circle* (or *Slot*) tool, click the cross and type the diameter measured with a
  caliper.
- **Reference on the same sheet**: the marker template (best) or a 20 mm square drawn with a ruler, away
  from the parts and not touching them.
- **Photo**: straight on, with diffuse light and without the phone's shadow. A flatbed scan is the most
  accurate.
- If you lift the pencil, start again at the same spot. Short gaps are joined automatically; long ones
  are marked.

## 4. Calibration

| Level | Reference | When | What it corrects |
|---|---|---|---|
| 0 | **Marker template** (PDF from the app: Letter, A4, A3) | Whenever you can | Perspective of the whole sheet and lens distortion |
| 0 | **Scan dpi** | Scans with the resolution in their metadata | Scale (asks for confirmation) |
| 0 | **Sheet of known size** | Photo of the whole sheet on a dark background | Perspective of the sheet (not the lens) |
| 1 | **Automatic square** (20 mm by default) | A square drawn with a ruler on the sheet | Scale; perspective only if it is statistically significant |
| 2 | **Click on square** | The automatic search was unsure | Same as level 1 |
| 3 | **4 corners** with the magnifier and subpixel snapping | The square is not detected | Scale and perspective of the square |
| 4 | **2 points** and their real distance | No square | Scale only |

- **Template**: it is in the `templates/` folder and can also be downloaded from the app. Print it at
  **100 %** (turn off "Fit to page") and check with a caliper that the printed ruler measures 100.0 mm.
  The app tells which template it is from the marker ids.
- **Square**: by default the side is measured along the **stroke centre line**, which cancels out the
  pencil width. If you measured another edge with a caliper, choose "the inner edge" or "the outer edge".
- **The square side must be the real one.** The app assumes 20 mm; if you drew a 40 mm square and do not
  change the *Square side* field, every part comes out at half size. The app has no way to know on its
  own.
- **Scans without dpi in the file** (many scanner apps and WhatsApp remove it): type the scan resolution
  and use *Use dpi*. If you scanned the whole sheet, the width in pixels divided by the sheet width in
  inches gives the dpi (Letter: 8.5 in, A4: 8.27 in).
- **Several squares, or crossed squares**: the square is searched by its four straight lines, so it is
  found even when another square or a line crosses it. If more than one square is plausible, the app does
  not choose: it marks them in blue, says how much their sides differ and asks you to click the stroke of
  the one that measures 20 mm. The loops formed by crossed squares are not listed as parts.
- **Cross-check**: if there is a drawn square besides the template or the scan, the app measures it and
  shows the result (for example, 20.03 mm for a 20 mm square).
- **Measure** (`M`): two clicks on the photo and the distance appears in mm with its uncertainty, to
  compare with your caliper.
- **A small square fixes the scale well, but the perspective far from it poorly.** The app estimates
  with Monte Carlo how noisy the perspective computed from the square is, and chooses between correcting
  it (homography) or ignoring it (affine) with a threshold tuned on synthetic photos of known tilt. If
  the photo is tilted and the parts are far from the square, it warns you; the reported uncertainty
  includes the perspective that the noise does not let it resolve.

## 5. Geometry and clearance

| Mode | What it exports | Use |
|---|---|---|
| **Copy** (default) | Contact outline and holes, solid fill | Reproducing the part |
| **Inner wall** | Wall of thickness `t` inwards, keeps the outside dimensions | Hollow copy, shells |
| **Outer wall** | Wall of thickness `t` outwards, keeps the inside dimensions | Holders, sleeves, sockets |
| **Literal stroke** | Stroke centre line or its inner / outer edge, as a line | Debugging, non-standard tracings |

**Clearance convention: positive = more play in the assembly.**

| Mode | Positive clearance | Negative clearance |
|---|---|---|
| Copy | Shrinks the outer outline **and enlarges the holes** | Press fit |
| Inner wall | Shrinks the outer outline (the wall keeps `t`) | — |
| Outer wall | **Enlarges the cavity** so the real part fits (the wall keeps `t`) | — |
| Literal stroke | Not applicable | Not applicable |

Defaults: 0.00 mm in copy mode and +0.15 mm in outer-wall mode (a good start for FDM with a 0.4 mm
nozzle). Order of application: contact outline → inserted holes → **pencil bias** → **clearance** →
mode. Bias and clearance are reported separately.

**Pencil bias**: trace a coin or a gauge block, use *Measure with a known object*, click inside its
tracing and type the real size. The app stores how much bigger (or smaller) your tracing comes out per
side and compensates from then on. It can be turned on, turned off and reset. The profile is saved in
`%APPDATA%\CalcoCAD\pencil_profile.json` (if the `perfil_lapiz.json` of version 1.3 or earlier exists, that
one is read).

**Corners**: detected by turning angle at two scales (a real rounding is not mistaken for a corner).
Corners that the pencil tip rounds off are rebuilt by intersecting the straight sides. When offsetting
outlines, joins can be sharp (keep the vertices) or rounded.

**Exact lines, arcs and circles** (off by default): with the box ticked, each section between corners
that deviates less than the tolerance is replaced by an exact line or arc. Below the box you can see how
many sections qualify and their maximum deviation **before** applying it.

**Straightening on export.** Each part is rotated about its centre; it is a rigid rotation, so no
dimension changes. Only the export changes: the view over the photo stays in its original position so
you can compare it with the tracing. How the rotation is chosen, in order:

| Shape | Criterion | Examples |
|---|---|---|
| With straight sides | The straight sections (outside **and holes**) are fitted and grouped by direction modulo 90°. The family with the most length becomes exactly horizontal/vertical | Rectangles, plates, L-shaped parts, triangles (longest side), hexagons, a disc with a slot or a flat |
| Circle | Has no orientation: not rotated | Washers, discs |
| Curved and elongated | Principal axis of inertia horizontal or vertical | Ellipses, ovals, drops, organic silhouettes |
| "Square" without straight sides | The orientation with the smallest-area box | Bulging sides (squircle) |
| No dominant direction | Not rotated | Nearly round blobs |

- *Straighten on export* applies the smallest possible rotation (at most 45°), so the part keeps the
  position you drew it in: what was "standing" stays standing.
- *Straighten, long side horizontal* also rotates 90° if the part ends up taller than wide.
- If two parts would touch after straightening, they are laid out in a row with 5 mm between them. The
  report says so.
- The check report (`report.txt` / `report.json`) includes for each part the rotation, the criterion
  used, the straight sides that decided it and the exported box.
- Rotation accuracy in the tests: ±0.01° on noisy synthetic shapes and ±0.15° peak to peak on a 300 dpi
  scan with parts drawn rotated.

## 6. Which format to use in each program

| Program | Format | How to import it | Note |
|---|---|---|---|
| **Fusion 360** | **DXF** | *Insert → Insert DXF*, choose **mm** as the unit | Autodesk users report that Fusion assumes 96 dpi for SVG; DXF keeps the units. If you choose no unit, Fusion takes cm |
| **FreeCAD** | **DXF** | *File → Import*, then *Draft → Draft to Sketch* and *Pad* in Part Design | FreeCAD's SVG importer has had scale bugs |
| **OrcaSlicer** | **SVG** | Add the SVG as a part (or as a negative volume) and extrude it | According to its documentation, it does not import DXF |
| Inkscape / laser | SVG | Open | `width`/`height` in mm and `viewBox` in mm |

**Important:** importing into OrcaSlicer, Fusion 360 and FreeCAD is not automated in the tests. This
table comes from each program's documentation and user forums, and the files are validated with `ezdxf`
and an XML parser. To confirm it on your machine there is a test file in `examples/import_test/`: a
**50 mm square with a 10 mm hole**. Import it and measure.

File details:

- **SVG**: `width="…mm" height="…mm" viewBox="0 0 … …"` (1 unit = 1 mm), origin at the top left with Y
  pointing down, one closed `<path>` per part with an `id` (`part_1`…), `fill-rule="evenodd"` and no
  stroke. Curves as cubic Béziers (tolerance ≤ 0.05 mm) or exact arcs.
- **DXF**: R2010, `$INSUNITS = 4` (mm), one layer per part (`PART_1`…), origin at the bottom left with Y
  pointing up (the drawing is not mirrored). By default a closed *LWPOLYLINE*: exact lines and arcs
  (`bulge`), Béziers flattened to 0.005 mm. *Splines* option: LINE / ARC / SPLINE with matching ends.

## 7. Accuracy

### What the software measures (synthetic images with ground truth)

Tests with 160 synthetic parts in scans: a square with a notch, fillet and square hole; a free curve with
a hole; a quadrilateral with a 40° corner; a washer. Strokes of irregular width from 0.3 to 1.0 mm, up to
3 pencil lifts per part (full and partial gaps), noise, paper texture and uneven lighting. "Deviation" is
the maximum distance between the exported outline and the real one, both ways.

| Capture | Typical deviation (median) | p95 | Maximum | Target |
|---|---|---|---|---|
| 300 dpi scan, stroke 0.45–0.65 mm | 0.050 mm | 0.08 mm | 0.10 mm | ≤ 0.15 mm ✓ |
| 300 dpi scan, thin stroke 0.3–0.4 mm | 0.051 mm | 0.07 mm | 0.09 mm | ≤ 0.15 mm ✓ |
| 300 dpi scan, thick stroke 0.8–1.0 mm | 0.046 mm | 0.08 mm | 0.09 mm | ≤ 0.15 mm ✓ |
| 600 dpi scan | 0.023 mm | 0.04 mm | 0.04 mm | — |
| 200 dpi scan | 0.073 mm | 0.10 mm | 0.42 mm (1 of 32) | — |
| Phone photo with template (perspective + lens distortion) | — | — | 0.08 mm | ≤ 0.3 mm ✓ |
| Hard photo: strongly textured paper, sharp-edged shadow, crossings-out, crossed squares (square chosen by click) | — | — | 0.13 mm | — |

| Scale | Measured error | Criterion |
|---|---|---|
| Scan with dpi | < 0.1 % | < 0.5 % ✓ |
| Photo with markers (tilted, with lens distortion) | ≤ 0.03 % | < 0.5 % ✓ |
| Photo with a 20 mm square, straight on | 0.17 % (reported: ±0.8 mm over 100 mm) | — |
| Photo with a 20 mm square, tilted | 0.25–1.0 % (reported: ±1.1 mm over 100 mm) | — |
| Hard photo (above), square chosen by click | 0.20 % (reported: ±0.7 mm over 100 mm) | — |

Times on the test machine (2 virtual cores, 12 MP photo): open and calibrate ≈ 1–2.5 s; moving
clearance, smoothing or mode ≈ 15–65 ms; sensitivity and gap joining ≈ 120–170 ms; full-resolution
recompute when the control is released ≈ 2.5 s (in the background). A desktop PC should be faster.

With real photos (strongly textured paper, crossings-out, crossed squares, 700+ dpi scans with strokes of
different intensity) the parts come out closed and the squares stay out of the parts list. There is no
ground truth there: confirm the size with a caliper.

### What hand tracing adds

The figures above measure the software. The real result adds:

- **Tracing error: typically 0.2–0.5 mm** (tilt and wear of the tip, paper moving). The pencil bias
  profile compensates the systematic part.
- **Chamfers and rounded edges**: the pencil follows the widest silhouette, not the edge of the base.
- **Concave details narrower than the tip** (slots under ~0.5 mm) cannot be traced.
- **Photos without markers**: with only the 20 mm square, the scale error can reach 0.5–2 % if the photo
  is tilted and the parts are far from the square. The app estimates it and warns you.
- **Sheet of known size**: paper has a cutting tolerance of 1–2 mm (≈ 0.5–1 %) and this level does not
  correct lens distortion.

## 8. Technology choices

| Decision | Chosen | Why | Discarded |
|---|---|---|---|
| Base and startup | Python 3.12 + **uv** | One command installs Python and everything; mature geometry and vision ecosystem | Node + OpenCV.js: much weaker geometry (offsets, booleans, DXF) |
| Server | **FastAPI** + Uvicorn, 127.0.0.1 only | Light, clear API | Flask: no native validation or async |
| Interface | **HTML + Canvas + JS with no build step** | The magnifier, zoom and snapping run in the browser: smooth | NiceGUI / Streamlit / Gradio: every mouse move goes through the server; PySide6: heavy and not web |
| Translations | **Flat JSON catalogs** + `t()` with English fallback; backend messages stored as key + parameters | A new language is one file; switching language recomputes nothing | gettext/Babel: compiled `.mo` files and extra tooling for a small catalog |
| Image | Pillow + **pillow-heif**, OpenCV | EXIF, iPhone HEIC, dpi | imageio: does not read HEIC without extras |
| Lighting | Morphological closing at reduced scale, combined (minimum) with a full-resolution closing the size of the stroke | Flattens soft shadows and keeps the edges of hard shadows and stains exact, without halos | CLAHE: amplifies paper texture |
| Paper noise | Robust deviation (MAD) without flat areas + local map that excludes the strokes | The threshold adapts to textured paper and shaded areas | Fixed global threshold: fails on textured paper |
| Segmentation | **Hysteresis** on normalised darkness | Keeps faint strokes connected to strong ones | Global Otsu: fails with shadows; neural networks: heavy and no training data |
| Stroke width | Distance transform on the skeleton, at full resolution on stroke crops | Adapts to each pencil | Fixed width |
| Graphite grain at high resolution | Smoothing proportional to the stroke width before segmenting + morphological closing only around the outlines the preview already found | Preview and final result match; edges do not move | Always downscaling: loses accuracy on good scans |
| Pencil gaps | Pairing of skeleton endpoints (distance, direction and corners) + convex fill + Hermite reinterpolation or corner rebuild | The outline crosses the gap as the stroke would | Global morphological closing: rounds the parts' corners |
| Contact rule | Labelling of **ink-free** regions and their hierarchy | One operation gives the contact edge of outsides and holes | Following the stroke edge and deciding the side: fragile |
| Subpixel | Half-height crossing of the darkness profile, from the region towards the ink | Independent of the sensitivity slider | Binary edge: ±0.5 px |
| Curves | Arc-length smoothing in mm + two-scale corners + Schneider Béziers | Sharp corners, tolerance in mm | Potrace: works on the pixelated edge and its corners are not in mm |
| Offsets and clearance | **Shapely 2** (GEOS) | Mitre or round joins, validation | pyclipper: no predicates for the hierarchy |
| Markers | **AprilTag 36h11** with OpenCV's detector + our own refinement by edge lines | No extra dependency; 587 codes with Hamming distance 11 | pupil-apriltags (extra dependency); ChArUco (needs a full board, takes the centre) |
| Reference square | Skeleton lines (Hough) grouped into squares + subpixel cross profiles on each side | Works with squares that are crossed or cut by another line | Inner regions only: failed with overlapping squares (kept as a fallback) |
| Lens | Radial distortion k1 (and k2) chosen by **BIC** | Adds no parameters the data does not justify | Full camera calibration: impossible from one photo |
| Uncertainty | **Monte Carlo** with the observed residual | Honest even when extrapolating the perspective | Linear formulas: underestimate outside the square |
| PDF | fpdf2 | Vector, exact mm, light | reportlab: heavier |
| DXF | **ezdxf** | Units, layers, bulges and splines well supported | Writing it by hand: easy to get wrong |

## 9. Architecture

1. `start.bat` installs what is needed the first time, starts the server and opens the browser.
2. `server.py` (FastAPI) keeps the sessions in memory; images never leave the PC.
3. `pipeline.py`: cached stages: normalisation → segmentation → gap joining → topology → contact
   outline → geometry in mm.
4. Moving a control recomputes only from its stage, on a preview of ≈ 1300 px.
5. When the control is released, a full-resolution recompute runs in the background; export always uses
   full resolution.
6. `calib/`: levels 0–4 in a cascade; all of them produce the same object (px → mm with homography and
   distortion, uncertainty, warnings).
7. Geometry works in mm with Shapely; the pixel only exists up to calibration.
8. `static/`: one canvas per view (photo and mask) with the same viewport, plus the overlaid magnifier.
9. `export.py` and `report.py` are decoupled from the pipeline; `straighten.py` rotates the parts right
   before export.
10. `i18n.py`: messages travel as a key plus parameters and are translated when the state is serialized,
    in the language of each request (`?lang=` or `Accept-Language`).
11. `synth.py` generates synthetic tracings with ground truth; `tests/` checks every stage.

```
src/calco/
  imaging.py      loading, EXIF, HEIC, dpi
  normalize.py    background, darkness, local normalisation
  segment.py      hysteresis, stroke width, gap joining
  topology.py     loops, depth, contact rule, roles
  curves.py       subpixel, gap reinterpolation, corners, Bézier, geometric snapping
  geometry.py     modes, clearance, bias, inserted holes
  straighten.py   automatic straightening on export
  calib/          core, markers (template), template (PDF), paper (sheet), square (levels 1-3, snapping),
                  quadfind (squares from lines), auto
  pipeline.py     session and cache
  export.py       SVG and DXF
  report.py       check report
  profile.py      pencil bias profile
  server.py       local API
  i18n.py         translations: t(), messages as key + parameters, language of each request
  locales/        one JSON per language (en.json, es.json)
  static/         interface
  synth.py        synthetic generator (python -m calco.synth --output folder)
```

## 10. Tests

```
uv run pytest
```

92 tests, grouped by stage: core and export, template and level 0, levels 1 to 3 with snapping, modes
and clearance, the API, and the real-photo cases that failed in version 1.0 (`tests/test_real_cases.py`),
plus straightening on export (`tests/test_straighten.py`) and several objects with strokes of different
intensity, porous graphite at 600 dpi and open outlines closed with a click
(`tests/test_multiple_objects.py`, which also uses the real photos in `examples/reales/`). They cover the
accuracy targets: deviation ≤ 0.15 mm at 300 dpi and ≤ 0.3 mm on photos with the template, scale error
< 0.5 %, the square, markers and text never as parts, clearance direction on outsides and holes, open
outlines always flagged, slider response time, and the translations (`tests/test_i18n.py`: same keys and
parameters in every language, no unmarked text in the interface, no used key missing). The time threshold
in the test is 300 ms so it does not fail on slow machines; the measured times are in section 7.

To regenerate the samples (with their ground truth in SVG): `uv run python -m calco.synth --output examples`.

## 11. Design decisions

- **Sheet of known size after the drawn square.** If there is a drawn square and you did not choose a
  sheet size, the cascade prefers the square: the sheet assumes a paper size (Letter by default; the
  apparent proportion does not tell them apart well because of perspective) and the square is an
  explicit physical reference. When you choose the size in the panel, the sheet is used.
- **Perspective at levels 1 and 2**: the full homography is used only if it is significant compared with
  the noise; otherwise an affine transform (more stable). Level 3 uses the same criterion and reports the
  orthogonality after rectification.
- **Preview of ≈ 1300 px** instead of a larger fixed size, to meet the response times.
- **Magnifier**: always circular, 230 px, 6×–10× zoom (8× by default) over the full image.
- **Checking in OrcaSlicer, Fusion 360 and FreeCAD**: documented but not run (see section 6).
- **Fixed names in exported files**: part ids, layer names and the SVG/DXF metadata are English in every
  language, so a file does not change with the interface language.

## 12. Adding a language

Translations live in `src/calco/locales/`, one JSON file per language (`en.json`, `es.json`). Each file is
a flat dictionary from dotted keys (`ui.cal.heading`, `calib.square.not_found`…) to texts with
`{parameters}`, plus a `_meta` entry with the language name.

1. Copy `en.json` to `<code>.json` (`fr.json`, `pt.json`…).
2. Change `_meta.name` (English name) and `_meta.native_name` (the one shown in the selector) and
   translate the values. Do not touch the keys or the `{parameters}`. Keys ending in `.one` / `.other`
   are the singular (used when the number is 1) and the plural. A language with more plural forms
   (Russian, Arabic…) would need a small change in `i18n.py` and `app.js`.
3. Restart the app and run `uv run pytest -q tests/test_i18n.py`.

No code change is needed: the server lists the files in the folder (`GET /api/i18n`). A missing key is
shown in English. Numbers keep the decimal point in every language, so they can be copied into a CAD
program. The template PDF uses Latin-1 fonts: if the language has other characters, the PDF comes out in
English.

## 13. Known limitations

- **Few real photos tested** (the ones in `examples/reales/` plus the synthetic ones). Real graphite
  (shine, wrinkled paper) may need the sensitivity adjusted. If something fails with your photos, the
  check report helps to see why.
- **Crossings-out or shadows on top of the stroke**: if a dark area covers part of the outline, that
  section does not exist in the photo and the part stays open (flagged in red so you can join it).
- **Specular shine of the graphite**: normalisation reduces it, but strong shine can open gaps. A scanner
  or diffuse light avoids it.
- **Response time**: clearance, smoothing and mode stay under 150 ms; sensitivity and gap joining came out
  at 120–170 ms on the test machine (at the edge of the 150 ms target).
- **200 dpi scan**: in 1 of 32 parts a pencil gap right on a concave corner left 0.42 mm of local
  deviation. It was not seen at 300 dpi or more.
- **Gaps at corners**: the corner is rebuilt if both sides are straight; on curves it is interpolated
  smoothly. A corner between curves inside a gap may come out rounded.
- **Squared paper**: the cells are recognised and discarded, but a dark grid cuts the strokes. Use
  *Ignore coloured ink* (it does not work with blue ballpoint) or plain paper.
- **Strokes that touch**: if a hole's stroke touches the outside one, the contact area is ambiguous and
  you are warned.
- **Lens distortion without the template**: the square, sheet and 2-point levels do not correct it.
- **"Document" or high-contrast filters** (phone scanner apps): they turn soft strokes into loose dots
  or erase them. What was erased cannot be recovered: the app closes it with a straight line (amber).
  Scan in grayscale or colour, without filters.
- **Very large scans** (≈50 MP, 700+ dpi): the full-resolution computation takes tens of seconds on a
  modest machine. 600 dpi is more than enough.
