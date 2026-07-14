#!/usr/bin/env python3
"""
contact_sheet.py — build one overview image (a grid of thumbnails) from a folder.

Exposes build_contact_sheet(...) for use by the GUI, and works as a CLI too.

Examples:
  python contact_sheet.py ./photos
  python contact_sheet.py ./photos ./review/index.jpg --cols 4 --thumb 320x240
  python contact_sheet.py ./photos --no-label --bg 30,30,30
"""

import argparse
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
except ImportError:
    sys.exit("Pillow is required.  Install it with:  pip install Pillow")

# Optional HEIC/HEIF support (iPhone photos, incl. ones renamed to .jpg).
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

SUPPORTED = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".heic", ".heif"}


def parse_size(text):
    try:
        w, h = text.lower().split("x")
        return int(w), int(h)
    except Exception:
        raise argparse.ArgumentTypeError(f"Size must look like WIDTHxHEIGHT, e.g. 240x180 (got '{text}')")


def parse_color(text):
    try:
        parts = tuple(int(p) for p in text.split(","))
        if len(parts) == 3:
            return parts
    except Exception:
        pass
    raise argparse.ArgumentTypeError(f"Color must be R,G,B e.g. 255,255,255 (got '{text}')")


def _load_font(size):
    for name in ("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def build_contact_sheet(src, out=None, cols=5, thumb=(240, 180), padding=12,
                        bg=(255, 255, 255), label=True, recursive=False):
    """Create a contact sheet image. Returns (output_path, images_placed)."""
    src = Path(src)
    if not src.is_dir():
        raise NotADirectoryError(f"Source folder not found: {src}")

    it = src.rglob("*") if recursive else src.glob("*")
    files = sorted(p for p in it if p.is_file() and p.suffix.lower() in SUPPORTED)
    if not files:
        raise FileNotFoundError(f"No images found in {src}")

    out_path = Path(out) if out else src.parent / f"{src.name}_contactsheet.jpg"

    tw, th = thumb
    text_color = tuple(255 - c for c in bg)
    font_size = max(11, th // 14)
    font = _load_font(font_size)
    label_h = (font_size + 6) if label else 0

    cols = max(1, cols)
    rows = (len(files) + cols - 1) // cols
    cell_w, cell_h = tw + padding, th + label_h + padding
    sheet = Image.new("RGB", (cols * cell_w + padding, rows * cell_h + padding), bg)
    draw = ImageDraw.Draw(sheet)

    placed = 0
    for idx, path in enumerate(files):
        r, c = divmod(idx, cols)
        x, y = padding + c * cell_w, padding + r * cell_h
        try:
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                t = im.copy()
                t.thumbnail((tw, th), Image.LANCZOS)
            sheet.paste(t, (x + (tw - t.width) // 2, y + (th - t.height) // 2))
            if label:
                name = path.name
                while draw.textlength(name, font=font) > tw and len(name) > 4:
                    name = name[:-2] + "…"
                draw.text((x, y + th + 3), name, fill=text_color, font=font)
            placed += 1
        except Exception as e:
            print(f"  !!  skipped {path.name}: {e}", file=sys.stderr)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, quality=90)
    return out_path, placed


def main():
    ap = argparse.ArgumentParser(description="Make a contact sheet (thumbnail grid) from a folder.")
    ap.add_argument("src", type=Path, help="Source folder of images")
    ap.add_argument("out", type=Path, nargs="?", help="Output image path")
    ap.add_argument("--cols", type=int, default=5, help="Number of columns (default 5)")
    ap.add_argument("--thumb", type=parse_size, default=(240, 180), metavar="WxH", help="Thumbnail size")
    ap.add_argument("--padding", type=int, default=12, help="Gap around each thumbnail (default 12)")
    ap.add_argument("--bg", type=parse_color, default=(255, 255, 255), metavar="R,G,B", help="Background color")
    ap.add_argument("--label", dest="label", action="store_true", default=True, help="Show filenames (default)")
    ap.add_argument("--no-label", dest="label", action="store_false", help="Hide filenames")
    ap.add_argument("--recursive", action="store_true", help="Include sub-folders")
    args = ap.parse_args()

    try:
        out_path, placed = build_contact_sheet(
            args.src, args.out, cols=args.cols, thumb=args.thumb, padding=args.padding,
            bg=args.bg, label=args.label, recursive=args.recursive)
    except (NotADirectoryError, FileNotFoundError) as e:
        sys.exit(str(e))
    cols = max(1, args.cols)
    rows = (placed + cols - 1) // cols
    print(f"Contact sheet: {placed} image(s) in a {cols}x{rows} grid  ->  {out_path}")


if __name__ == "__main__":
    main()
