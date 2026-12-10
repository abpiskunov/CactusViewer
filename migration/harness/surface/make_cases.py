"""Writes migration/corpus/surface/cases.jsonl. Every case runs the driver (see driver.py)."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "corpus", "surface", "cases.jsonl")

cases = []


def case(cid, args, steps, size=True):
    cases.append({"id": cid, "args": (["--size", "700x800"] if size else []) + args + ["--steps", ";".join(steps)], "timeout": 150 if any(s.startswith("savedialog") for s in steps) else 60})


def open_img(cid, rel, extra=None, config=None):
    name = os.path.basename(rel)
    args = ["--stage", rel]
    if config:
        args += ["--config", config]
    args += ["--open", name]
    case(cid, args, ["settle", "title", "shot:main", "close"] if extra is None else extra)


# GIF and WEBP start at a racy zoom under the default config (see generate.py): they load with fit-in zoom.
FIT = "config/fit.json"
for ext in ["bmp", "png", "jpg", "gif", "tif", "webp", "ico", "dds", "jxr"]:
    open_img("codec-" + ext, "images/base." + ext, config=FIT if ext in ("gif", "webp") else None)
open_img("alpha-png", "images/alpha.png")
open_img("alpha-webp", "images/alpha.webp", config=FIT)
open_img("lossy-webp", "images/lossy.webp", config=FIT)
open_img("not-an-image", "images/notimage.png")
for n, s in [("gif", "anim.gif"), ("webp", "anim.webp")]:
    open_img("anim-" + n + "-paused", "images/" + s, config="config/fit_paused.json")
for i in range(1, 9):
    open_img("exif-%d" % i, "images/exif%d.jpg" % i)

case("no-argument", [], ["wait:800", "title", "shot:main", "close"])
case("empty-folder", ["--mkdir", "empty", "--open", "empty"], ["wait:800", "title", "shot:main", "close"])
for f in ["natural", "mixed", "unicode", "nonimages", "single"]:
    first = {"natural": "img1.png", "mixed": "a.png", "unicode": None, "nonimages": None, "single": "only.png"}[f]
    target = f + "/" + first if first else f
    steps = ["settle", "title"] + ["key:right;wait:300;title"] * 5 + ["key:left;wait:300;title", "shot:main", "close"]
    steps = ";".join(steps).split(";")
    case("folder-" + f, ["--stage", "folders/" + f + ":" + f, "--open", target], steps)

for k in ["default", "malformed_text", "malformed_empty", "malformed_truncated", "partial", "unknown_keys"]:
    open_img("config-" + k, "images/base.png", config="config/" + k + ".json")
case("config-missing", ["--stage", "images/base.png", "--open", "base.png"], ["settle", "title", "shot:main", "close"])

import glob
for p in sorted(glob.glob(os.path.join(HERE, "..", "..", "corpus", "generated", "config", "key_*.json"))):
    name = os.path.basename(p)[:-5]
    if name == "key_settings_autoplayGIFs":
        continue
    # starting fullscreen under resetzoom 0 shows the image at one of two zoom levels (C++ race with the
    # fullscreen switch): this case records title, config and exit; startup-fullscreen below has the screenshot
    extra = ["settle", "title", "close"] if name == "key_settings_start_in_fullscreen" else None
    open_img("config-" + name, "images/base.png", extra=extra, config="config/" + name + ".json")

# Startup in fullscreen at 100% zoom (reproducible). No --size: the window is the screen, as the application sets it.
case("startup-fullscreen", ["--stage", "images/base.png", "--config", "config/fullscreen_zoom100.json", "--open", "base.png"],
     ["settle", "title", "shot:main", "close"], size=False)

base = ["--stage", "images/base.png", "--open", "base.png"]
case("key-f11", base, ["settle", "key:f11", "wait:800", "shot:full", "key:f11", "wait:800", "shot:back", "close"])
case("key-f-fit", base, ["settle", "key:f", "wait:300", "shot:f", "close"])
case("key-g", base, ["settle", "key:g", "wait:1500", "shot:g", "close"])
case("key-tab-panel", base, ["settle", "key:tab", "wait:300", "shot:tab", "close"])
case("crop-mode", base, ["settle", "key:c", "wait:1500", "drag:200,200,450,450", "wait:1500", "shot:crop", "close"])
case("wheel-zoom", base, ["settle", "wheel:3", "wait:300", "shot:zoom-in", "wheel:-6", "wait:300", "shot:zoom-out", "close"])
case("drag-pan", base, ["settle", "wheel:4", "wait:300", "drag:350,400,250,300", "wait:300", "shot:pan", "close"])
SAVE_CLICK = ["settle", "move:350,700", "settle", "move:145,695", "settle", "click:145,695"]  # settle: bar fully shown
case("save-as-default", base, SAVE_CLICK + ["savedialog:0:saved.dat", "wait:800", "close"])
for idx, ext in [(2, "png"), (3, "tif"), (4, "dds")]:
    case("save-as-" + ext, base, SAVE_CLICK + ["savedialog:%d:saved.%s" % (idx, ext), "wait:800", "close"])
case("copy-ctrl-c", base, ["settle", "key:ctrl+c", "wait:500", "clip:copy", "close"])
case("copy-then-keys", base, ["settle", "key:ctrl+c", "wait:500", "clip:copy", "key:right", "wait:300", "key:f", "wait:300", "shot:after", "close"])
case("rotate-right", base, ["settle", "move:350,700", "wait:400", "move:570,627", "wait:300", "click:570,627", "wait:300", "shot:rot", "close"])

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", newline="\n") as f:
    for c in cases:
        f.write(json.dumps(c, separators=(",", ":")) + "\n")
print(len(cases), "cases")
