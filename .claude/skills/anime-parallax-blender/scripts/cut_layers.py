"""Cut one finished illustration into parallax layers.

Usage:
    python cut_layers.py split IMAGE --out DIR [options]
    python cut_layers.py key   IMAGE --out FILE.png [--color auto|#RRGGBB] [--tolerance 40]
    python cut_layers.py defringe LAYER.png --out FILE.png [--shrink 1]
    python cut_layers.py align LAYER.png REFERENCE.png [--scale-min 0.15 --scale-max 1.2]

split  Estimates depth, cuts the main subject(s) with a matting model, slices
       the rest into depth bands, fills what each layer hides, and writes
       numbered RGBA layers + per-layer depth maps + scene.json + a preview.
       Options:
         --bands N            depth bands besides the subject (default 3)
         --thresholds a,b     band limits on the 0..1 nearness map (0 = far,
                              1 = near) instead of automatic ones
         --no-subject         do not cut a separate subject layer
         --plate FILE         a clean plate: the same scene without the subject.
                              Scenery bands are then cut from the plate and
                              only the subject from IMAGE (best quality)
         --fill inpaint|none  how to fill hidden areas (default inpaint)
         --resolution WxH     for scene.json (default 1920x1080)
         --duration S         for scene.json (default 6)

key    Removes a flat background colour (white, green, magenta...) from an
       element that was meant to be transparent.

defringe  Cleans coloured halos (red/yellow/white rims) on the outline of an
          RGBA layer that is already separated.
align     Finds where a separately generated element (a character redrawn
          bigger, on its own canvas) sits in the original picture, and prints
          the scale/offset for scene.json.

Models are downloaded on first use (GitHub releases) and run on CPU.
Needs: pip install "rembg[cpu]" pillow numpy   (brings onnxruntime, opencv, pymatting)
"""
import json
import os
import sys
import urllib.request

import cv2
import numpy as np
from PIL import Image

DEPTH_URL = "https://github.com/fabio-sim/Depth-Anything-ONNX/releases/download/v2.0.0/depth_anything_v2_vitb.onnx"
CACHE = os.path.join(os.path.expanduser("~"), ".cache", "anime-parallax")
FAR, NEAR = 400.0, 12.0   # scene depth given to the farthest / nearest pixel


# --------------------------------------------------------------------------
# models
# --------------------------------------------------------------------------
def nearness_map(rgb):
    """Depth Anything V2 -> float map, 0 = far, 1 = near, same size as the image."""
    import onnxruntime as ort
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, os.path.basename(DEPTH_URL))
    if not os.path.exists(path):
        print("downloading depth model (370 MB, once)...")
        urllib.request.urlretrieve(DEPTH_URL, path + ".part")
        os.replace(path + ".part", path)
    sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
    h, w = rgb.shape[:2]
    x = cv2.resize(rgb, (518, 518), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255
    x = ((x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]).transpose(2, 0, 1)[None].astype(np.float32)
    d = sess.run(None, {sess.get_inputs()[0].name: x})[0].squeeze()
    d = (d - d.min()) / max(1e-6, d.max() - d.min())
    return cv2.resize(d, (w, h), interpolation=cv2.INTER_CUBIC).clip(0, 1)


def subject_matte(pil_rgb):
    """Soft alpha (0..1) of the salient subject(s). birefnet-general gave the cleanest anime edges."""
    from rembg import new_session, remove
    mask = remove(pil_rgb, session=new_session("birefnet-general"), only_mask=True)
    return np.asarray(mask.convert("L"), dtype=np.float32) / 255


# --------------------------------------------------------------------------
# image helpers
# --------------------------------------------------------------------------
def refine_alpha(rgb, hard, band=6):
    """Snap a blobby mask to the picture's own edges with closed-form matting in a thin band."""
    from pymatting import estimate_alpha_cf
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (band * 2 + 1, band * 2 + 1))
    sure_fg = cv2.erode(hard, k)
    sure_bg = 1 - cv2.dilate(hard, k)
    trimap = np.full(hard.shape, 0.5)
    trimap[sure_fg > 0] = 1.0
    trimap[sure_bg > 0] = 0.0
    if not ((trimap == 1).any() and (trimap == 0).any()):
        return hard.astype(np.float32)
    try:
        return estimate_alpha_cf(rgb.astype(np.float64) / 255, trimap).astype(np.float32).clip(0, 1)
    except Exception as e:  # matting can fail on degenerate masks: keep a feathered mask
        print("   matting skipped:", str(e)[:80])
        return cv2.GaussianBlur(hard.astype(np.float32), (0, 0), 1.2)


def clean_colour(rgb, alpha):
    """Remove the old background tint from semi-transparent edge pixels (anti-halo)."""
    from pymatting import estimate_foreground_ml
    fg = estimate_foreground_ml(rgb.astype(np.float64) / 255, alpha.astype(np.float64))
    return (fg.clip(0, 1) * 255).astype(np.uint8)


def inpaint(img, hole, radius=5):
    """Classical (non-generative) fill: pulls surrounding colours into the hole.
    Done at reduced size: only a thin fringe of it is ever revealed."""
    h, w = hole.shape
    # Grow the hole a few pixels first: the soft outline of whatever was cut
    # away would otherwise be smeared into the fill as a dark halo.
    hole = cv2.dilate(hole.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    s = min(1.0, 1024 / max(h, w))
    small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    m = cv2.resize(hole.astype(np.uint8) * 255, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST)
    filled = cv2.inpaint(small, m, radius, cv2.INPAINT_TELEA)
    filled = cv2.resize(filled, (w, h), interpolation=cv2.INTER_CUBIC)
    out = img.copy()
    out[hole] = filled[hole]
    return out


def auto_thresholds(near, weight, n):
    """Pick band limits where the nearness histogram has its emptiest valleys (depth gaps)."""
    hist, _ = np.histogram(near[weight > 0.5], bins=64, range=(0, 1))
    hist = np.convolve(hist.astype(float), np.ones(5) / 5, mode="same")
    total = hist.sum()
    cuts = []
    for _ in range(n - 1):
        best, best_score = None, None
        for i in range(3, 61):
            t = (i + 0.5) / 64
            if any(abs(t - c) < 0.12 for c in cuts):
                continue
            edges = sorted(cuts + [t])
            lo = max([c for c in [0.0] + cuts if c < t])
            hi = min([c for c in cuts + [1.0] if c > t])
            left = hist[int(lo * 64):i + 1].sum() / total
            right = hist[i + 1:int(hi * 64)].sum() / total
            if left < 0.02 or right < 0.02:      # a band must hold at least 2% of the picture
                continue
            score = hist[i] / total
            if best_score is None or score < best_score:
                best, best_score = t, score
        if best is None:
            break
        cuts.append(best)
    return sorted(cuts)


def to_scene_depth(near):
    """Nearness (affine inverse depth) -> scene distance, FAR for 0 and NEAR for 1."""
    inv = 1 / FAR + np.clip(near, 0, 1) * (1 / NEAR - 1 / FAR)
    return 1 / inv


def save_rgba(path, rgb, alpha):
    Image.fromarray(np.dstack([rgb, (alpha.clip(0, 1) * 255).astype(np.uint8)]), "RGBA").save(path)


# --------------------------------------------------------------------------
# split
# --------------------------------------------------------------------------
def split(image, out, bands=3, thresholds=None, use_subject=True, plate=None, fill="inpaint",
          resolution=(1920, 1080), duration=6):
    os.makedirs(out, exist_ok=True)
    pil = Image.open(image).convert("RGB")
    rgb = np.asarray(pil)
    h, w = rgb.shape[:2]
    print("image %dx%d" % (w, h))

    # With a clean plate (the same scene without the subject) the scenery
    # bands are cut from the plate, where nothing is missing behind the
    # subject; only the subject itself is cut from the original.
    band_rgb = rgb
    if plate:
        band_rgb = np.asarray(Image.open(plate).convert("RGB").resize((w, h), Image.LANCZOS))
    print("estimating depth...")
    near = nearness_map(band_rgb)
    Image.fromarray((near * 255).astype(np.uint8)).save(os.path.join(out, "_depth.png"))

    subject = np.zeros((h, w), np.float32)
    if use_subject:
        print("cutting the subject (about a minute on CPU)...")
        subject = subject_matte(pil)
        if (subject > 0.5).mean() < 0.005:
            print("   no clear subject found: continuing with depth bands only")
            subject[:] = 0
    rest = np.ones((h, w)) if plate else 1 - (subject > 0.5)

    if thresholds is None:
        thresholds = auto_thresholds(near, rest, bands)
    print("band limits (nearness 0..1):", ", ".join("%.2f" % t for t in thresholds))
    limits = [0.0] + list(thresholds) + [1.0001]

    # Hard band masks, far -> near, subject pixels excluded.
    hard = []
    for i in range(len(limits) - 1):
        m = ((near >= limits[i]) & (near < limits[i + 1]) & (rest > 0)).astype(np.uint8)
        hard.append(m)

    # Give the subject its own layer, ordered by the nearness of the ground it stands on.
    layers = []   # dicts: name, alpha (soft), near_value (for ordering/scene depth)
    names = {1: ["fundo"], 2: ["fundo", "frente"], 3: ["fundo", "meio", "frente"]}.get(
        len(hard), ["fundo"] + ["plano%d" % i for i in range(1, len(hard) - 1)] + ["frente"])
    for i, m in enumerate(hard):
        if m.mean() < 0.002:
            continue
        layers.append({"name": names[i], "hard": m, "kind": "band", "order": i,
                       "near": float(np.median(near[m > 0]))})
    if subject.max() > 0:
        ys, xs = np.where(subject > 0.5)
        foot = ys >= np.percentile(ys, 97)                 # lowest rows of the subject = contact with ground
        s_near = float(np.median(near[ys[foot], xs[foot]]))
        # The subject goes right in front of the band it stands on (the band
        # whose limits contain the nearness at its feet), never behind it.
        stand = max(i for i in range(len(limits) - 1) if limits[i] <= s_near)
        layers.append({"name": "sujeito", "alpha": subject, "kind": "subject", "near": s_near,
                       "order": stand + 0.5})
    layers.sort(key=lambda L: L["order"])

    print("refining edges...")
    for L in layers:
        if L["kind"] == "band" and L["name"] != "fundo":
            L["alpha"] = refine_alpha(band_rgb, L["hard"]) * (1 if plate else 1 - subject)
        elif L["kind"] == "band":
            L["alpha"] = L["hard"].astype(np.float32)

    spec_layers, written = [], []
    n = len(layers)
    for idx, L in enumerate(layers):
        # everything in front of this layer hides part of it
        front = np.zeros((h, w), np.float32)
        for M in layers[idx + 1:]:
            if plate and M["kind"] == "subject":
                continue      # the plate already shows what is behind the subject
            front = np.maximum(front, M["alpha"])
        hidden = front > 0.05
        alpha = L["alpha"].copy()
        colour = (rgb if L["kind"] == "subject" else band_rgb).copy()
        layer_near = near.copy()
        own = alpha > 0.5

        if idx == 0:
            # back layer must be opaque: fill everything that is not its own
            hole = ~own
            if fill == "inpaint" and hole.any():
                colour = inpaint(band_rgb, hole, 7)
            alpha = np.ones((h, w), np.float32)
            layer_near = inpaint((near * 255).astype(np.uint8), ~own, 3).astype(np.float32) / 255
        else:
            if L["kind"] == "band" and fill == "inpaint" and hidden.any():
                # continue this layer underneath what stands in front of it
                known = own | (~hidden)
                colour = inpaint(band_rgb, hidden & ~own, 5)
                a8 = inpaint((np.where(known, alpha, 0) * 255).astype(np.uint8), hidden & ~own, 5)
                alpha = np.where(hidden & ~own, (a8.astype(np.float32) / 255 > 0.5).astype(np.float32), alpha)
                alpha = np.where(hidden & ~own, cv2.GaussianBlur(alpha, (0, 0), 1.5), alpha)
            else:
                colour = clean_colour(colour, alpha)
            # depth of this layer, extended beyond its own outline so the relief has no cliffs
            layer_near = inpaint((near * 255).astype(np.uint8), ~own, 3).astype(np.float32) / 255

        stem = "%02d_%s" % (int(round(idx * 90 / max(1, n - 1))), L["name"])
        save_rgba(os.path.join(out, stem + ".png"), colour, alpha)
        written.append(stem + ".png")

        entry = {"image": stem + ".png"}
        vis = alpha > 0.5
        d = to_scene_depth(layer_near)
        if L["kind"] == "subject":
            entry["depth"] = round(float(to_scene_depth(np.array(L["near"]))), 1)   # flat card at foot depth
        else:
            d_near, d_far = float(np.percentile(d[vis], 2)), float(np.percentile(d[vis], 98))
            if d_far / d_near > 1.25:
                # layer spans real depth (ground, hills): give it relief instead of a flat card
                g = ((d_far - d) / (d_far - d_near)).clip(0, 1)
                g = cv2.GaussianBlur(g.astype(np.float32), (0, 0), 3)
                Image.fromarray((g * 65535).astype(np.uint16)).save(os.path.join(out, "_" + stem + "_depth.png"))
                entry.update({"depth": round(d_far, 1), "depth_map": "_" + stem + "_depth.png",
                              "depth_near": round(d_near, 1), "depth_far": round(d_far, 1)})
            else:
                entry["depth"] = round(float(np.median(d[vis])), 1)
        spec_layers.append(entry)
        print("   %-18s covers %4.1f%%  %s" % (stem + ".png", vis.mean() * 100,
              "relief %.0f..%.0f" % (entry["depth_near"], entry["depth_far"]) if "depth_map" in entry
              else "depth %.0f" % entry["depth"]))

    spec = {"output": "out/parallax.mp4", "resolution": list(resolution), "fps": 24, "duration": duration,
            "focal_mm": 35, "canvas": [w, h], "layers": spec_layers,
            "camera": {"move": "truck", "amount": 1.0, "ease": "ease_in_out"}}
    scene = os.path.join(out, "scene.json")
    with open(scene, "w") as f:
        json.dump(spec, f, indent=2)

    # contact sheet: each layer on magenta, so holes and halos are easy to see
    tiles = []
    for name in written:
        im = Image.open(os.path.join(out, name))
        bg = Image.new("RGBA", im.size, (255, 0, 255, 255))
        bg.alpha_composite(im)
        tiles.append(bg.convert("RGB").resize((w // 2, h // 2)))
    sheet = Image.new("RGB", (w // 2 * 2, h // 2 * ((len(tiles) + 1) // 2)), (30, 30, 30))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % 2) * (w // 2), (i // 2) * (h // 2)))
    sheet.save(os.path.join(out, "_preview_layers.png"))
    print("wrote %d layers, scene.json and _preview_layers.png in %s" % (len(written), out))


# --------------------------------------------------------------------------
# key
# --------------------------------------------------------------------------
def key(image, out, color="auto", tolerance=40):
    rgb = np.asarray(Image.open(image).convert("RGB"))
    h, w = rgb.shape[:2]
    if color == "auto":
        border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]).astype(int)
        q = (border // 8) * 8
        vals, counts = np.unique(q, axis=0, return_counts=True)
        bg = border[(q == vals[counts.argmax()]).all(axis=1)].mean(axis=0)
        share = counts.max() / len(border)
        if share < 0.5:
            sys.exit("the border is not one flat colour (%.0f%% match): this is not a keyable background. "
                     "Use 'split', or ask for the image again." % (share * 100))
    else:
        bg = np.array([int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)], float)
    print("background colour: #%02x%02x%02x" % tuple(int(v) for v in bg))
    dist = np.sqrt(((rgb.astype(float) - bg) ** 2).sum(axis=2))
    # only background connected to the border is removed: white eyes/clouds inside the element stay
    cand = (dist < tolerance).astype(np.uint8)
    _, labels = cv2.connectedComponents(cand, connectivity=4)
    edge_labels = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    outside = np.isin(labels, edge_labels[edge_labels > 0])
    hard = (~outside).astype(np.uint8)
    alpha = refine_alpha(rgb, hard, band=3)
    alpha[cv2.erode(outside.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0] = 0
    save_rgba(out, clean_colour(rgb, alpha), alpha)
    print("wrote %s (%.1f%% transparent)" % (out, (alpha < 0.05).mean() * 100))


# --------------------------------------------------------------------------
# defringe / align: for layers that arrive already separated
# --------------------------------------------------------------------------
def defringe(image, out, shrink=1):
    """Fix coloured halos on an RGBA layer: semi-transparent edge pixels get the
    colour of the nearest solid pixel, and the outline is pulled in slightly."""
    rgba = np.asarray(Image.open(image).convert("RGBA"))
    rgb, a = rgba[:, :, :3], rgba[:, :, 3].astype(np.float32) / 255
    solid = a > 0.9
    if not solid.any():
        sys.exit("no solid pixels in " + image)
    # nearest solid pixel for every pixel (distance transform with labels)
    _, labels = cv2.distanceTransformWithLabels((~solid).astype(np.uint8), cv2.DIST_L2, 3,
                                                labelType=cv2.DIST_LABEL_PIXEL)
    ys, xs = np.where(solid)
    lut = np.zeros((labels.max() + 1, 3), np.uint8)
    lut[labels[ys, xs]] = rgb[ys, xs]
    clean = np.where(solid[..., None], rgb, lut[labels])
    if shrink:
        k = np.ones((shrink * 2 + 1, shrink * 2 + 1), np.uint8)
        a = np.minimum(a, cv2.GaussianBlur(cv2.erode(a, k), (0, 0), 0.8))
    save_rgba(out, clean.astype(np.uint8), a)
    changed = ((a > 0.02) & ~solid).mean() * 100
    print("wrote %s (edge pixels recoloured: %.2f%% of the image)" % (out, changed))


def align(layer, reference, smin=0.15, smax=1.2):
    """Find where a separately generated element sits in the reference picture.
    Prints the 'scale' and 'offset' to put in scene.json (canvas = reference size)."""
    ref = cv2.cvtColor(np.asarray(Image.open(reference).convert("RGB")), cv2.COLOR_RGB2GRAY)
    rgba = np.asarray(Image.open(layer).convert("RGBA"))
    ys, xs = np.where(rgba[:, :, 3] > 128)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    crop = cv2.cvtColor(rgba[y0:y1, x0:x1, :3], cv2.COLOR_RGB2GRAY)
    mask = (rgba[y0:y1, x0:x1, 3] > 128).astype(np.uint8) * 255
    H, W = ref.shape
    f = 0.5 if max(H, W) > 1200 else 1.0          # search at reduced size for speed
    ref_s = cv2.resize(ref, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)

    def search(scales):
        best = (-1, None, None)
        for s in scales:
            tw, th = int(crop.shape[1] * s * f), int(crop.shape[0] * s * f)
            if tw < 24 or th < 24 or tw > ref_s.shape[1] or th > ref_s.shape[0]:
                continue
            t = cv2.resize(crop, (tw, th), interpolation=cv2.INTER_AREA)
            m = cv2.resize(mask, (tw, th), interpolation=cv2.INTER_NEAREST)
            res = cv2.matchTemplate(ref_s, t, cv2.TM_CCOEFF_NORMED, mask=m)
            res[~np.isfinite(res)] = -1
            _, v, _, loc = cv2.minMaxLoc(res)
            if v > best[0]:
                best = (v, s, loc)
        return best

    v, s, loc = search(np.geomspace(smin, smax, 28))
    if s is None:
        sys.exit("could not place the layer: try other --scale-min / --scale-max")
    v, s, loc = max(search(np.linspace(s * 0.93, s * 1.07, 15)), (v, s, loc), key=lambda r: r[0])
    # centre of the WHOLE layer image (not just the crop) in reference pixels
    cx = loc[0] / f + (rgba.shape[1] / 2 - x0) * s
    cy = loc[1] / f + (rgba.shape[0] / 2 - y0) * s
    off = [round(cx - W / 2, 1), round(H / 2 - cy, 1)]
    print("match %.2f  (above ~0.5 is a confident match; below ~0.3 place it by eye)" % v)
    print('"scale": %.3f, "offset": [%s, %s]' % (s, off[0], off[1]))
    return s, off, v


def main():
    argv = sys.argv[1:]
    if len(argv) < 2 or argv[0] not in ("split", "key", "defringe", "align"):
        sys.exit(__doc__)

    def opt(name, default=None):
        if name in argv:
            i = argv.index(name)
            v = argv[i + 1]
            del argv[i:i + 2]
            return v
        return default

    if argv[0] == "align":
        smin, smax = float(opt("--scale-min", 0.15)), float(opt("--scale-max", 1.2))
        align(argv[1], argv[2], smin, smax)
        return
    out = opt("--out")
    if not out:
        sys.exit("--out is required")
    if argv[0] == "defringe":
        defringe(argv[1], out, int(opt("--shrink", 1)))
        return
    if argv[0] == "key":
        color, tol = opt("--color", "auto"), float(opt("--tolerance", 40))
        key(argv[1], out, color, tol)
    else:
        bands = int(opt("--bands", 3))
        th = opt("--thresholds")
        plate, fill = opt("--plate"), opt("--fill", "inpaint")
        res = [int(v) for v in opt("--resolution", "1920x1080").lower().split("x")]
        duration = float(opt("--duration", 6))
        no_subject = "--no-subject" in argv
        if no_subject:
            argv.remove("--no-subject")
        split(argv[1], out, bands, [float(v) for v in th.split(",")] if th else None,
              not no_subject, plate, fill, res, duration)


if __name__ == "__main__":
    main()
