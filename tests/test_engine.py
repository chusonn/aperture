#!/usr/bin/env python3
"""Tests for the batch image engine. Run with:  pytest tests/  (or  py tests/test_engine.py)"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw
import batch_images as engine

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HAVE_HEIC = True
except ImportError:
    HAVE_HEIC = False


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _img(w, h, color=(120, 90, 70)):
    return Image.new("RGB", (w, h), color)


def _logo():
    lg = Image.new("RGBA", (400, 150), (0, 0, 0, 0))
    ImageDraw.Draw(lg).rounded_rectangle([0, 0, 399, 149], radius=20, fill=(255, 255, 255, 220))
    return lg


# --------------------------------------------------------------------------- #
# resize modes
# --------------------------------------------------------------------------- #
def test_fit_preserves_aspect_within_box():
    opt = engine.Options(resize_mode="fit", width=1280, height=900)
    out = engine.resize_image(_img(4000, 3000), opt)
    assert out.size == (1200, 900)               # 4:3 fit inside 1280x900


def test_fill_matches_box_exactly():
    opt = engine.Options(resize_mode="fill", width=1280, height=900)
    out = engine.resize_image(_img(4000, 3000), opt)
    assert out.size == (1280, 900)


def test_exact_forces_size():
    opt = engine.Options(resize_mode="exact", width=800, height=800)
    out = engine.resize_image(_img(4000, 3000), opt)
    assert out.size == (800, 800)


def test_scale_percent():
    opt = engine.Options(resize_mode="scale", scale=25)
    out = engine.resize_image(_img(4000, 3000), opt)
    assert out.size == (1000, 750)


def test_max_side_caps_longest():
    opt = engine.Options(resize_mode="max", max_side=1000)
    out = engine.resize_image(_img(4000, 3000), opt)
    assert max(out.size) == 1000


# --------------------------------------------------------------------------- #
# rename
# --------------------------------------------------------------------------- #
def test_build_name_hash_padding():
    assert engine.build_name(1, 12, Path("x.jpg"), "photo_###", ".jpg") == "photo_001.jpg"
    assert engine.build_name(42, 100, Path("x.jpg"), "img-##", ".png") == "img-42.png"


def test_build_name_keep_original():
    assert engine.build_name(1, 1, Path("Kitchen.JPG"), None, ".jpg") == "Kitchen.jpg"


# --------------------------------------------------------------------------- #
# watermark
# --------------------------------------------------------------------------- #
def test_watermark_logo_changes_pixels(tmp_path):
    logo_path = tmp_path / "logo.png"
    _logo().save(logo_path)
    opt = engine.Options(wm_logo=str(logo_path), wm_position="bottom-right", wm_opacity=1.0, wm_scale=0.3)
    base = _img(1000, 800)
    out = engine.apply_watermark(base, opt).convert("RGB")
    assert out.getpixel((10, 10)) == base.getpixel((10, 10))     # top-left untouched
    assert out.getpixel((950, 770)) != base.getpixel((950, 770)) # corner stamped


def test_watermark_noop_when_disabled():
    base = _img(500, 500)
    assert engine.apply_watermark(base, engine.Options()) is base


# --------------------------------------------------------------------------- #
# end-to-end process_image
# --------------------------------------------------------------------------- #
def test_process_image_writes_jpeg(tmp_path):
    src = tmp_path / "a.jpg"
    _img(4000, 3000).save(src)
    opt = engine.Options(resize_mode="fit", width=1280, height=900, out_format="jpg", rename="photo_###")
    name, size = engine.process_image(src, tmp_path / "out", opt, index=1, total=1)
    assert name == "photo_001.jpg"
    assert size == (1200, 900)
    assert (tmp_path / "out" / name).exists()


def test_strip_exif_removes_metadata(tmp_path):
    src = tmp_path / "a.jpg"
    exif = Image.Exif(); exif[0x010F] = "TestCam"
    _img(1000, 800).save(src, exif=exif)
    out_dir = tmp_path / "out"
    engine.process_image(src, out_dir, engine.Options(out_format="jpg", strip_exif=True), 1, 1)
    assert len(Image.open(out_dir / "a.jpg").getexif()) == 0


def test_heic_renamed_as_jpg_is_decoded(tmp_path):
    if not HAVE_HEIC:
        print("SKIP heic test (pillow-heif not installed)")
        return
    src = tmp_path / "bedroom.jpg"          # HEIC content, .jpg name
    _img(4032, 3024).save(src, format="HEIF")
    with open(src, "rb") as f:
        assert f.read(12)[4:8] == b"ftyp"    # confirm it really is HEIC
    out_dir = tmp_path / "out"
    name, _ = engine.process_image(src, out_dir, engine.Options(resize_mode="fit", width=1280, height=900), 1, 1)
    with open(out_dir / name, "rb") as f:
        assert f.read(3) == b"\xff\xd8\xff"  # output is a real JPEG


# --------------------------------------------------------------------------- #
# allow running directly without pytest
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import tempfile, traceback
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    passed = failed = 0
    for name, fn in tests:
        try:
            if "tmp_path" in fn.__code__.co_varnames[:fn.__code__.co_argcount]:
                with tempfile.TemporaryDirectory() as d:
                    fn(Path(d))
            else:
                fn()
            print(f"  PASS  {name}"); passed += 1
        except Exception:
            print(f"  FAIL  {name}"); traceback.print_exc(); failed += 1
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
