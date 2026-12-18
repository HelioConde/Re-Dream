"""Multiplane anime parallax renderer for Blender (headless).

Turns a stack of 2D layers (PNG with alpha) into a video with real camera
parallax: every layer becomes a plane at its own distance from a Blender
camera, and the camera trucks / dollies / zooms / orbits.

Run with either:
    python parallax_render.py scene.json [options]          (pip install bpy)
    blender -b -P parallax_render.py -- scene.json [options]

Options:
    --check        only run the edge-coverage analysis, render nothing
    --flat         render one PNG from the reference pose (camera at 0,0,0):
                   shows how the layers line up before any movement
    --still T      render one PNG at time T seconds (fast look check)
    --preview      half resolution, fewer samples, every 2nd frame;
                   written as <output>_preview.mp4
    --force        render even if the coverage check fails
    --save-blend   also save the scene as a .blend next to the output
    --engine X     cycles (default, works without GPU) or eevee
    --samples N    override render samples

See ../reference/scene-spec.md for every scene.json field.

Coordinate convention used in scene.json: x = right, y = up, z = forward
(towards the artwork). Distances are in Blender units; only ratios matter.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import time

import bpy
from mathutils import Matrix, Vector

SENSOR = 36.0  # mm, horizontal


# --------------------------------------------------------------------------
# spec
# --------------------------------------------------------------------------
def load_spec(path):
    with open(path) as f:
        spec = json.load(f)
    base = os.path.dirname(os.path.abspath(path))
    spec["_base"] = base
    spec.setdefault("resolution", [1920, 1080])
    spec.setdefault("fps", 24)
    spec.setdefault("duration", 6)
    spec.setdefault("focal_mm", 35)
    spec.setdefault("output", "parallax.mp4")
    spec.setdefault("camera", {"move": "truck", "amount": "auto"})
    if not spec.get("layers"):
        sys.exit("scene.json needs at least one entry in 'layers'")
    for layer in spec["layers"]:
        for key in ("image", "frames", "depth_map"):
            if key in layer and not os.path.isabs(layer[key]):
                layer[key] = os.path.join(base, layer[key])
        if "depth" not in layer:
            sys.exit("every layer needs a 'depth' (distance from camera)")
        if layer["depth"] <= 0:
            sys.exit("layer depth must be > 0")
    if not os.path.isabs(spec["output"]):
        spec["output"] = os.path.join(base, spec["output"])
    return spec


def layer_files(layer):
    """Sorted list of image files for a layer (1 for stills, N for sprite loops)."""
    if "frames" in layer:
        d = layer["frames"]
        files = sorted(os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(".png"))
        if not files:
            sys.exit("no PNG frames in " + d)
        return files
    return [layer["image"]]


# --------------------------------------------------------------------------
# camera path
# --------------------------------------------------------------------------
EASES = {
    "linear": lambda t: t,
    "ease_in": lambda t: t * t,
    "ease_out": lambda t: 1 - (1 - t) ** 2,
    "ease_in_out": lambda t: t * t * (3 - 2 * t),
    "smoother": lambda t: t * t * t * (t * (6 * t - 15) + 10),
}


def lerp(a, b, t):
    return a + (b - a) * t


def expand_camera(spec, auto_amount=None):
    """Turn a preset ('truck', 'dolly', ...) into two keys; pass explicit keys through."""
    cam = dict(spec["camera"])
    f0 = spec["focal_mm"]
    if "keys" in cam:
        keys = [dict(k) for k in cam["keys"]]
        for k in keys:
            k.setdefault("pos", [0, 0, 0])
            k.setdefault("focal", f0)
            k.setdefault("roll", 0)
        return cam, sorted(keys, key=lambda k: k["t"])
    move = cam.get("move", "truck")
    amt = cam.get("amount", "auto")
    if amt == "auto":
        amt = auto_amount if auto_amount is not None else 0.0
    dur = spec["duration"]
    focus = cam.get("focus_depth") or sorted(l["depth"] for l in spec["layers"])[len(spec["layers"]) // 2]
    a, b = {"t": 0, "pos": [0, 0, 0], "focal": f0, "roll": 0}, {"t": dur, "pos": [0, 0, 0], "focal": f0, "roll": 0}
    if move == "truck":          # slide sideways (classic parallax)
        a["pos"][0], b["pos"][0] = -amt / 2, amt / 2
    elif move == "pedestal":     # slide up/down
        a["pos"][1], b["pos"][1] = -amt / 2, amt / 2
    elif move == "diagonal":
        a["pos"][0], b["pos"][0] = -amt / 2, amt / 2
        a["pos"][1], b["pos"][1] = -amt / 4, amt / 4
    elif move == "dolly":        # physically move in: near layers grow faster than far ones
        b["pos"][2] = amt
    elif move == "zoom":         # lens only: NO parallax, everything scales together
        b["focal"] = f0 * amt
    elif move == "dolly_zoom":   # vertigo: subject at focus_depth keeps its size, background warps
        b["pos"][2] = amt
        b["focal"] = f0 * (focus - amt) / focus
    elif move == "orbit":        # truck while aiming at a point at focus_depth
        a["pos"][0], b["pos"][0] = -amt / 2, amt / 2
        cam["look_at"] = [0, 0, focus]
    else:
        sys.exit("unknown camera move: " + str(move))
    cam["_focus"] = focus
    return cam, [a, b]


def camera_state(cam, keys, t, duration):
    """Camera position/focal/roll at time t (seconds), with easing, loop and handheld shake."""
    ease = EASES[cam.get("ease", "ease_in_out")]
    if cam.get("loop"):  # there-and-back so the last frame flows into the first
        phase = 0.5 - 0.5 * math.cos(2 * math.pi * t / duration)
        tt = keys[0]["t"] + phase * (keys[-1]["t"] - keys[0]["t"])
        ease = EASES["linear"]
    else:
        tt = min(max(t, keys[0]["t"]), keys[-1]["t"])
    k0, k1 = keys[0], keys[-1]
    for i in range(len(keys) - 1):
        if keys[i]["t"] <= tt <= keys[i + 1]["t"]:
            k0, k1 = keys[i], keys[i + 1]
            break
    span = k1["t"] - k0["t"]
    u = ease((tt - k0["t"]) / span) if span > 0 else 0.0
    pos = [lerp(k0["pos"][i], k1["pos"][i], u) for i in range(3)]
    focal = lerp(k0["focal"], k1["focal"], u)
    roll = lerp(k0["roll"], k1["roll"], u)
    shake = cam.get("shake", 0)
    rot_shake = [0.0, 0.0]
    if shake:
        # Sum of slow sines = smooth handheld drift. With loop the frequencies are
        # whole cycles per clip so the shake also loops.
        def n(seed):
            if cam.get("loop"):
                w = [1, 2, 3]
                return sum(math.sin(2 * math.pi * wi * t / duration + seed * (i + 1.7)) / (i + 1)
                           for i, wi in enumerate(w)) / 1.83
            return sum(math.sin(t * fr + seed * (i + 1.7)) / (i + 1)
                       for i, fr in enumerate((0.9, 2.1, 3.7))) / 1.83
        pos[0] += shake * n(1.0)
        pos[1] += shake * n(2.0)
        rot_shake = [math.radians(0.15) * shake * n(3.0), math.radians(0.15) * shake * n(4.0)]
    return pos, focal, roll, rot_shake


def camera_matrix(cam, pos, roll, rot_shake):
    """World matrix for a Blender camera. scene (x right, y up, z forward) -> Blender (x, z, y)."""
    loc = Vector((pos[0], pos[2], pos[1]))
    if cam.get("look_at"):
        la = cam["look_at"]
        direction = (Vector((la[0], la[2], la[1])) - loc).normalized()
    else:
        direction = Vector((0, 1, 0))
    rot = direction.to_track_quat("-Z", "Y").to_matrix().to_4x4()
    extra = (Matrix.Rotation(rot_shake[0], 4, "X") @ Matrix.Rotation(rot_shake[1], 4, "Y")
             @ Matrix.Rotation(math.radians(roll), 4, "Z"))
    return Matrix.Translation(loc) @ rot @ extra


# --------------------------------------------------------------------------
# layer geometry
# --------------------------------------------------------------------------
def image_size(path):
    img = bpy.data.images.load(path, check_existing=True)
    return img.size[0], img.size[1]


def layout(spec):
    """Work out canvas size, pixel scale and each layer's placement."""
    res_w, res_h = spec["resolution"]
    first_w, first_h = image_size(layer_files(spec["layers"][0])[0])
    canvas = spec.get("canvas") or [first_w, first_h]
    # By default the frame shows the central ~83% of the art; the rest is the
    # margin ("overscan") the camera is allowed to reveal while it moves.
    view_w = spec.get("view_width") or min(canvas[0], canvas[1] * res_w / res_h) / 1.2
    spec["view_width"] = view_w
    # one canvas pixel, at distance 1, in Blender units
    unit_per_px = SENSOR / spec["focal_mm"] / view_w
    out = []
    for layer in spec["layers"]:
        w, h = image_size(layer_files(layer)[0])
        s = layer.get("scale", 1.0)
        off = layer.get("offset", [0, 0])  # canvas px, x right / y up, from canvas centre
        out.append({"w": w * s, "h": h * s, "off": off, "depth": layer["depth"],
                    "drift": layer.get("drift", [0, 0])})
    return canvas, view_w, unit_per_px, out


def edge_opacity(path):
    """Which borders of the image contain visible pixels (those must never enter the frame)."""
    img = bpy.data.images.load(path, check_existing=True)
    w, h = img.size
    if img.channels < 4:
        return {"left": True, "right": True, "top": True, "bottom": True}
    import numpy as np
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    a = px.reshape(h, w, 4)[:, :, 3]  # row 0 = bottom
    thr = 0.02
    return {"left": bool((a[:, 0] > thr).any()), "right": bool((a[:, -1] > thr).any()),
            "bottom": bool((a[0, :] > thr).any()), "top": bool((a[-1, :] > thr).any())}


def frame_rect_on_layer(cam_mw, focal, aspect, depth, unit_per_px):
    """Canvas-pixel rectangle (xmin, xmax, ymin, ymax) the camera sees on a plane at this depth."""
    hx = SENSOR / 2 / focal
    hy = hx / aspect
    xs, ys = [], []
    for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        d = (cam_mw.to_3x3() @ Vector((sx * hx, sy * hy, -1.0)))
        o = cam_mw.translation
        if d.y <= 1e-6:
            return None
        k = (depth - o.y) / d.y
        if k <= 0:
            return None
        p = o + d * k
        xs.append(p.x / (depth * unit_per_px))
        ys.append(p.z / (depth * unit_per_px))
    return min(xs), max(xs), min(ys), max(ys)


def coverage_report(spec, cam, keys, lay, unit_per_px, edges, nframes):
    """Find frames where a layer's visible border would slide into view."""
    res_w, res_h = spec["resolution"]
    aspect = res_w / res_h
    worst = {}
    for f in range(nframes):
        t = f / spec["fps"]
        pos, focal, roll, rs = camera_state(cam, keys, t, spec["duration"])
        mw = camera_matrix(cam, pos, roll, rs)
        for i, L in enumerate(lay):
            if pos[2] >= L["depth"] - 1e-6:
                worst.setdefault((i, "behind camera"), (f, 0))
                continue
            rect = frame_rect_on_layer(mw, focal, aspect, L["depth"], unit_per_px)
            if rect is None:
                continue
            cx = L["off"][0] + L["drift"][0] * t
            cy = L["off"][1] + L["drift"][1] * t
            short = {"left": (cx - L["w"] / 2) - rect[0], "right": rect[1] - (cx + L["w"] / 2),
                     "bottom": (cy - L["h"] / 2) - rect[2], "top": rect[3] - (cy + L["h"] / 2)}
            for side, px in short.items():
                if px > 0.5 and edges[i][side]:
                    if px > worst.get((i, side), (0, 0))[1]:
                        worst[(i, side)] = (f, px)
    return worst


def auto_truck_amount(spec, lay, unit_per_px, edges, axis=0, safety=0.92):
    """Largest sideways travel that keeps every edge-touching layer covering the frame."""
    res_w, res_h = spec["resolution"]
    view_px = spec["view_width"] if axis == 0 else spec["view_width"] * res_h / res_w
    best = None
    for i, L in enumerate(lay):
        sides = ("left", "right") if axis == 0 else ("bottom", "top")
        if not (edges[i][sides[0]] or edges[i][sides[1]]):
            continue
        size = L["w"] if axis == 0 else L["h"]
        margin_px = (size - view_px) / 2 - abs(L["off"][axis]) - abs(L["drift"][axis]) * spec["duration"]
        if margin_px <= 0:
            return 0.0
        travel = 2 * margin_px * L["depth"] * unit_per_px  # camera units, total end-to-end
        best = travel if best is None else min(best, travel)
    return (best or 0.0) * safety


# --------------------------------------------------------------------------
# blender scene
# --------------------------------------------------------------------------
def make_material(name, image, nearest):
    mat = bpy.data.materials.new(name)
    if not mat.node_tree:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = image
    image.colorspace_settings.name = "Non-Color"
    tex.extension = "CLIP"
    tex.interpolation = "Closest" if nearest else "Cubic"
    emit = nt.nodes.new("ShaderNodeEmission")       # emission = artwork colours, no lighting
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(tex.outputs["Color"], emit.inputs["Color"])
    nt.links.new(tex.outputs["Alpha"], mix.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    for attr, val in (("blend_method", "BLEND"), ("surface_render_method", "BLENDED")):
        try:
            setattr(mat, attr, val)   # EEVEE transparency (names differ between versions)
        except (AttributeError, TypeError):
            pass
    return mat, tex


def make_plane(name, width, height):
    mesh = bpy.data.meshes.new(name)
    hw, hh = width / 2, height / 2
    mesh.from_pydata([(-hw, 0, -hh), (hw, 0, -hh), (hw, 0, hh), (-hw, 0, hh)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new(name="UVMap")
    for i, co in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
        uv.data[i].uv = co
    return mesh


def make_relief(name, width, height, depth, depth_map, near, far, grid=256):
    """Single painting + grey depth map (white = near) -> relief mesh.

    Each vertex is pushed along its own camera ray, so from the reference camera
    the picture is unchanged; moving the camera then reveals depth. Vertices are
    stored relative to a plane at `depth`.
    """
    import numpy as np
    img = bpy.data.images.load(depth_map, check_existing=True)
    img.colorspace_settings.name = "Non-Color"
    w, h = img.size
    px = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(px)
    grey = px.reshape(h, w, img.channels)[:, :, 0]
    nx = grid
    ny = max(2, int(round(grid * height / width)))
    us, vs = np.linspace(0, 1, nx + 1), np.linspace(0, 1, ny + 1)
    verts, uvs = [], []
    for v in vs:
        for u in us:
            g = grey[min(h - 1, int(v * (h - 1))), min(w - 1, int(u * (w - 1)))]
            d = far + (near - far) * float(g)           # actual distance of this pixel
            k = d / depth                                # slide along the camera ray
            x, z = (u - 0.5) * width * k, (v - 0.5) * height * k
            verts.append((x, d - depth, z))
            uvs.append((u, v))
    faces = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            faces.append((a, a + 1, a + nx + 2, a + nx + 1))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    uv = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        for li in poly.loop_indices:
            uv.data[li].uv = uvs[mesh.loops[li].vertex_index]
    return mesh


def build_scene(spec, lay, unit_per_px, engine, samples, preview):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    res_w, res_h = spec["resolution"]
    scene.render.resolution_x, scene.render.resolution_y = res_w, res_h
    scene.render.resolution_percentage = 50 if preview else 100
    scene.render.fps = spec["fps"]
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    # Paint-space pipeline: textures are loaded as Non-Color and the view
    # transform is Raw, so pixel values travel through Blender untouched.
    # Flat colours come out identical and semi-transparent layers blend the way
    # Krita/Photoshop blend them. The default (AgX/Filmic) tone-map desaturates
    # anime colours, and even 'Standard' blends alpha in linear light, which
    # makes soft clouds/glows lighter than painted.
    scene.view_settings.view_transform = "Raw"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    scene.display_settings.display_device = "sRGB"

    pixel_art = bool(spec.get("pixel_art"))
    dof = spec.get("dof")
    mblur = spec.get("motion_blur", 0)
    if engine == "cycles":
        scene.render.engine = "CYCLES"
        c = scene.cycles
        c.device = "CPU"
        if samples is None:
            # Layer outlines come from texture alpha, already smooth, so few
            # samples are enough; blur effects need many more.
            samples = 32 if (dof or mblur) else 6
            if preview:
                samples = max(2, samples // 3)
        c.samples = samples
        c.use_adaptive_sampling = False
        c.use_denoising = False          # nothing is noisy: flat emission only
        c.max_bounces = 0                # no light bounces needed for emission
        c.transparent_max_bounces = max(8, len(lay) * 2 + 4)  # every alpha layer costs one
        c.pixel_filter_type = "BOX" if pixel_art else "BLACKMAN_HARRIS"
        c.filter_width = 1.0 if pixel_art else 1.2
        scene.render.use_persistent_data = True  # keep textures in memory between frames
        scene.render.use_motion_blur = bool(mblur)
        if mblur:
            scene.render.motion_blur_shutter = mblur
    else:
        scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in [
            e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE"
        if samples:
            scene.eevee.taa_render_samples = samples

    cam_data = bpy.data.cameras.new("ParallaxCam")
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.sensor_width = SENSOR
    cam_data.lens = spec["focal_mm"]
    cam_data.clip_start = 0.01
    cam_data.clip_end = max(l["depth"] for l in lay) * 4 + 100
    cam_obj = bpy.data.objects.new("ParallaxCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    objs = []
    for i, (layer, L) in enumerate(zip(spec["layers"], lay)):
        files = layer_files(layer)
        images = [bpy.data.images.load(f, check_existing=True) for f in files]
        nearest = layer.get("filter", "nearest" if pixel_art else "smooth") == "nearest"
        mat, tex = make_material("layer_%02d" % i, images[0], nearest)
        d = L["depth"]
        width, height = L["w"] * d * unit_per_px, L["h"] * d * unit_per_px
        if "depth_map" in layer:
            mesh = make_relief("layer_%02d" % i, width, height, d, layer["depth_map"],
                               layer.get("depth_near", d * 0.5), layer.get("depth_far", d),
                               layer.get("grid", 256))
        else:
            mesh = make_plane("layer_%02d" % i, width, height)
        mesh.materials.append(mat)
        obj = bpy.data.objects.new("layer_%02d_%s" % (i, os.path.splitext(os.path.basename(files[0]))[0]), mesh)
        scene.collection.objects.link(obj)
        objs.append({"obj": obj, "tex": tex, "images": images, "layer": layer, "L": L})
    return scene, cam_obj, objs


def apply_frame(spec, cam, keys, cam_obj, objs, unit_per_px, frame, keyframe):
    t = frame / spec["fps"]
    pos, focal, roll, rs = camera_state(cam, keys, t, spec["duration"])
    cam_obj.matrix_world = camera_matrix(cam, pos, roll, rs)
    cam_obj.data.lens = focal
    for o in objs:
        L, layer = o["L"], o["layer"]
        d = L["depth"]
        x = (L["off"][0] + L["drift"][0] * t) * d * unit_per_px
        z = (L["off"][1] + L["drift"][1] * t) * d * unit_per_px
        o["obj"].location = (x, d, z)
        if len(o["images"]) > 1:   # sprite loop: swap the texture
            idx = int(t * layer.get("frame_fps", 8)) % len(o["images"])
            o["images"][idx].colorspace_settings.name = "Non-Color"
            o["tex"].image = o["images"][idx]
        if keyframe:
            o["obj"].keyframe_insert("location", frame=frame)
    if keyframe:
        # matrix_world is not keyable: push it to loc/rot first
        bpy.context.view_layer.update()
        cam_obj.rotation_mode = "QUATERNION"
        loc, rot, _ = cam_obj.matrix_world.decompose()
        cam_obj.location, cam_obj.rotation_quaternion = loc, rot
        cam_obj.keyframe_insert("location", frame=frame)
        cam_obj.keyframe_insert("rotation_quaternion", frame=frame)
        cam_obj.data.keyframe_insert("lens", frame=frame)


def setup_dof(spec, cam, cam_obj, lay):
    dof = spec.get("dof")
    if not dof:
        return
    focus = dof.get("focus_depth") or cam.get("_focus") or lay[len(lay) // 2]["depth"]
    blur_px = dof.get("background_blur_px", 6)
    res_w = spec["resolution"][0]
    f_mm, s_mm = spec["focal_mm"], focus * 1000.0
    coc_mm = blur_px / res_w * SENSOR                 # blur circle wanted at infinity
    fstop = f_mm * f_mm / (coc_mm * (s_mm - f_mm))
    cam_obj.data.dof.use_dof = True
    cam_obj.data.dof.focus_distance = focus
    cam_obj.data.dof.aperture_fstop = fstop
    print("depth of field: focus at depth %.4g, f/%.4g" % (focus, fstop))
    for i, L in enumerate(lay):
        px = blur_px * abs(L["depth"] - focus) / L["depth"]
        print("   layer %d (depth %g): blur ~%.1f px" % (i, L["depth"], px))


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    opts = {"check": False, "still": None, "flat": False, "preview": False, "force": False,
            "save_blend": False, "engine": "cycles", "samples": None, "spec": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--check", "--flat", "--preview", "--force", "--save-blend"):
            opts[a[2:].replace("-", "_")] = True
        elif a == "--still":
            i += 1
            opts["still"] = float(argv[i])
        elif a == "--engine":
            i += 1
            opts["engine"] = argv[i]
        elif a == "--samples":
            i += 1
            opts["samples"] = int(argv[i])
        elif a.startswith("--"):
            sys.exit("unknown option " + a)
        else:
            opts["spec"] = a
        i += 1
    if not opts["spec"]:
        sys.exit(__doc__)
    return opts


def main():
    opts = parse_args()
    spec = load_spec(opts["spec"])
    res_w, res_h = spec["resolution"]
    fps, nframes = spec["fps"], int(round(spec["duration"] * spec["fps"]))

    canvas, view_w, unit_per_px, lay = layout(spec)
    edges = [edge_opacity(layer_files(l)[0]) for l in spec["layers"]]

    move = spec["camera"].get("move", "truck")
    auto = None
    if spec["camera"].get("amount") == "auto" and "keys" not in spec["camera"]:
        if move in ("truck", "orbit", "diagonal"):
            auto = auto_truck_amount(spec, lay, unit_per_px, edges, 0)
            if move == "diagonal":
                auto = min(auto, 2 * auto_truck_amount(spec, lay, unit_per_px, edges, 1))
        elif move == "pedestal":
            auto = auto_truck_amount(spec, lay, unit_per_px, edges, 1)
        else:
            sys.exit("camera.amount 'auto' only works for truck / pedestal / diagonal / orbit")
        print("auto amount for %s: %.4g units" % (move, auto))
    cam, keys = expand_camera(spec, auto)

    # ---- report: how far each layer travels on screen (this IS the parallax) ----
    p0 = camera_state(cam, keys, 0, spec["duration"])
    p1 = camera_state(cam, keys, spec["duration"] / 2 if cam.get("loop") else spec["duration"], spec["duration"])
    print("canvas %dx%d px, frame shows the central %d px of its width, output %dx%d, %d frames @ %d fps"
          % (canvas[0], canvas[1], view_w, res_w, res_h, nframes, fps))
    print("layer travel on screen, start -> end:")
    for i, (layer, L) in enumerate(zip(spec["layers"], lay)):
        dx = (p1[0][0] - p0[0][0]) / (L["depth"] * unit_per_px) * res_w / view_w
        dy = (p1[0][1] - p0[0][1]) / (L["depth"] * unit_per_px) * res_w / view_w
        s0 = p0[1] / (L["depth"] - p0[0][2])
        s1 = p1[1] / (L["depth"] - p1[0][2]) if L["depth"] > p1[0][2] else float("inf")
        print("   %-28s depth %-6g shift %+7.1f, %+7.1f px   size x%.3f"
              % (os.path.basename(layer_files(layer)[0])[:28], L["depth"], -dx, -dy, s1 / s0))

    problems = coverage_report(spec, cam, keys, lay, unit_per_px, edges, nframes)
    if problems:
        print("\nCOVERAGE PROBLEMS (a painted border of the layer enters the frame):")
        for (i, side), (f, px) in sorted(problems.items()):
            name = os.path.basename(layer_files(spec["layers"][i])[0])
            if side == "behind camera":
                print("   %s: camera passes through this layer at frame %d" % (name, f))
            else:
                print("   %s: %s edge short by %.0f canvas px (worst at frame %d)" % (name, side, px, f))
        print("fix: paint the layer wider, raise its 'scale', reduce camera.amount, or use amount 'auto'.")
        if not (opts["force"] or opts["check"] or opts["flat"]):
            sys.exit(2)
    else:
        print("coverage OK: no layer border enters the frame.")
    if opts["check"]:
        sys.exit(2 if problems else 0)

    scene, cam_obj, objs = build_scene(spec, lay, unit_per_px, opts["engine"], opts["samples"], opts["preview"])
    setup_dof(spec, cam, cam_obj, lay)
    scene.frame_start, scene.frame_end = 0, nframes - 1

    out = spec["output"]
    if opts["preview"]:   # never overwrite (or pass for) the final video
        out = os.path.splitext(out)[0] + "_preview.mp4"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    stem = os.path.splitext(out)[0]
    if opts["flat"]:
        flat_cam = {"ease": "linear"}
        flat_keys = [{"t": 0, "pos": [0, 0, 0], "focal": spec["focal_mm"], "roll": 0}]
        apply_frame(spec, flat_cam, flat_keys, cam_obj, objs, unit_per_px, 0, False)
        scene.render.filepath = stem + "_flat.png"
        bpy.ops.render.render(write_still=True)
        print("wrote", scene.render.filepath)
        return
    if opts["still"] is not None:
        frame = min(int(round(opts["still"] * fps)), nframes - 1)
        scene.frame_set(frame)
        apply_frame(spec, cam, keys, cam_obj, objs, unit_per_px, frame, False)
        scene.render.filepath = "%s_still_%04d.png" % (stem, frame)
        bpy.ops.render.render(write_still=True)
        print("wrote", scene.render.filepath)
        return

    # Bake the path as one key per frame: Blender then knows the motion
    # (needed for motion blur and for opening the saved .blend).
    for f in range(nframes):
        apply_frame(spec, cam, keys, cam_obj, objs, unit_per_px, f, True)
    if opts["save_blend"]:
        for img in bpy.data.images:
            if img.filepath:
                img.filepath = bpy.path.abspath(img.filepath)
        bpy.ops.wm.save_as_mainfile(filepath=stem + ".blend")
        print("wrote", stem + ".blend")

    frames_dir = stem + "_frames"
    if os.path.isdir(frames_dir):
        shutil.rmtree(frames_dir)
    os.makedirs(frames_dir)
    step = 2 if opts["preview"] else 1
    t0 = time.time()
    has_sprites = any(len(o["images"]) > 1 for o in objs)
    n = 0
    for f in range(0, nframes, step):
        scene.frame_set(f)
        if has_sprites:
            apply_frame(spec, cam, keys, cam_obj, objs, unit_per_px, f, False)
        scene.render.filepath = os.path.join(frames_dir, "f_%05d.png" % n)
        bpy.ops.render.render(write_still=True)
        n += 1
        if n == 1 or n % 12 == 0:
            el = time.time() - t0
            print("frame %d/%d  %.1fs/frame  ~%.0fs left" % (n, math.ceil(nframes / step), el / n,
                                                           el / n * (math.ceil(nframes / step) - n)), flush=True)

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ffmpeg not found: frames are in", frames_dir)
        return
    bg = spec.get("background", "#000000")
    w = res_w // (2 if opts["preview"] else 1) // 2 * 2
    h = res_h // (2 if opts["preview"] else 1) // 2 * 2
    cmd = [ffmpeg, "-y", "-loglevel", "error",
           "-f", "lavfi", "-i", "color=c=%s:s=%dx%d:r=%g" % (bg.replace("#", "0x"), w, h, fps / step),
           "-framerate", str(fps / step), "-i", os.path.join(frames_dir, "f_%05d.png"),
           "-filter_complex", "[0][1]overlay=shortest=1:format=auto,format=yuv420p",
           "-c:v", "libx264", "-crf", "16", "-preset", "slow", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    print("wrote %s (%d frames, %.0fs render)" % (out, n, time.time() - t0))
    if not spec.get("keep_frames"):
        shutil.rmtree(frames_dir)


if __name__ == "__main__":
    main()
