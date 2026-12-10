"""Generates migration/corpus/generated/ (DQ-05: no user samples exist, so inputs are generated).

Run from anywhere: python migration/corpus/generated/generate.py
The output is committed; re-running rewrites the same files (fixed colours, no randomness).
Needs Pillow; JXR is written through WIC (Windows PowerShell 5.1) because Pillow has no JXR encoder.

  images/   one 64x48 asymmetric test picture per codec (BMP GIF ICO JPEG JXR PNG TIFF DDS WEBP),
            an animated GIF and WEBP, JPEG with EXIF orientation 1..8, one non-image with an image name
  config/   config.json variants: default, every key changed, malformed (not JSON, empty, truncated)
  folders/  folder layouts: natural-sort names, mixed extensions, unicode names, non-image files
            (the empty folder is created by the driver with --mkdir; git does not keep empty folders)
"""
import io
import json
import os
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 64, 48

DEFAULT_CONFIG = {
    "settings_resetpos": 0,
    "settings_resetzoom": 0,
    "checkerboard_color_1": [0.15999999642372131, 0.15999999642372131, 0.15999999642372131],
    "checkerboard_color_2": [0.10000000149011612, 0.10000000149011612, 0.10000000149011612],
    "bg_color": [0.15000000596046448, 0.15000000596046448, 0.15000000596046448, 0],
    "settings_autoplayGIFs": True,
    "settings_movementmag": 2,
    "settings_shiftslowmag": 9,
    "settings_movementinvert": False,
    "nearest_filtering": False,
    "pixel_grid": False,
    "settings_sort": True,
    "settings_sort_filepilot": True,
    "settings_exif": True,
    "settings_hide_status_fullscreen": False,
    "settings_start_in_fullscreen": False,
    "settings_dont_resize": False,
    "settings_selected_theme": 0,
    "settings_calculate_histograms": False,
    "settings_preview_thumbs": True,
    "settings_esc_to_quit": True,
    "settings_hide_status_with_gui": False,
    "settings_always_show_gui": False,
    "settings_newfilezoom": 0,
    "settings_copy_color_format": 0,
    "settings_copy_color_enclose_type": 0,
    "settings_copy_color_include_alpha": False,
    "settings_copy_color_normalize_rgb": False,
}

# the value each key is changed to in its own variant (differs from the default)
CHANGED = {
    "settings_resetpos": 1,
    "settings_resetzoom": 1,
    "checkerboard_color_1": [0.5, 0.25, 0.75],
    "checkerboard_color_2": [0.25, 0.5, 0.125],
    "bg_color": [0.5, 0.0, 0.0, 1],
    "settings_autoplayGIFs": False,
    "settings_movementmag": 5,
    "settings_shiftslowmag": 3,
    "settings_movementinvert": True,
    "nearest_filtering": True,
    "pixel_grid": True,
    "settings_sort": False,
    "settings_sort_filepilot": False,
    "settings_exif": False,
    "settings_hide_status_fullscreen": True,
    "settings_start_in_fullscreen": True,
    "settings_dont_resize": True,
    "settings_selected_theme": 1,
    "settings_calculate_histograms": True,
    "settings_preview_thumbs": False,
    "settings_esc_to_quit": False,
    "settings_hide_status_with_gui": True,
    "settings_always_show_gui": True,
    "settings_newfilezoom": 1,
    "settings_copy_color_format": 1,
    "settings_copy_color_enclose_type": 1,
    "settings_copy_color_include_alpha": True,
    "settings_copy_color_normalize_rgb": True,
}


def picture(seed=0):
    """Four colour quadrants, a white diagonal and an 'F'-like mark in the top-left: every flip or
    rotation of it is visible."""
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    cols = [(220, 40, 40), (40, 200, 60), (50, 70, 230), (240, 210, 40)]
    cols = cols[seed % 4:] + cols[:seed % 4]
    d.rectangle([0, 0, W // 2 - 1, H // 2 - 1], fill=cols[0])
    d.rectangle([W // 2, 0, W - 1, H // 2 - 1], fill=cols[1])
    d.rectangle([0, H // 2, W // 2 - 1, H - 1], fill=cols[2])
    d.rectangle([W // 2, H // 2, W - 1, H - 1], fill=cols[3])
    d.line([0, 0, W - 1, H - 1], fill=(255, 255, 255))
    d.rectangle([4, 4, 6, 20], fill=(0, 0, 0))
    d.rectangle([4, 4, 16, 6], fill=(0, 0, 0))
    d.rectangle([4, 11, 12, 13], fill=(0, 0, 0))
    return im


def rgba_picture():
    im = picture().convert("RGBA")
    px = im.load()
    for y in range(H):
        for x in range(W):
            r, g, b, _ = px[x, y]
            px[x, y] = (r, g, b, 255 if x < W // 2 else 128)
    return im


def write(rel, data):
    p = os.path.join(HERE, rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(p, mode, **({} if mode == "wb" else {"newline": "\n", "encoding": "utf-8"})) as f:
        f.write(data)


def save_image(rel, im, fmt, **kw):
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    write(rel, buf.getvalue())


def jxr(rel, png_rel):
    src = os.path.join(HERE, png_rel.replace("/", os.sep))
    dst = os.path.join(HERE, rel.replace("/", os.sep))
    ps = (
        "Add-Type -AssemblyName PresentationCore;"
        "$f=[System.IO.File]::OpenRead('%s');"
        "$d=[System.Windows.Media.Imaging.BitmapDecoder]::Create($f,'PreservePixelFormat','OnLoad');"
        "$e=New-Object System.Windows.Media.Imaging.WmpBitmapEncoder;"
        "$e.Frames.Add($d.Frames[0]);"
        "$o=[System.IO.File]::Create('%s');$e.Save($o);$o.Close();$f.Close()" % (src, dst)
    )
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], check=True)


def images():
    base = picture()
    save_image("images/base.bmp", base, "BMP")
    save_image("images/base.png", base, "PNG")
    save_image("images/base.jpg", base, "JPEG", quality=90, subsampling=0)
    save_image("images/base.gif", base, "GIF")
    save_image("images/base.tif", base, "TIFF")
    save_image("images/base.webp", base, "WEBP", lossless=True)
    save_image("images/base.ico", base.resize((48, 48)), "ICO", sizes=[(48, 48)])
    save_image("images/alpha.png", rgba_picture(), "PNG")
    save_image("images/alpha.webp", rgba_picture(), "WEBP", lossless=True)
    save_image("images/lossy.webp", base, "WEBP", quality=80)
    try:
        save_image("images/base.dds", rgba_picture(), "DDS")
    except Exception as e:  # Pillow without DDS saving
        sys.stderr.write("DDS skipped: %s\n" % e)
    jxr("images/base.jxr", "images/base.png")
    frames = [picture(i) for i in range(4)]
    frames[0].save(os.path.join(HERE, "images", "anim.gif"), save_all=True, append_images=frames[1:], duration=200, loop=0)
    buf = io.BytesIO()
    frames[0].save(buf, "WEBP", save_all=True, append_images=frames[1:], duration=200, loop=0, lossless=True)
    write("images/anim.webp", buf.getvalue())
    for o in range(1, 9):
        exif = Image.Exif()
        exif[0x0112] = o
        save_image("images/exif%d.jpg" % o, base, "JPEG", quality=90, subsampling=0, exif=exif.tobytes())
    write("images/notimage.png", b"this is not a PNG file\n")


def configs():
    def dump(d):
        return json.dumps(d, indent="\t")

    write("config/default.json", dump(DEFAULT_CONFIG))
    for k, v in CHANGED.items():
        d = dict(DEFAULT_CONFIG)
        d[k] = v
        write("config/key_%s.json" % k, dump(d))
    write("config/malformed_text.json", "this is not json\n")
    write("config/malformed_empty.json", "")
    write("config/malformed_truncated.json", dump(DEFAULT_CONFIG)[:300])
    write("config/partial.json", dump({"nearest_filtering": True, "settings_sort": False}))
    write("config/unknown_keys.json", dump({"unknown_key": 1, "settings_resetpos": 1}))
    # GIF and WEBP load through the animation path, whose start zoom races the window setup under the
    # default settings_resetzoom 0; fit-in zoom (resetzoom 1) on load makes their screenshots reproducible.
    for name, extra in [("fit", {}), ("fit_paused", {"settings_autoplayGIFs": False})]:
        d = dict(DEFAULT_CONFIG, settings_resetzoom=1, **extra)
        write("config/%s.json" % name, dump(d))
    # Starting in fullscreen under settings_resetzoom 0 shows the image at one of two zooms (C++ race between
    # the first image scale and the fullscreen resize, seen 400% vs 442%); 100% zoom (resetzoom 4) is
    # reproducible, so the startup-fullscreen screenshot uses it.
    write("config/fullscreen_zoom100.json",
          dump(dict(DEFAULT_CONFIG, settings_start_in_fullscreen=True, settings_resetzoom=4)))


def folders():
    png = lambda n: save_image(n, picture(len(n) % 4), "PNG")
    for n in ("img1", "img2", "img10", "img11", "Img3", "img02"):
        png("folders/natural/%s.png" % n)
    mixed = "folders/mixed/"
    save_image(mixed + "a.png", picture(0), "PNG")
    save_image(mixed + "b.jpg", picture(1), "JPEG", quality=90)
    save_image(mixed + "c.bmp", picture(2), "BMP")
    save_image(mixed + "d.gif", picture(3), "GIF")
    save_image(mixed + "e.webp", picture(0), "WEBP", lossless=True)
    save_image(mixed + "f.tif", picture(1), "TIFF")
    write(mixed + "g.txt", "not an image\n")
    write(mixed + "h.json", "{}\n")
    for i, n in enumerate(("\u00e9t\u00e9.png", "\u65e5\u672c\u8a9e.png", "\u0436\u0443\u043a.png", "plain.png", "emoji \u263a.png")):
        save_image("folders/unicode/" + n, picture(i), "PNG")
    write("folders/nonimages/readme.txt", "no images here\n")
    write("folders/nonimages/data.bin", b"\x00\x01\x02\x03")
    save_image("folders/single/only.png", picture(2), "PNG")


def main():
    for d in ("images", "config", "folders"):
        shutil.rmtree(os.path.join(HERE, d), ignore_errors=True)
    images()
    configs()
    folders()


if __name__ == "__main__":
    main()
