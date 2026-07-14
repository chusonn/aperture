# Aperture — Batch Image Studio

[![tests](https://github.com/chusonn/aperture/actions/workflows/tests.yml/badge.svg)](https://github.com/chusonn/aperture/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)

A batch image-processing toolkit for bulk photo preparation: resize, convert,
compress, bulk-rename, watermark, and strip metadata across a whole folder at
once — built for property/real-estate and general web photo workflows.

One shared processing engine drives **four front-ends** — a CLI, a desktop app,
a client-side web app, and a local web server — so every interface produces
byte-for-byte identical results.

<!-- Replace with your deployed URL once live -->
**Live demo:** _client-side web app — deploy link goes here_

### Demo

▶️ **[Watch the ~19-second walkthrough](docs/aperture-demo.mp4)** — drop in a
folder, choose size/format/quality, compare before & after, add a watermark, and
save the whole folder, all in the browser.

<!-- For an inline video player: open this README on GitHub, click the pencil
     (edit), drag docs/aperture-demo.mp4 into the editor to get a
     user-attachments URL, and paste it here on its own line. -->

![Aperture web app — dark theme](docs/screenshot-web.jpg)

---

## Why it exists

Preparing dozens of listing photos by hand is slow and inconsistent: every image
needs the same dimensions, the same format, sensible filenames, and no leaked
camera metadata. Aperture does the whole folder in one pass, with a live
before/after preview so you can see the result before committing.

## Features

- **Resize** — fit inside a box (keep aspect), fill/crop to size, exact, scale %, or cap the longest side
- **Convert** — JPG / PNG / WebP, quality control, web optimization
- **Bulk rename** — patterns like `photo_###` → `photo_001.jpg`
- **Watermark** — stamp your own logo (PNG) or text, with position/opacity/size
- **Strip EXIF** — remove GPS, device, and timestamp metadata for privacy
- **Contact sheet** — one thumbnail-grid overview of a whole folder
- **Native HEIC** — reads iPhone HEIC photos, *including files renamed to `.jpg`*
- **Before/after slider** and **live output-size feedback**

## The four front-ends

| Front-end | File | Best for |
|-----------|------|----------|
| **CLI** | `batch_images.py`, `contact_sheet.py` | scripting, automation, large batches |
| **Desktop GUI** | `image_tool.pyw` | a native point-and-click app (CustomTkinter) |
| **Web app (client)** | `web/index.html` | zero-install, private (files never leave the browser), shareable URL |
| **Web app (server)** | `server.py` | native HEIC + processing real on-disk folders in place |

## Screenshots

| Landing (drag & drop) | Light theme |
|---|---|
| ![Empty state](docs/screenshot-hero.jpg) | ![Light theme](docs/screenshot-web-light.jpg) |

## Quick start

The **CLI**, **web app**, and **local server** are cross-platform (Windows,
macOS, Linux). The desktop launchers (`*.bat`) and the double-click `.pyw` flow
are Windows conveniences; on macOS/Linux run the same scripts with `python`.

```bash
pip install -r requirements.txt        # or: pip install pillow pillow-heif customtkinter
```

```bash
# CLI — resize a folder to fit 1280x900, save optimized JPGs, strip metadata
python batch_images.py ./in ./out --fit 1280x900 --format jpg --quality 88 --strip-exif

# CLI — bulk rename only
python batch_images.py ./in ./out --rename photo_###

# Contact sheet
python contact_sheet.py ./photos

# Desktop GUI  (double-click image_tool.pyw, or:)
python image_tool.pyw

# Web app — client-side: open web/index.html in Chrome/Edge
# Web app — server mode (native HEIC + real folders):
python server.py            # serves http://localhost:8765
```

## Architecture

Every front-end imports the **same engine** from `batch_images.py`. New
capabilities go into the engine once, then surface in each UI — the processing
logic is never forked.

```
                 ┌────────────────────────────┐
                 │      batch_images.py        │
                 │  ── the shared engine ──    │
                 │  Options · resize_image     │
                 │  apply_watermark · render   │
                 │  process_image · gather_*   │
                 └──────────────┬──────────────┘
          ┌───────────────┬─────┴───────┬───────────────┐
          ▼               ▼             ▼               ▼
     CLI (argparse)  Desktop GUI   Web (client)    Web (server)
  batch_images.py   image_tool.pyw  web/index.html   server.py
                    CustomTkinter   Canvas + JS      stdlib http
```

- `Options` — a dataclass capturing every setting
- `resize_image`, `apply_watermark`, `render`, `process_image` — pure operations
- `gather_files`, `count_videos`, `build_name` — helpers

The client web app re-implements the same pipeline on the HTML5 Canvas so it can
run with no server and no uploads; its output geometry is unit-tested against the
Python engine to guarantee they match.

## Engineering highlights

Real problems solved along the way — the interesting part:

- **HEIC masquerading as JPG.** iPhone photos are HEIC and are frequently renamed
  to `.jpg` without conversion, so a naive tool fails to open them. The engine
  detects format by **content (magic bytes), not extension**, decodes HEIC via
  `pillow-heif`, and defaults HEIC output to JPEG.
- **A dependency-free ZIP writer.** The client web app exports a folder of
  processed images as a `.zip` using a hand-written store-only ZIP encoder
  (local headers + central directory + CRC-32) — no third-party library. Output
  is validated against Python's `zipfile`.
- **An un-stylable native dropdown.** Windows Chrome renders `<select>` popups
  with a forced white background that ignores CSS, making light option text
  invisible on a dark theme. Solved by replacing it with a fully theme-controlled
  custom dropdown that keeps the native element as the value store (so existing
  change handlers keep working).
- **Deterministic by design.** Same input + settings → identical output. No
  per-file randomization or metadata spoofing — a plain, predictable image tool.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q      # or, with no pytest:  python tests/test_engine.py
```

Tests run in CI on Python 3.11–3.13 (see the badge above).

The suite covers every resize mode, rename patterns, watermarking, EXIF
stripping, and the HEIC-renamed-as-JPG decode path.

## Tech stack

Python · [Pillow](https://python-pillow.org/) · pillow-heif · CustomTkinter ·
Python stdlib `http.server` · vanilla HTML/CSS/JS (HTML5 Canvas, File System
Access API)

## Privacy & conventions

- **Originals are never modified** — output always goes to a separate folder.
- The client web app processes images **entirely in your browser**; nothing is uploaded.
- Videos (`.mp4`/`.mov`) are intentionally ignored — this is an image tool.

## License

MIT — see [LICENSE](LICENSE).
