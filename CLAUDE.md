# CLAUDE.md — CalcoCad

Local web app (Python + FastAPI + canvas JS) that turns a photo or scan of a **pencil tracing** of a real
part into **1:1 SVG and DXF in mm**. Built for Windows 11 (also runs on Linux and macOS). The user manual
is `docs/MANUAL.md` (Spanish: `docs/MANUAL.es.md`; the README is the repo's front page); this file is for
working on the code.

**Language:** code, identifiers, docstrings, comments, commit messages and docs are in English. Every text
the user sees (interface, warnings, errors, report, template PDF) goes through the translation catalogs
in `src/calco/locales/` and must exist in every language: never hard-code a user-facing string. Messages
tell the user what to do, not how it works inside. Keep `README.md`/`README.es.md` and
`docs/MANUAL.md`/`docs/MANUAL.es.md` in step when you change one of them.

## Commands

```bash
uv sync                      # install dependencies (Python 3.12, see .python-version)
uv run calco                 # server at http://127.0.0.1:8765, opens the browser (--port, --no-browser)
uv run pytest -q             # 92 tests, ~3.5 min on 2 cores
uv run pytest -q tests/test_multiple_objects.py      # one file
uv run pytest -q -k porous                          # by name
uv run pytest -q tests/test_i18n.py                 # catalogs and translation coverage only (fast)
uv run python -m calco.synth --output examples      # regenerate the synthetic samples with ground truth
```

- On Windows the app starts with `start.bat`, which sets `UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\CalcoCAD\venv`
  (if the project folder is in a synced folder, the venv must NOT live inside it). Do not create a `.venv`
  inside the project on Windows.
- `uv run --frozen`: if you change dependencies, update `uv.lock` (`uv lock`). The version lives in
  `pyproject.toml`, `src/calco/__init__.py` and the `name = "calco"` entry of `uv.lock`.
- The frontend is not built: `src/calco/static/{index.html,app.js,style.css}` are served as they are.
- Old option names are kept as aliases (`--puerto`, `--sin-navegador`, `CALCO_PUERTO`, `--salida`), and
  `profile.py` still reads the 1.3 `perfil_lapiz.json`. Do not remove them.

## Architecture (data flow)

```
imaging.load_image → Session (pipeline.py) → normalize → ink (hysteresis) → gaps (gap joining)
  → topo (loops and roles) → curves.refine_edge (subpixel) → geometry.build_piece (mm, Shapely)
  → straighten (export only) → export (SVG/DXF) / report (ZIP)
calib/ (levels 0-4) produces a Calibration: px → mm (homography + distortion) + uncertainty
server.py: FastAPI API; state() serializes everything the interface draws, translated by i18n
```

| Module | What it does |
|---|---|
| `normalize.py` | Background (morphological closing), darkness `D`, `Dn` = D normalised by the local stroke maximum |
| `segment.py` | `hysteresis`, `stroke_width`, `close_gaps` (skeleton endpoint pairing, bridges, loose ends) |
| `topology.py` | Contact rule: ink-FREE regions are labelled; odd depth = part, even = hole |
| `curves.py` | Half-height subpixel edge, lifted pencil (`thin_backing_mask`), corners, Bézier, snapping |
| `geometry.py` | Modes (replica/walls/literal), clearance, pencil bias, inserted holes |
| `pipeline.py` | `Session`: per-stage cache (LRU by parameter tuple), preview vs full, user actions |
| `calib/` | `markers` (AprilTag template), `paper` (sheet), `square`+`quadfind` (drawn square), `auto` (cascade) |
| `i18n.py` | Catalogs, `t()`, `Msg` (key + params), `localize()`, `UserError`, language of the current request |
| `synth.py` | Synthetic tracing generator with ground truth (parts, strokes, gaps, grain, pores, photo/scan) |

## Translations (i18n)

- Catalogs: `src/calco/locales/<code>.json`, flat dotted keys (`ui.*` interface, `calib.*`, `topo.*`,
  `piece.*`, `close.*`, `straighten.*`, `report.*`, `pdf.*`, `server.*`), `{param}` placeholders and a
  `_meta` entry (`name`, `native_name`). English (`en.json`) is the reference and the fallback.
- Plurals: `key.one` / `key.other`, chosen by the `n` parameter. `i18n.t()` uses `.one` when `n` is 1;
  `app.js` asks `Intl.PluralRules` and falls back to `.other`. Catalogs must keep the same keys as
  `en.json`, so a language with more plural forms needs `i18n.py` and the key test extended first.
- Backend: modules never return translated text. They return `i18n.msg("key", **params)` (a `Msg`) or
  raise `i18n.UserError(msg(...))`; `server.state()` calls `i18n.localize()` with the request language.
  `_LanguageMiddleware` sets it from `?lang=`, then `Accept-Language`, then English. Use `server.tr()`
  only for text built inside a request. Switching language must never recompute anything.
- Frontend: static text in `index.html` uses `data-i18n` (`data-i18n-html` for the few texts with
  markup), `data-i18n-title`, `data-i18n-placeholder`, `data-i18n-aria-label`; dynamic text uses `t(key, params)` in `app.js`. The language is stored in
  `localStorage` (`calco.lang`), otherwise `navigator.language`, otherwise English.
- Not translated, on purpose: numbers (always a dot decimal), part ids (`part_N`), SVG/DXF layer names
  (`PART_N`) and SVG/DXF metadata, so an exported file does not depend on the interface language. The
  template PDF falls back to English when a translation has characters outside Latin-1 (fpdf2 core fonts).
- `tests/test_i18n.py` runs with `i18n.STRICT = True` (a missing key raises) and checks: same keys and
  params in every catalog, every `index.html` text marked, every key used in `app.js` and the backend
  present, the API returning the same data in every language, and a dropped-in `xx.json` being listed.
  Tests compare keys and data, never translated phrases.

### Adding a language

1. Copy `src/calco/locales/en.json` to `src/calco/locales/<code>.json`.
2. Set `_meta.name` and `_meta.native_name`, translate every value, keep the keys and `{params}`.
3. Run `uv run pytest -q tests/test_i18n.py`. No code change is needed: `GET /api/i18n` lists the files.

### Adding a user-facing text

Add the key to **every** catalog (English first), use it through `msg()`/`t()`, and run
`tests/test_i18n.py`. Write the Spanish naturally, not word for word from English.

## Invariants that must not break

1. **Contact rule**: the real edge of the part is the edge of the stroke that touched the part (inner edge
   of the outer stroke; outer edge of a hole's ring). It comes from `topology` + `refine_edge`.
2. **Coordinates**: pixel centre (row r, col c) at (x=c, y=r); edge of pixel 0 at x=-0.5. Everything that
   goes in or out of `Session` (clicks, overlays, manual bridges, overrides) is in px of the FULL image.
   `to_res`/`to_full` convert to/from the preview (`Session.f` = preview scale, ~1300 px).
3. **What the preview shows is what gets exported.** `res="full"` must never lose a useful loop the preview
   had. `Session._preview_barrier` guarantees it (local anti-pore closing + backup centre line).
4. **Geometry in mm** from the calibration; the pixel only exists up to `to_mm`.
5. **Anti-grain smoothing only decides WHAT is ink** (topology). The contact edge is always located with
   the original `Dn` in `refine_edge`.
6. A problematic part never brings down the request: `_build_pieces` catches it and the part carries a
   warning.
7. Server on `127.0.0.1` only; images never leave the PC.
8. **Translation never changes results**: the language only affects text; geometry, roles, codes and
   exported files are identical in every language.

## `Session` cache (pipeline.py)

`self._c[...]` are LRUs by key. If a stage starts depending on a new parameter, add it to ITS key
(`norm`, `ink`, `width`, `gaps`, `topo`, `pieces`), or the change will not show when the control moves.
`set_calibration` and `auto_calibrate` clear `topo` and `pieces`. `width()` is measured once with
sensitivity 0.5 (it does not depend on the slider) and, if the preview downscales a lot, at full
resolution on crops (`_width_full_crops`).

## Lessons (real bugs already fixed; do not reintroduce)

- **Porous graphite at 600+ dpi** (v1.3): at full resolution the pores cross the stroke and the loop leaks
  into the paper; soft strokes are lost and only the strongest remains. Fix: `grain_sigma_for` (smoothing
  ∝ stroke width in `ink("full")` when `f < 0.95`) + `_preview_barrier`. The pore fill is stored in
  `topo.pore_fill` and does NOT count as "rebuilt".
- **Measuring stroke width on porous strokes** gives half: `_crop_width_samples` smooths and fills closed
  pores.
- **Flipped normals** in `curves._outward_normals`: the refined edge sits 1-2 px inside the stroke and the
  1 px test came out at random. It now votes at several distances on both sides.
- **Global vs. per-outline stroke width**: with several objects, the thickest stroke raises the median and
  the soft ones looked like "lifted pencil" along their whole length. `thin_backing_mask` uses the
  outline's own width and discards runs shorter than ~0.75 width (grain pores).
- **Outlines in several fragments** were not flagged as open: `_open_fragment_groups`. Ends touching the
  image border (the sheet edge) are discarded.
- **"Part" on an open outline**: `Session.close_around` → `_plan_close` / `_plan_close_with`. Joins ends
  from the shortest gap to the longest until the point is enclosed; a fragment is only joined to itself
  if it is the only one with loose ends (otherwise the chord cuts the part). Called by `/api/{sid}/role`
  when the point is in no loop; returns `role_message`.
- Paper textures, hard shadows, crossings-out and crossed squares: see `tests/test_real_cases.py` (v1.1).
- With the outer outline open, that part's holes show up as "parts" (depth 1). This is expected: once the
  outside is closed they become holes again.

## Tests

- `tests/conftest.py` has synthetic scene fixtures (`scan300`, `scan200`, `photo_markers`,
  `photo_square_tilt`, `scan_square`, `hard_photo`). `tests/helpers.py`: `match` (IoU), `deviation`
  (Hausdorff in mm), `rigid_register`.
- Real photos in `examples/reales/` (tests `skip` if they are missing; the folder and file names are kept
  as they were). A new real case that fails → add it there with its test in
  `tests/test_multiple_objects.py` or `tests/test_real_cases.py` and, if possible, a synthetic replica
  with ground truth (`synth.Scene`: `faint_pieces`, `porosity`, `gap_len_mm`, ...).
- Criteria from the original spec that the tests watch: deviation ≤ 0.15 mm at 300 dpi, ≤ 0.3 mm on a
  photo with the template, scale error < 0.5 %, square/markers/text never as parts, clearance in the
  right direction, open outlines always flagged, fast sliders (< 300 ms in the test).
- Before calling something done: the full `uv run pytest -q`. Confirm that a new test FAILS without the
  fix. For interface changes, also open the app and check every language (no text from another language,
  no raw keys).

## Debugging an image that fails

```python
from calco import imaging, pipeline
from calco.calib.core import from_two_points
img = imaging.load_image("examples/reales/xxx.jpg")
S = pipeline.Session(img)
S.set_calibration(from_two_points((0, 0), (100, 0), 10.0, img.gray.shape))  # dummy scale if there is no reference
for res in ("preview", "full"):
    r = S.compute(res)
    print(res, len(r.pieces), [(l.role, l.bbox) for l in r.topo.loops if l.listed], len(r.open_groups))
# r.topo.ink: ink mask; S.norm(res).D / .Dn; p.contact_px and p.rebuilt_px per part
```

ALWAYS compare preview against full; draw `contact_px` (red) and `rebuilt_px` (amber) over the image to
see what happened. Many amber sections on a clean stroke mean something is wrong (it is not "normal").

## About the photos in `examples/reales/`

- A ≈730 dpi scan without dpi in the file, the same sheet with a high-contrast filter, and two phone photos.
- The square drawn on those sheets is ≈40 mm (not the default 20 mm): to calibrate with it, type the real
  side in *Square side*.
- The "document"/high-contrast filters of scanner apps destroy soft strokes.
