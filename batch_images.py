#!/usr/bin/env python3
"""
batch_images.py — a general-purpose batch image processor (engine + CLI).

Common jobs it handles:
  * Resize a whole folder (fit, fill/crop, exact, scale %, or max side)
  * Convert formats (JPG / PNG / WEBP)
  * Re-compress / optimize for web
  * Bulk rename with a consistent scheme
  * Stamp a logo or text watermark
  * Strip EXIF/metadata

This module exposes reusable functions (Options, resize_image, apply_watermark,
process_image, gather_files) so a GUI can share the exact same logic, and it
still works as a stand-alone command-line tool.

Design notes:
  * Originals are never touched. Everything is written to an output folder.
  * Transforms are deterministic: same input + settings -> same output. There is
    no per-file randomization or noise injection; this is a plain image utility.

Examples:
  python batch_images.py ./in ./out --fit 1280x900 --format jpg --quality 88
  python batch_images.py ./in ./out --fill 1280x900 --format jpg --rename photo_###
  python batch_images.py ./in ./out --scale 50 --format webp
  python batch_images.py ./in ./out --watermark-logo logo.png --wm-pos bottom-right
"""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

try:
    from PIL import Image, ImageOps, ImageDraw, ImageFont
except ImportError:
    sys.exit("Pillow is required.  Install it with:  pip install Pillow")

# Optional: enable HEIC/HEIF (iPhone photos). Also rescues HEIC files renamed to
# .jpg, because format is detected from content, not extension.
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIC_OK = True
except ImportError:
    HEIC_OK = False

SUPPORTED_IN = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".heic", ".heif"}
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm"}
FORMAT_MAP = {
    "jpg": ("JPEG", ".jpg"),
    "jpeg": ("JPEG", ".jpg"),
    "png": ("PNG", ".png"),
    "webp": ("WEBP", ".webp"),
}
WM_POSITIONS = ["top-left", "top-right", "bottom-left", "bottom-right", "center"]


@dataclass
class Options:
    """Everything needed to process one image. Shared by the CLI and the GUI."""
    resize_mode: str = "none"          # none | fit | fill | exact | scale | max
    width: int = 1280
    height: int = 900
    scale: float = 50.0                # percent, for resize_mode == "scale"
    max_side: int = 1600               # px, for resize_mode == "max"
    out_format: str | None = None      # None = keep original, else jpg/png/webp
    quality: int = 90
    strip_exif: bool = False
    rename: str | None = None          # e.g. "photo_###"; None = keep names
    start: int = 1
    # watermark (logo takes priority over text if both are set)
    wm_logo: str | None = None
    wm_text: str | None = None
    wm_position: str = "bottom-right"
    wm_opacity: float = 0.6            # 0..1
    wm_scale: float = 0.18             # logo width as fraction of image width
    wm_margin: float = 0.03            # margin as fraction of the short side


# --------------------------------------------------------------------------- #
# Core operations
# --------------------------------------------------------------------------- #
def parse_size(text):
    """Parse '1280x900' -> (1280, 900)."""
    try:
        w, h = text.lower().split("x")
        return int(w), int(h)
    except Exception:
        raise argparse.ArgumentTypeError(f"Size must look like WIDTHxHEIGHT, e.g. 1280x900 (got '{text}')")


def gather_files(src, recursive=False):
    src = Path(src)
    it = src.rglob("*") if recursive else src.glob("*")
    return sorted(p for p in it if p.is_file() and p.suffix.lower() in SUPPORTED_IN)


def count_videos(src, recursive=False):
    src = Path(src)
    it = src.rglob("*") if recursive else src.glob("*")
    return sum(1 for p in it if p.is_file() and p.suffix.lower() in VIDEO_EXT)


def resize_image(img, opt: Options):
    mode = opt.resize_mode
    if mode == "fit":
        out = img.copy()
        out.thumbnail((opt.width, opt.height), Image.LANCZOS)   # keep aspect, no upscale past box
        return out
    if mode == "fill":
        return ImageOps.fit(img, (opt.width, opt.height), Image.LANCZOS)  # crop to fill, no distortion
    if mode == "exact":
        return img.resize((opt.width, opt.height), Image.LANCZOS)         # may distort aspect
    if mode == "scale":
        w = max(1, round(img.width * opt.scale / 100))
        h = max(1, round(img.height * opt.scale / 100))
        return img.resize((w, h), Image.LANCZOS)
    if mode == "max":
        out = img.copy()
        out.thumbnail((opt.max_side, opt.max_side), Image.LANCZOS)
        return out
    return img


def _load_font(size):
    for name in ("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _wm_xy(position, W, H, w, h, margin):
    table = {
        "top-left": (margin, margin),
        "top-right": (W - w - margin, margin),
        "bottom-left": (margin, H - h - margin),
        "bottom-right": (W - w - margin, H - h - margin),
        "center": ((W - w) // 2, (H - h) // 2),
    }
    return table.get(position, (W - w - margin, H - h - margin))


def apply_watermark(img, opt: Options):
    """Stamp a logo image (preferred) or a text watermark. Returns a new image."""
    if not opt.wm_logo and not opt.wm_text:
        return img
    base = img.convert("RGBA")
    W, H = base.size
    margin = max(1, int(min(W, H) * opt.wm_margin))
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    if opt.wm_logo:
        try:
            mark = Image.open(opt.wm_logo).convert("RGBA")
        except Exception:
            return img  # bad logo path -> leave image unchanged
        tw = max(1, int(W * opt.wm_scale))
        mark = mark.resize((tw, max(1, round(mark.height * tw / mark.width))), Image.LANCZOS)
        if opt.wm_opacity < 1.0:
            mark.putalpha(mark.split()[3].point(lambda v: int(v * opt.wm_opacity)))
        x, y = _wm_xy(opt.wm_position, W, H, mark.width, mark.height, margin)
        overlay.alpha_composite(mark, (x, y))
    else:
        draw = ImageDraw.Draw(overlay)
        font = _load_font(max(12, int(H * opt.wm_scale * 0.5)))
        bbox = draw.textbbox((0, 0), opt.wm_text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x, y = _wm_xy(opt.wm_position, W, H, tw, th, margin)
        a = int(255 * opt.wm_opacity)
        draw.text((x + 2, y + 2), opt.wm_text, font=font, fill=(0, 0, 0, a))       # shadow
        draw.text((x, y), opt.wm_text, font=font, fill=(255, 255, 255, a))

    return Image.alpha_composite(base, overlay)


def build_name(index, total, original: Path, pattern, out_ext):
    if not pattern:
        return original.stem + out_ext
    hashes = pattern.count("#")
    if hashes:
        stem = pattern.replace("#" * hashes, str(index).zfill(hashes))
    else:
        stem = f"{pattern}{str(index).zfill(len(str(total)))}"
    return stem + out_ext


def render(img, opt: Options):
    """Apply resize + watermark and return the finished RGB/RGBA image (no save).
    Used for the live preview and internally by process_image."""
    out = resize_image(img, opt)
    out = apply_watermark(out, opt)
    return out


def process_image(path, dst, opt: Options, index=1, total=1, dry_run=False):
    """Process a single file. Returns (out_name, (w, h)). Raises on failure."""
    path = Path(path)
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)     # honor camera rotation
        src_fmt = (img.format or "").upper()
        out_img = render(img, opt)

        if opt.out_format:
            pil_fmt, out_ext = FORMAT_MAP[opt.out_format]
        elif src_fmt in ("HEIF", "HEIC"):
            pil_fmt, out_ext = "JPEG", ".jpg"   # HEIC can't stay HEIC without extra libs
        else:
            pil_fmt, out_ext = None, path.suffix.lower()

        out_name = build_name(index, total, path, opt.rename, out_ext)
        out_path = Path(dst) / out_name

        save_kwargs = {}
        target_fmt = pil_fmt or src_fmt or "JPEG"
        if target_fmt in ("JPEG", "WEBP"):
            save_kwargs["quality"] = opt.quality
            save_kwargs["optimize"] = True
        if not opt.strip_exif:
            exif_bytes = img.info.get("exif")
            if exif_bytes and target_fmt in ("JPEG", "WEBP"):
                save_kwargs["exif"] = exif_bytes
        if target_fmt == "JPEG" and out_img.mode in ("RGBA", "P", "LA"):
            out_img = out_img.convert("RGB")     # JPEG has no alpha

        if not dry_run:
            Path(dst).mkdir(parents=True, exist_ok=True)
            out_img.save(out_path, format=pil_fmt, **save_kwargs)
        return out_name, (out_img.width, out_img.height)


# --------------------------------------------------------------------------- #
# Command-line interface
# --------------------------------------------------------------------------- #
def options_from_args(args) -> Options:
    opt = Options()
    if args.fit:
        opt.resize_mode = "fit"; opt.width, opt.height = args.fit
    elif args.fill:
        opt.resize_mode = "fill"; opt.width, opt.height = args.fill
    elif args.exact:
        opt.resize_mode = "exact"; opt.width, opt.height = args.exact
    elif args.scale:
        opt.resize_mode = "scale"; opt.scale = args.scale
    elif args.max_side:
        opt.resize_mode = "max"; opt.max_side = args.max_side
    opt.out_format = args.format
    opt.quality = args.quality
    opt.strip_exif = args.strip_exif
    opt.rename = args.rename
    opt.start = args.start
    opt.wm_logo = args.watermark_logo
    opt.wm_text = args.watermark_text
    opt.wm_position = args.wm_pos
    opt.wm_opacity = args.wm_opacity
    opt.wm_scale = args.wm_scale
    return opt


def main():
    ap = argparse.ArgumentParser(description="General-purpose batch image processor.")
    ap.add_argument("src", type=Path, help="Source folder")
    ap.add_argument("dst", type=Path, help="Output folder (created if missing)")

    g = ap.add_mutually_exclusive_group()
    g.add_argument("--fit", type=parse_size, metavar="WxH", help="Fit inside WxH, aspect preserved")
    g.add_argument("--fill", type=parse_size, metavar="WxH", help="Center-crop to fill WxH exactly")
    g.add_argument("--exact", type=parse_size, metavar="WxH", help="Force exact WxH (may distort)")
    g.add_argument("--scale", type=float, metavar="PCT", help="Scale by percent, e.g. 50")
    g.add_argument("--max-side", type=int, metavar="PX", help="Cap the longest side to PX")

    ap.add_argument("--format", choices=list(FORMAT_MAP), help="Convert output format")
    ap.add_argument("--quality", type=int, default=90, help="JPEG/WEBP quality 1-100 (default 90)")
    ap.add_argument("--strip-exif", action="store_true", help="Remove EXIF/metadata from output")
    ap.add_argument("--rename", metavar="PATTERN", help="Rename scheme, e.g. 'photo_###'")
    ap.add_argument("--start", type=int, default=1, help="Starting number for --rename")
    ap.add_argument("--recursive", action="store_true", help="Include sub-folders")
    ap.add_argument("--dry-run", action="store_true", help="Show what would happen; write nothing")

    ap.add_argument("--watermark-logo", metavar="FILE", help="PNG/logo to stamp on each image")
    ap.add_argument("--watermark-text", metavar="TEXT", help="Text watermark (used if no logo)")
    ap.add_argument("--wm-pos", choices=WM_POSITIONS, default="bottom-right", help="Watermark position")
    ap.add_argument("--wm-opacity", type=float, default=0.6, help="Watermark opacity 0-1 (default 0.6)")
    ap.add_argument("--wm-scale", type=float, default=0.18, help="Logo width as fraction of image (default 0.18)")
    args = ap.parse_args()

    if not args.src.is_dir():
        sys.exit(f"Source folder not found: {args.src}")

    opt = options_from_args(args)
    files = gather_files(args.src, args.recursive)
    if not files:
        sys.exit(f"No images found in {args.src}")

    total = len(files)
    ok = skipped = 0
    for i, path in enumerate(files, start=opt.start):
        try:
            out_name, (w, h) = process_image(path, args.dst, opt, index=i, total=total, dry_run=args.dry_run)
            tag = "[dry]" if args.dry_run else "  ok "
            print(f"{tag} {path.name}  ->  {out_name}  ({w}x{h})")
            ok += 1
        except Exception as e:
            print(f"  !!  {path.name}: {e}", file=sys.stderr)
            skipped += 1

    vids = count_videos(args.src, args.recursive)
    extra = f", {skipped} skipped" if skipped else ""
    extra += f", {vids} video(s) ignored" if vids else ""
    where = " (dry run — nothing written)" if args.dry_run else f" -> {args.dst}"
    print(f"\nDone. {ok}/{total} image(s) processed{extra}{where}.")


if __name__ == "__main__":
    main()
