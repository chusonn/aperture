# CLAUDE.md — project guide

Guidance for Claude Code (and humans) working in this repo. Read this first.

## What this project is
A **batch image-processing toolkit** for bulk photo preparation — resize, convert,
compress, bulk-rename, watermark, strip EXIF, and build contact sheets. Aimed at
property/real-estate and general web photo workflows (prepping many photos to a
consistent size/format for listings, websites, and brochures).

It ships in three front-ends over **one shared engine**:
1. **CLI** — `batch_images.py` (and `contact_sheet.py`)
2. **Desktop GUI** — `image_tool.pyw` (CustomTkinter)
3. **Web app** — `web/index.html` (glassmorphism, client-side; Canvas processing,
   works from `file://` or any static host) and **`server.py`** (local-server mode:
   stdlib-only, reuses the engine for native HEIC + real on-disk folder processing)

## Architecture (important)
`batch_images.py` is both a CLI **and** an importable engine. The core lives in
reusable pieces so every front-end produces identical results:
- `Options` — dataclass of all processing settings
- `resize_image`, `apply_watermark`, `render`, `process_image` — pure operations
- `gather_files`, `count_videos`, `build_name` — helpers

**Rule: new capabilities go into the engine first**, then get surfaced in the GUI
and web app. Never fork the processing logic into a front-end.

## Key files
| File | Role |
|------|------|
| `batch_images.py` | Engine + CLI (resize/convert/rename/watermark/EXIF) |
| `contact_sheet.py` | Contact-sheet builder (engine fn + CLI) |
| `image_tool.pyw` | Desktop GUI (CustomTkinter) |
| `web/` | Client-side web app (glassmorphism) |
| `*.bat` | Windows drag-drop / launcher shortcuts |
| `tests/` | pytest suite for the engine |
| `presets.json` | User-saved GUI presets (created at runtime) |

## How to run
```powershell
# CLI
python batch_images.py <in> <out> --fit 1280x900 --format jpg --rename photo_###
python contact_sheet.py <in>

# Desktop GUI
#   double-click image_tool.pyw, or:
py image_tool.pyw

# Web app (client-side)  — open web/index.html in Chrome/Edge
# Web app (server mode)  — double-click "Start Aperture Server.bat", or:
py server.py            # serves http://localhost:8765, native HEIC + real folders
```

## How to test
```powershell
python -m pytest tests/ -q          # or:  py tests/test_engine.py
```

## Environment gotchas (this machine)
- **Multiple Python installs.** Double-clicking `.pyw` uses the **py launcher**
  default → `pythoncore-3.14` (`C:\Users\ralph\AppData\Local\Python\...`).
  The `python` on PATH is a **different** install → `C:\Python314`. Both must have
  `pillow`, `pillow-heif`, and `customtkinter` installed, or the double-click app
  fails with "Pillow is required". Install into both with `py -m pip` and
  `python -m pip`.
- **HEIC masquerading as JPG.** iPhone photos are HEIC and are often renamed to
  `.jpg` without conversion. Pillow can't read them without `pillow-heif`. The
  engine registers `pillow_heif` and detects format by **content, not extension**,
  and defaults HEIC output to JPEG. Diagnose unknown files by their magic bytes
  (`ff d8 ff` = JPEG, `...ftyp....heic` = HEIC).
- **Videos** (`.mp4`/`.mov`) are intentionally ignored — this is an image tool.

## Conventions
- **Originals are never modified.** Always write to an output folder.
- **Transforms are deterministic** — same input + settings → same output. No
  per-file randomization, noise injection, or metadata spoofing.
- Match the surrounding code style; keep the engine free of UI concerns.

## Web app plan
- **Now:** client-side (browser Canvas), Squoosh-style — drag-drop, before/after
  slider, live size feedback. Glassmorphism visual language (frosted panels, soft
  gradient background, one accent). Deployable to a live URL for portfolio use.
  Files never leave the browser (privacy). HEIC is limited client-side.
- **Later:** optional local Python server reusing the engine for native HEIC and
  large batches, plus real folder-in/folder-out via the File System Access API.
