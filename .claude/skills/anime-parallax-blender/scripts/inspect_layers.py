"""Check PNG layers received for a parallax scene and (optionally) draft scene.json.

Usage:
    python inspect_layers.py LAYER_DIR                 report only
    python inspect_layers.py LAYER_DIR --write-scene [--resolution 1080x1920] [--duration 8]
                                                       also write LAYER_DIR/scene.json

Layers are taken in file-name order = back to front, so name them
00_sky.png, 10_mountains.png, 20_city.png, 90_foreground.png ...

This script only reports. A flat-colour background can be removed with
cut_layers.py key; anything else wrong means asking for the image again.
"""
import json
import os
import sys

from PIL import Image
import numpy as np


def inspect(path):
    im = Image.open(path)
    info = {"file": os.path.basename(path), "size": list(im.size), "mode": im.mode, "problems": []}
    rgba = np.array(im.convert("RGBA"))
    a = rgba[:, :, 3]
    has_alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
    info["transparent_pct"] = round(float((a < 13).mean()) * 100, 1)
    info["opaque"] = not has_alpha or info["transparent_pct"] < 0.5
    info["edges_touching"] = [n for n, strip in (("left", a[:, 0]), ("right", a[:, -1]),
                                                 ("top", a[0, :]), ("bottom", a[-1, :])) if (strip > 5).any()]
    if info["opaque"]:
        # Did a "transparent" request come back with a painted background?
        # Look at how much of the picture is plain light grey / white.
        rgb = rgba[::4, ::4, :3].reshape(-1, 3).astype(int)
        light_grey = (np.abs(rgb - rgb.mean(axis=1, keepdims=True)).max(axis=1) < 6) & (rgb.min(axis=1) > 150)
        white = light_grey & (rgb.min(axis=1) > 240)
        other = light_grey & ~white
        if white.mean() > 0.2 and other.mean() > 0.1:
            info["background_guess"] = "checkerboard"   # white squares + grey squares
        elif white.mean() > 0.25:
            info["background_guess"] = "white"
        elif other.mean() > 0.25 and len(np.unique(rgb[other][:, 0] // 12)) >= 2:
            info["background_guess"] = "checkerboard"   # two greys
    return info


def main():
    argv = sys.argv[1:]
    res, duration = [1920, 1080], 6
    if "--resolution" in argv:
        res = [int(v) for v in argv.pop(argv.index("--resolution") + 1).lower().split("x")]
    if "--duration" in argv:
        duration = float(argv.pop(argv.index("--duration") + 1))
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    d = args[0]
    # names starting with "_" are helper files (depth maps, previews), not layers
    files = sorted(f for f in os.listdir(d) if f.lower().endswith(".png") and not f.startswith("_")
                   and "_still_" not in f and not f.endswith("_flat.png"))
    if not files:
        sys.exit("no PNG files in " + d)
    infos = [inspect(os.path.join(d, f)) for f in files]
    bad = False
    for i, info in enumerate(infos):
        role = "background" if i == 0 else "layer"
        print("%-32s %5dx%-5d %-5s transparent %5.1f%%  touches: %s"
              % (info["file"][:32], info["size"][0], info["size"][1], info["mode"], info["transparent_pct"],
                 ",".join(info["edges_touching"]) or "-"))
        if i == 0 and not info["opaque"]:
            info["problems"].append("the backmost layer has transparent pixels: the frame will show holes. "
                                    "Ask for a fully painted background.")
        if i > 0 and info["opaque"]:
            guess = info.get("background_guess")
            why = {"white": "it has a white background", "checkerboard": "it has a FAKE painted checkerboard"}.get(
                guess, "it has no transparency")
            info["problems"].append("this %s must have a transparent background but %s. "
                                    "A flat colour can be removed with cut_layers.py key; otherwise ask "
                                    "for it again with a real transparent background (PNG)." % (role, why))
        for p in info["problems"]:
            bad = True
            print("   PROBLEM:", p)
    sizes = {tuple(i["size"]) for i in infos}
    if len(sizes) > 1:
        print("note: layers have different sizes %s. Each is centred on the canvas of the first layer;"
              " use 'scale' and 'offset' per layer, then check with --flat." % sorted(sizes))
    if "--write-scene" in sys.argv:
        n = len(infos)
        far, near = 400.0, 12.0
        layers = []
        for i, info in enumerate(infos):
            depth = far * (near / far) ** (i / (n - 1)) if n > 1 else far
            layers.append({"image": info["file"], "depth": round(depth, 1)})
        spec = {"output": "out/parallax.mp4", "resolution": res, "fps": 24, "duration": duration,
                "focal_mm": 35, "canvas": infos[0]["size"], "layers": layers,
                "camera": {"move": "truck", "amount": "auto", "ease": "ease_in_out"}}
        out = os.path.join(d, "scene.json")
        if os.path.exists(out):
            sys.exit("scene.json already exists, not overwriting: " + out)
        with open(out, "w") as f:
            json.dump(spec, f, indent=2)
        print("wrote", out)
        if bad:
            print("scene.json was drafted, but do not deliver a video until the problems above are fixed.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
