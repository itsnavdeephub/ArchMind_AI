"""Standalone Blender 3.6+/4.x Cycles render script generator (zero ArchMind imports required inside Blender)."""

from __future__ import annotations

_STANDALONE_RENDER_SCRIPT = r'''#!/usr/bin/env python3
"""
ArchMind AI — Standalone Headless Blender Cycles Renderer
=========================================================
Executes true Cycles path-traced Global Illumination, ray-traced reflections,
high-resolution architectural stills, and cinematic walkthrough animations
directly from ArchMind's canonical BuildingModel JSON (and optional model.glb).

Usage:
    blender --background --python render_cycles.py -- --scene scene_spec.json --out out/

NOTE: Outputs are ILLUSTRATIVE concept visualizations, NOT construction drawings.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]
except ImportError as exc:
    raise SystemExit(
        "This script must be executed inside Blender: "
        "`blender --background --python render_cycles.py -- --scene scene_spec.json --out out/`"
    ) from exc

MM_TO_M = 0.001


def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="ArchMind AI Blender Cycles renderer")
    parser.add_argument("--scene", required=True, help="Path to scene_spec.json")
    parser.add_argument("--out", required=True, help="Output directory for PNG/MP4 renders")
    parser.add_argument("--glb", default=None, help="Optional path to exported model.glb")
    return parser.parse_args(argv)


def _hex_to_rgba(hex_str: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    h = (hex_str or "#d8cfc2").lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    try:
        r = int(h[0:2], 16) / 255.0
        g = int(h[2:4], 16) / 255.0
        b = int(h[4:6], 16) / 255.0
    except ValueError:
        r, g, b = 0.85, 0.81, 0.76
    # Convert sRGB to linear
    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return (_lin(r), _lin(g), _lin(b), alpha)


def _set_input(bsdf, names: tuple[str, ...], value) -> None:
    for name in names:
        sock = bsdf.inputs.get(name)
        if sock is not None:
            sock.default_value = value
            return


def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _configure_cycles(spec: dict) -> None:
    s = spec["settings"]
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"

    # Compute device selection (defaults safely to CPU unless user chose GPU)
    requested = str(s.get("device", "CPU")).upper()
    prefs = bpy.context.preferences.addons["cycles"].preferences
    if requested != "CPU":
        try:
            prefs.compute_device_type = requested
            prefs.get_devices()
            has_gpu = any(d.type != "CPU" for d in prefs.devices)
            if has_gpu:
                for d in prefs.devices:
                    d.use = d.type != "CPU"
                scene.cycles.device = "GPU"
            else:
                scene.cycles.device = "CPU"
        except Exception:
            scene.cycles.device = "CPU"
    else:
        scene.cycles.device = "CPU"
        threads = int(s.get("cpu_threads", 0) or 0)
        if threads > 0:
            scene.render.threads_mode = "FIXED"
            scene.render.threads = threads

    # Sampling & Global Illumination bounce budgets
    scene.cycles.samples = int(s.get("samples", 256))
    scene.cycles.use_adaptive_sampling = bool(s.get("adaptive_sampling", True))
    scene.cycles.adaptive_threshold = float(s.get("adaptive_threshold", 0.015))
    scene.cycles.max_bounces = int(s.get("max_bounces", 12))
    scene.cycles.diffuse_bounces = int(s.get("diffuse_bounces", 6))
    scene.cycles.glossy_bounces = int(s.get("glossy_bounces", 6))
    scene.cycles.transmission_bounces = int(s.get("transmission_bounces", 8))
    scene.cycles.transparent_max_bounces = int(s.get("transparent_max_bounces", 8))
    scene.cycles.volume_bounces = int(s.get("volume_bounces", 2))
    scene.cycles.sample_clamp_indirect = float(s.get("sample_clamp_indirect", 10.0))
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = False

    # OpenImageDenoise / OptiX denoising
    use_dn = bool(s.get("use_denoising", True)) and s.get("denoiser") != "NONE"
    scene.cycles.use_denoising = use_dn
    if use_dn:
        chosen_dn = s.get("denoiser", "OPENIMAGEDENOISE")
        if chosen_dn == "OPTIX" and scene.cycles.device == "GPU":
            scene.cycles.denoiser = "OPTIX"
        else:
            scene.cycles.denoiser = "OPENIMAGEDENOISER"
        scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"

    # Output format & resolution
    scene.render.resolution_x = int(s.get("width_px", 1920))
    scene.render.resolution_y = int(s.get("height_px", 1080))
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"

    # Color management (AgX on Blender 4.x with Filmic fallback on 3.6)
    scene.display_settings.display_device = "sRGB"
    desired_vt = s.get("view_transform", "AgX")
    try:
        scene.view_settings.view_transform = desired_vt
        scene.view_settings.look = s.get("look", "AgX - Medium High Contrast")
    except Exception:
        scene.view_settings.view_transform = "Filmic"
        try:
            scene.view_settings.look = "Medium High Contrast"
        except Exception:
            scene.view_settings.look = "None"
    scene.view_settings.exposure = float(s.get("exposure_ev", 0.0))


def _make_pbr_material(name: str, hex_color: str, roughness: float = 0.65, metallic: float = 0.0, bump_scale: float = 24.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = _hex_to_rgba(hex_color)
    _set_input(bsdf, ("Roughness",), roughness)
    _set_input(bsdf, ("Metallic",), metallic)

    # Subtle world-space procedural micro-bump & roughness break-up for realistic GI response
    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = bump_scale
    noise.inputs["Detail"].default_value = 6.0
    noise.inputs["Roughness"].default_value = 0.55

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.08
    bump.inputs["Distance"].default_value = 0.008

    nt.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _make_glass_material(name: str, ior: float = 1.52, roughness: float = 0.03, refl_strength: float = 1.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.90, 0.95, 0.97, 1.0)
    _set_input(bsdf, ("Roughness",), max(0.005, roughness))
    _set_input(bsdf, ("IOR",), ior)
    _set_input(bsdf, ("Transmission Weight", "Transmission"), 1.0)
    _set_input(bsdf, ("Specular IOR Level", "Specular"), min(1.0, 0.5 * refl_strength))
    _set_input(bsdf, ("Coat Weight", "Clearcoat"), min(1.0, 0.35 * refl_strength))
    _set_input(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.02)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _upgrade_imported_materials(spec: dict) -> None:
    s = spec["settings"]
    glass_ior = float(s.get("glass_ior", 1.52))
    glass_rough = float(s.get("glass_roughness", 0.03))
    refl_strength = float(s.get("reflection_strength", 1.0))

    for mat in list(bpy.data.materials):
        if not mat.use_nodes or mat.node_tree is None:
            continue
        low = mat.name.lower()
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            continue
        if "glass" in low or "glazing" in low or "window_pane" in low:
            _set_input(bsdf, ("Transmission Weight", "Transmission"), 1.0)
            _set_input(bsdf, ("IOR",), glass_ior)
            _set_input(bsdf, ("Roughness",), max(0.005, glass_rough))
            _set_input(bsdf, ("Alpha",), 1.0)
            _set_input(bsdf, ("Coat Weight", "Clearcoat"), min(1.0, 0.4 * refl_strength))
        elif "metal" in low or "iron" in low or "steel" in low or "gate" in low:
            _set_input(bsdf, ("Metallic",), 0.78)
            _set_input(bsdf, ("Roughness",), 0.32)
        elif "water" in low or "pool" in low:
            _set_input(bsdf, ("Transmission Weight", "Transmission"), 1.0)
            _set_input(bsdf, ("IOR",), 1.333)
            _set_input(bsdf, ("Roughness",), 0.015)


def _add_box(name: str, cx: float, cy: float, cz: float, sx: float, sy: float, sz: float, mat) -> object:
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(cx, cy, cz))
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (max(0.005, sx), max(0.005, sy), max(0.005, sz))
    obj.data.materials.append(mat)
    return obj


def _build_from_canonical_model(spec: dict) -> None:
    """Deterministic fallback geometry builder reading BuildingModel mm directly into Blender Z-up m."""
    model = spec["building_model"]
    pal = spec.get("material_palette", {})
    s = spec["settings"]

    mat_wall = _make_pbr_material("ext_wall", pal.get("wall_hex", "#dfd4c3"), roughness=0.78, bump_scale=28.0)
    mat_plinth = _make_pbr_material("plinth_basalt", pal.get("plinth_hex", "#3c3d40"), roughness=0.72, bump_scale=35.0)
    mat_slab = _make_pbr_material("slab_concrete", pal.get("parapet_hex", "#d2c8b8"), roughness=0.74, bump_scale=20.0)
    mat_wood = _make_pbr_material("wood_teak", pal.get("wood_hex", "#7e4f2e"), roughness=0.45, bump_scale=40.0)
    mat_glass = _make_glass_material(
        "arch_glass",
        ior=float(s.get("glass_ior", 1.52)),
        roughness=float(s.get("glass_roughness", 0.03)),
        refl_strength=float(s.get("reflection_strength", 1.0)),
    )
    mat_frame = _make_pbr_material("window_frame_metal", "#2a2c2f", roughness=0.35, metallic=0.82)

    plot = model["plot"]
    pw, pd = plot["width_mm"] * MM_TO_M, plot["depth_mm"] * MM_TO_M

    # Ground plinth & floor slabs derived from canonical room polygons
    for floor in model.get("floors", []):
        z0 = floor["elevation_mm"] * MM_TO_M
        h = floor["floor_to_floor_height_mm"] * MM_TO_M
        slab_t = 0.16

        for room in floor.get("rooms", []) or []:
            poly = room.get("polygon", [])
            if len(poly) < 3:
                continue
            verts = [(p["x"] * MM_TO_M, p["y"] * MM_TO_M, z0) for p in poly]
            mesh = bpy.data.meshes.new(f"room_{room['id']}")
            mesh.from_pydata(verts, [], [list(range(len(verts)))])
            mesh.update()
            obj = bpy.data.objects.new(f"room_{room['id']}", mesh)
            bpy.context.collection.objects.link(obj)
            solid = obj.modifiers.new("Slab", "SOLIDIFY")
            solid.thickness = slab_t
            solid.offset = -1.0
            obj.data.materials.append(mat_plinth if floor["index"] == 0 and z0 > 0.05 else mat_slab)

            # Roof cover over enclosed rooms
            if room.get("room_type") not in ("courtyard", "parking", "balcony") and not room.get("is_exterior"):
                rmesh = bpy.data.meshes.new(f"roof_{room['id']}")
                rverts = [(p["x"] * MM_TO_M, p["y"] * MM_TO_M, z0 + h) for p in poly]
                rmesh.from_pydata(rverts, [], [list(range(len(rverts)))])
                rmesh.update()
                robj = bpy.data.objects.new(f"roof_{room['id']}", rmesh)
                bpy.context.collection.objects.link(robj)
                rsolid = robj.modifiers.new("RoofSlab", "SOLIDIFY")
                rsolid.thickness = 0.18
                robj.data.materials.append(mat_slab)

        # Walls with doors/windows carved cleanly via segments
        doors_by_wall: dict[str, list[dict]] = {}
        wins_by_wall: dict[str, list[dict]] = {}
        for d in floor.get("doors", []) or []:
            doors_by_wall.setdefault(d["wall_id"], []).append(d)
        for w in floor.get("windows", []) or []:
            wins_by_wall.setdefault(w["wall_id"], []).append(w)

        for wall in floor.get("walls", []) or []:
            x1, y1 = wall["start"]["x"] * MM_TO_M, wall["start"]["y"] * MM_TO_M
            x2, y2 = wall["end"]["x"] * MM_TO_M, wall["end"]["y"] * MM_TO_M
            dx, dy = x2 - x1, y2 - y1
            length = math.hypot(dx, dy)
            if length < 0.02:
                continue
            thick = max(0.08, wall["thickness_mm"] * MM_TO_M)
            wh = wall["height_mm"] * MM_TO_M
            ang = math.atan2(dy, dx)
            ux, uy = dx / length, dy / length

            openings = []
            for d in doors_by_wall.get(wall["id"], []):
                off = d["offset_mm"] * MM_TO_M
                ow = d["width_mm"] * MM_TO_M
                oh = d["height_mm"] * MM_TO_M
                openings.append(("door", off, off + ow, 0.0, oh))
            for w in wins_by_wall.get(wall["id"], []):
                off = w["offset_mm"] * MM_TO_M
                ow = w["width_mm"] * MM_TO_M
                sill = w.get("sill_height_mm", 900) * MM_TO_M
                oh = w["height_mm"] * MM_TO_M
                openings.append(("window", off, off + ow, sill, sill + oh))
            openings.sort(key=lambda it: it[1])

            def _place_wall_piece(s0: float, s1: float, zb: float, zt: float, name: str, mat) -> None:
                if s1 - s0 < 0.01 or zt - zb < 0.01:
                    return
                sm = (s0 + s1) * 0.5
                obj = _add_box(name, x1 + ux * sm, y1 + uy * sm, z0 + (zb + zt) * 0.5, s1 - s0, thick, zt - zb, mat)
                obj.rotation_euler = (0.0, 0.0, ang)

            cursor = 0.0
            for idx, (kind, s0, s1, zb, zt) in enumerate(openings):
                if s0 > cursor:
                    _place_wall_piece(cursor, s0, 0.0, wh, f"wall_{wall['id']}_p{idx}", mat_wall)
                if zb > 0.02:
                    _place_wall_piece(s0, s1, 0.0, zb, f"wall_{wall['id']}_sill{idx}", mat_wall)
                if zt < wh - 0.02:
                    _place_wall_piece(s0, s1, zt, wh, f"wall_{wall['id']}_hdr{idx}", mat_wall)
                if kind == "window":
                    sm = (s0 + s1) * 0.5
                    glass = _add_box(
                        f"glass_{wall['id']}_{idx}",
                        x1 + ux * sm,
                        y1 + uy * sm,
                        z0 + (zb + zt) * 0.5,
                        max(0.05, s1 - s0 - 0.04),
                        0.022,
                        max(0.05, zt - zb - 0.04),
                        mat_glass,
                    )
                    glass.rotation_euler = (0.0, 0.0, ang)
                    for fy in (zb + 0.02, zt - 0.02):
                        fr = _add_box(f"frame_{wall['id']}_{idx}", x1 + ux * sm, y1 + uy * sm, z0 + fy, s1 - s0, thick + 0.03, 0.04, mat_frame)
                        fr.rotation_euler = (0.0, 0.0, ang)
                else:
                    sm = (s0 + s1) * 0.5
                    dr = _add_box(f"door_{wall['id']}_{idx}", x1 + ux * sm, y1 + uy * sm, z0 + zt * 0.5, s1 - s0 - 0.04, 0.05, zt, mat_wood)
                    dr.rotation_euler = (0.0, 0.0, ang)
                cursor = max(cursor, s1)
            if cursor < length:
                _place_wall_piece(cursor, length, 0.0, wh, f"wall_{wall['id']}_end", mat_wall)

    # Plot apron ground plane
    _add_box("plot_ground", pw * 0.5, pd * 0.5, -0.05, pw + 2.0, pd + 2.0, 0.1, mat_slab)


def _add_street_context(spec: dict) -> None:
    s = spec["settings"]
    if not s.get("include_street_context", True):
        return
    model = spec["building_model"]
    pw = model["plot"]["width_mm"] * MM_TO_M
    pd = model["plot"]["depth_mm"] * MM_TO_M
    road_side = spec.get("road_side", "south")

    mat_earth = _make_pbr_material("context_earth", "#7c776c", roughness=0.92, bump_scale=12.0)
    mat_asphalt = _make_pbr_material("context_asphalt", "#35373b", roughness=0.82, bump_scale=48.0)
    mat_neighbor = _make_pbr_material("illustrative_neighbor", "#c8c2b7", roughness=0.85, bump_scale=16.0)

    _add_box("terrain_wide", pw * 0.5, pd * 0.5, -0.14, 140.0, 140.0, 0.1, mat_earth)

    if road_side in ("north", "south"):
        ry = pd + 5.2 if road_side == "north" else -5.2
        _add_box("street_asphalt", pw * 0.5, ry, -0.06, 90.0, 8.0, 0.08, mat_asphalt)
    else:
        rx = pw + 5.2 if road_side == "east" else -5.2
        _add_box("street_asphalt", rx, pd * 0.5, -0.06, 8.0, 90.0, 0.08, mat_asphalt)

    if s.get("include_illustrative_neighbors", True):
        # Restrained matte massing strictly labeled ILLUSTRATIVE
        top_f = max(model.get("floors", [{"elevation_mm": 0, "floor_to_floor_height_mm": 3000}]), key=lambda f: f.get("index", 0))
        nh = (top_f.get("elevation_mm", 0) + top_f.get("floor_to_floor_height_mm", 3000)) * MM_TO_M * 0.92
        if road_side in ("north", "south"):
            _add_box("ILLUSTRATIVE_neighbor_L", -9.0, pd * 0.5, nh * 0.5, 10.0, max(9.0, pd * 0.8), nh, mat_neighbor)
            _add_box("ILLUSTRATIVE_neighbor_R", pw + 9.0, pd * 0.5, nh * 0.45, 10.0, max(9.0, pd * 0.75), nh * 0.9, mat_neighbor)
        else:
            _add_box("ILLUSTRATIVE_neighbor_L", pw * 0.5, -9.0, nh * 0.5, max(9.0, pw * 0.8), 10.0, nh, mat_neighbor)
            _add_box("ILLUSTRATIVE_neighbor_R", pw * 0.5, pd + 9.0, nh * 0.45, max(9.0, pw * 0.75), 10.0, nh * 0.9, mat_neighbor)


def _setup_lighting_and_sky(spec: dict) -> None:
    s = spec["settings"]
    mode = s.get("lighting_mode", "golden")
    north_deg = float(spec.get("north_direction_deg", 0.0))

    scene = bpy.context.scene
    world = bpy.data.worlds.new("ArchMindPhysicalSky")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    sky.sky_type = "NISHITA"
    sky.sun_disc = True

    if mode == "day":
        elev = 42.0 if s.get("sun_elevation_deg") is None else float(s["sun_elevation_deg"])
        azim = (135.0 + north_deg) % 360.0 if s.get("sun_azimuth_deg") is None else float(s["sun_azimuth_deg"])
        strength = 0.85
        interior_energy = 120.0
    elif mode == "night":
        elev = -5.0 if s.get("sun_elevation_deg") is None else float(s["sun_elevation_deg"])
        azim = (210.0 + north_deg) % 360.0 if s.get("sun_azimuth_deg") is None else float(s["sun_azimuth_deg"])
        strength = 0.14
        sky.sun_disc = False
        interior_energy = 520.0
    else:  # golden
        elev = 14.0 if s.get("sun_elevation_deg") is None else float(s["sun_elevation_deg"])
        azim = (242.0 + north_deg) % 360.0 if s.get("sun_azimuth_deg") is None else float(s["sun_azimuth_deg"])
        strength = 0.72
        interior_energy = 320.0

    sky.sun_elevation = math.radians(elev)
    sky.sun_rotation = math.radians(azim)
    sky.air_density = 1.25
    sky.dust_density = 1.35 if mode == "golden" else 1.0
    bg.inputs["Strength"].default_value = strength

    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    # Warm interior practicals (2800K) visible through ray-traced glass in golden/night shots
    for floor in spec["building_model"].get("floors", []):
        z_light = (floor["elevation_mm"] + max(2200, floor["floor_to_floor_height_mm"] - 450)) * MM_TO_M
        for room in (floor.get("rooms", []) or [])[:8]:
            if room.get("is_exterior") or room.get("room_type") in ("courtyard", "parking", "balcony"):
                continue
            poly = room.get("polygon", [])
            if not poly:
                continue
            cx = sum(p["x"] for p in poly) / len(poly) * MM_TO_M
            cy = sum(p["y"] for p in poly) / len(poly) * MM_TO_M
            ldata = bpy.data.lights.new(name=f"int_{room['id']}", type="POINT")
            ldata.energy = interior_energy
            ldata.color = (1.0, 0.79, 0.56)
            ldata.shadow_soft_size = 0.35
            lobj = bpy.data.objects.new(name=f"int_{room['id']}", object_data=ldata)
            lobj.location = (cx, cy, z_light)
            bpy.context.collection.objects.link(lobj)


def _create_camera(name: str, pos: list[float], tgt: list[float], lens_mm: float = 32.0, fstop: float = 5.6, use_dof: bool = False):
    cam_data = bpy.data.cameras.new(name)
    cam_data.sensor_fit = "VERTICAL"
    cam_data.sensor_height = 24.0
    cam_data.lens = float(lens_mm)
    cam_data.clip_start = 0.1
    cam_data.clip_end = 500.0
    cam_obj = bpy.data.objects.new(name, cam_data)
    bpy.context.collection.objects.link(cam_obj)
    _aim_camera(cam_obj, pos, tgt)
    if use_dof:
        cam_data.dof.use_dof = True
        cam_data.dof.focus_distance = (Vector(tgt) - Vector(pos)).length
        cam_data.dof.aperture_fstop = float(fstop)
    return cam_obj


def _aim_camera(cam_obj, pos: list[float], tgt: list[float]) -> None:
    p = Vector(pos)
    t = Vector(tgt)
    cam_obj.location = p
    direction = t - p
    if direction.length > 1e-4:
        cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _encode_mp4(frames_dir: Path, out_mp4: Path, fps: int) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ARCHMIND_WARN ffmpeg not found; PNG frames preserved without MP4 encoding.", flush=True)
        return False
    pattern = str(frames_dir / "frame_%04d.png")
    cmd = [
        ffmpeg,
        "-y",
        "-framerate",
        str(fps),
        "-i",
        pattern,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        print(f"ARCHMIND_WARN ffmpeg failed: {res.stderr[-400:]}", flush=True)
        return False
    return True


def main() -> None:
    args = _parse_args()
    scene_path = Path(args.scene).resolve()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = json.loads(scene_path.read_text(encoding="utf-8"))

    _clear_scene()
    _configure_cycles(spec)

    glb_path = Path(args.glb).resolve() if args.glb else (scene_path.parent / (spec.get("glb_filename") or "model.glb"))
    if spec.get("has_attached_glb") and glb_path.is_file():
        print(f"ARCHMIND_INFO Importing canonical GLB: {glb_path.name}", flush=True)
        bpy.ops.import_scene.gltf(filepath=str(glb_path))
        _upgrade_imported_materials(spec)
    else:
        print("ARCHMIND_INFO Building canonical BuildingModel directly in bpy (mm -> m Z-up)", flush=True)
        _build_from_canonical_model(spec)

    _add_street_context(spec)
    _setup_lighting_and_sky(spec)

    scene = bpy.context.scene
    mode = spec.get("mode", "still")
    cameras = spec.get("cameras", [])

    if mode == "walkthrough" and spec.get("walkthrough"):
        wt = spec["walkthrough"]
        kfs = wt["keyframes"]
        fps = int(wt["fps"])
        frames_dir = out_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        cam_obj = _create_camera("WalkthroughCam", kfs[0]["blender_position_m"], kfs[0]["blender_target_m"], kfs[0]["lens_mm"])
        scene.camera = cam_obj
        scene.render.fps = fps
        total = len(kfs)
        for idx, kf in enumerate(kfs, start=1):
            _aim_camera(cam_obj, kf["blender_position_m"], kf["blender_target_m"])
            cam_obj.data.lens = float(kf["lens_mm"])
            scene.render.filepath = str(frames_dir / f"frame_{idx:04d}.png")
            bpy.ops.render.render(write_still=True)
            print(f"ARCHMIND_PROGRESS {round((idx / total) * 95.0, 1)}", flush=True)
        out_mp4 = out_dir / f"{spec['project_id']}_{wt['preset']}.mp4"
        encoded = _encode_mp4(frames_dir, out_mp4, fps)
        print(f"ARCHMIND_INFO Walkthrough done (mp4={'yes' if encoded else 'no'}): {out_mp4.name}", flush=True)
    elif mode == "multi_view":
        total = max(1, len(cameras))
        for idx, c in enumerate(cameras, start=1):
            cam_obj = _create_camera(
                f"Cam_{c['id']}",
                c["blender_position_m"],
                c["blender_target_m"],
                c["lens_mm"],
                c.get("fstop", 5.6),
                c.get("use_dof", False),
            )
            scene.camera = cam_obj
            scene.render.filepath = str(out_dir / f"{spec['project_id']}_{c['id']}.png")
            bpy.ops.render.render(write_still=True)
            print(f"ARCHMIND_PROGRESS {round((idx / total) * 100.0, 1)}", flush=True)
    else:
        target_id = spec.get("selected_camera_id", "front_hero")
        chosen = next((c for c in cameras if c["id"] == target_id), cameras[0])
        cam_obj = _create_camera(
            f"Cam_{chosen['id']}",
            chosen["blender_position_m"],
            chosen["blender_target_m"],
            chosen["lens_mm"],
            chosen.get("fstop", 5.6),
            chosen.get("use_dof", False),
        )
        scene.camera = cam_obj
        scene.render.filepath = str(out_dir / f"{spec['project_id']}_{chosen['id']}.png")
        bpy.ops.render.render(write_still=True)

    # Save metadata manifest alongside renders
    (out_dir / "render_manifest.json").write_text(
        json.dumps(
            {
                "project_id": spec["project_id"],
                "mode": mode,
                "is_illustrative": True,
                "label": spec["illustrative_label"],
                "blender_version": bpy.app.version_string,
                "resolution": [scene.render.resolution_x, scene.render.resolution_y],
                "samples": scene.cycles.samples,
                "device": scene.cycles.device,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print("ARCHMIND_PROGRESS 100.0", flush=True)


if __name__ == "__main__":
    main()
'''


def render_cycles_script_source() -> str:
    """Return standalone Blender Cycles Python script source."""
    return _STANDALONE_RENDER_SCRIPT
