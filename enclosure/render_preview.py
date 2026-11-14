"""Render a seamless orbiting/exploding GIF preview and export compact WebGL meshes."""

from __future__ import annotations

import base64
import gzip
import json
import math
from pathlib import Path
import subprocess
import tempfile

import build123d as bd
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from generate import build_enclosure
from params import EnclosureParams


def tessellate_part(
    part: bd.Part, tol: float = 0.08, ang_tol: float = 0.25
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (verts Nx3 float32, tris Mx3 int32, face_normals Mx3 float32)."""
    verts_raw, tris_raw = part.tessellate(tolerance=tol, angular_tolerance=ang_tol)
    verts = np.array([[float(v.X), float(v.Y), float(v.Z)] for v in verts_raw], dtype=np.float32)
    tris = np.array(tris_raw, dtype=np.int32)
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    norms = np.linalg.norm(fn, axis=1, keepdims=True)
    fn = fn / np.maximum(norms, 1e-12)
    return verts, tris, fn.astype(np.float32)


def build_prop_boards(p: EnclosureParams) -> dict[str, tuple[bd.Part, tuple[int, int, int]]]:
    """Construct representative 3D solids for the internal hardware stack."""
    # 1. Waveshare PI-ZERO-CASE-B (65 x 30 x 13 mm anodized aluminum armor with GPIO slot)
    alu_sk = bd.fillet(bd.Rectangle(65.0, 30.0).vertices(), 2.4)
    alu_bot = bd.Pos(0, 0, p.alu_bottom_z) * bd.extrude(alu_sk, amount=3.3)
    alu_top_sk = alu_sk - bd.Pos(0, 11.5) * bd.Rectangle(51.6, 5.8)
    alu_top = bd.Pos(0, 0, p.alu_bottom_z + 7.2) * bd.extrude(alu_top_sk, amount=5.8)
    # Corner pillars connecting top & bottom aluminum armor
    pillars = [
        bd.Pos(sx * 29.0, sy * 11.5, p.alu_bottom_z + 3.3)
        * bd.Cylinder(2.6, 3.9, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
    ]
    alu_part = alu_bot + alu_top
    for pil in pillars:
        alu_part += pil

    # 2. Raspberry Pi Zero 2 W PCB + Ports + protruding microSD card
    pi_sk = bd.fillet(bd.Rectangle(65.0, 30.0).vertices(), 3.0)
    holes = bd.Sketch() + [
        bd.Pos(sx * 29.0, sy * 11.5) * bd.Circle(1.375)
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
    ]
    pi_pcb = bd.Pos(0, 0, p.pi_bottom_z) * bd.extrude(pi_sk - holes, amount=p.pi_zero_pcb_thick)
    # MicroSD protruding 2.1 mm on left
    sd_card = bd.Pos(-32.5 - 1.05, 0.0, p.pi_bottom_z - 0.8) * bd.Box(
        4.2, 11.0, 1.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    )
    pi_pcb += sd_card

    # Silver connectors on Pi Zero (PWR USB, OTG USB, Mini-HDMI)
    pwr_usb = bd.Pos(p.pwr_usb_center_x, -13.0, p.pi_top_z) * bd.Box(
        7.6, 5.6, 2.8, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    )
    otg_usb = bd.Pos(-32.5 + 41.4, -13.0, p.pi_top_z) * bd.Box(
        7.6, 5.6, 2.8, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    )
    hdmi = bd.Pos(-32.5 + 12.4, -12.2, p.pi_top_z) * bd.Box(
        11.2, 7.4, 3.1, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    )
    pi_ports = pwr_usb + otg_usb + hdmi

    # 3. Unicorn HAT Mini PCB (ONLY 2 +Y holes!) + 2x20 female header + 4 tactile switches
    uni_holes = bd.Pos(-29.0, 11.5) * bd.Circle(1.375) + bd.Pos(29.0, 11.5) * bd.Circle(1.375)
    uni_pcb = bd.Pos(0, 0, p.unicorn_bottom_z) * bd.extrude(
        pi_sk - uni_holes, amount=p.unicorn_pcb_thick
    )
    header = bd.Pos(0, 11.5, p.unicorn_bottom_z - 8.5) * bd.Box(
        50.8, 5.0, 8.5, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    )
    uni_pcb += header

    switches = bd.Part() + [
        bd.Pos(bx_s, by_s, p.unicorn_top_z)
        * bd.Box(2.9, 4.0, p.btn_switch_height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        for bx_s in (p.btn_x_left, p.btn_x_right)
        for by_s in (p.btn_y_bottom, p.btn_y_top)
    ]

    return {
        "alu_armor": (alu_part, (94, 108, 128)),
        "pi_pcb": (pi_pcb, (34, 124, 78)),
        "pi_ports": (pi_ports, (198, 208, 222)),
        "unicorn_pcb": (uni_pcb, (30, 34, 44)),
        "switches": (switches, (218, 142, 42)),
    }


def zbuffer_render_frame(
    mesh_items: list[tuple[np.ndarray, np.ndarray, np.ndarray, tuple[int, int, int], float]],
    led_points: list[tuple[float, float, float, tuple[int, int, int]]],
    diff_pixels: list[tuple[float, float, float, tuple[int, int, int]]],
    elev_deg: float,
    azim_deg: float,
    w: int = 960,
    h: int = 560,
    scale: float = 10.6,
) -> Image.Image:
    """Fast NumPy Z-buffered triangle renderer with studio 3-point lighting & specular."""
    az = math.radians(azim_deg)
    el = math.radians(elev_deg)
    fwd = np.array(
        [-math.cos(el) * math.sin(az), -math.cos(el) * math.cos(az), -math.sin(el)],
        dtype=np.float32,
    )
    fwd /= np.linalg.norm(fwd)
    up_w = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    right = np.cross(fwd, up_w)
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)

    center = np.array([0.0, 0.0, 11.2], dtype=np.float32)

    # Studio lights (key, cool rim, warm fill)
    l_key = np.array([-0.38, -0.52, 0.76], dtype=np.float32)
    l_key /= np.linalg.norm(l_key)
    l_rim = np.array([0.65, 0.45, 0.60], dtype=np.float32)
    l_rim /= np.linalg.norm(l_rim)
    view_dir = -fwd
    half_vec = l_key + view_dir
    half_vec /= np.linalg.norm(half_vec)

    # Subtle vertical dark-studio gradient background
    ys_bg = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    bg = np.empty((h, w, 3), dtype=np.uint8)
    bg[..., 0] = (14 + 10 * ys_bg).astype(np.uint8)
    bg[..., 1] = (17 + 12 * ys_bg).astype(np.uint8)
    bg[..., 2] = (24 + 16 * ys_bg).astype(np.uint8)

    fb = bg.copy()
    zb = np.zeros((h, w), dtype=np.float32)  # Stores 1/depth (strictly linear in screen space!)

    cx_px = 0.5 * w
    cy_px = 0.52 * h
    cam_dist = 320.0

    for verts, tris, fn, base_rgb, z_shift in mesh_items:
        v_shifted = verts.copy()
        v_shifted[:, 2] += z_shift
        rel = v_shifted - center

        vx = rel @ right
        vy = rel @ up
        vz = rel @ view_dir  # Larger vz = closer to camera

        depth = np.maximum(cam_dist - vz * 0.85, 40.0)
        inv_d = 1.0 / depth
        persp = cam_dist * inv_d
        sx = cx_px + vx * scale * persp
        sy = cy_px - vy * scale * persp

        # Screen-space triangle vertices
        tx0, ty0, tz0 = sx[tris[:, 0]], sy[tris[:, 0]], inv_d[tris[:, 0]]
        tx1, ty1, tz1 = sx[tris[:, 1]], sy[tris[:, 1]], inv_d[tris[:, 1]]
        tx2, ty2, tz2 = sx[tris[:, 2]], sy[tris[:, 2]], inv_d[tris[:, 2]]

        # Signed 2D area (note Y is flipped downward on screen, so CCW in 3D has area2 < 0)
        area2 = (tx1 - tx0) * (ty2 - ty0) - (ty1 - ty0) * (tx2 - tx0)
        vis = area2 < -1e-3  # Back-face cull!
        if not np.any(vis):
            continue

        idx = np.nonzero(vis)[0]
        tx0, ty0, tz0 = tx0[idx], ty0[idx], tz0[idx]
        tx1, ty1, tz1 = tx1[idx], ty1[idx], tz1[idx]
        tx2, ty2, tz2 = tx2[idx], ty2[idx], tz2[idx]
        inv_area = 1.0 / area2[idx]
        fn_vis = fn[idx]

        # Phong lighting per face
        ndotl1 = np.maximum(fn_vis @ l_key, 0.0)
        ndotl2 = np.maximum(fn_vis @ l_rim, 0.0)
        spec = np.power(np.maximum(fn_vis @ half_vec, 0.0), 22.0)

        br = np.array(base_rgb, dtype=np.float32)
        shade = 0.25 + 0.56 * ndotl1 + 0.24 * ndotl2
        cols = np.clip(shade[:, None] * br[None, :] + (spec * 46.0)[:, None], 0, 255).astype(
            np.uint8
        )

        x_min = np.maximum(np.floor(np.minimum(np.minimum(tx0, tx1), tx2)).astype(np.int32), 0)
        x_max = np.minimum(np.ceil(np.maximum(np.maximum(tx0, tx1), tx2)).astype(np.int32), w - 1)
        y_min = np.maximum(np.floor(np.minimum(np.minimum(ty0, ty1), ty2)).astype(np.int32), 0)
        y_max = np.minimum(np.ceil(np.maximum(np.maximum(ty0, ty1), ty2)).astype(np.int32), h - 1)

        for i in range(len(idx)):
            x0i, x1i = x_min[i], x_max[i]
            y0i, y1i = y_min[i], y_max[i]
            if x0i > x1i or y0i > y1i:
                continue
            px = np.arange(x0i, x1i + 1, dtype=np.float32)[None, :] + 0.5
            py = np.arange(y0i, y1i + 1, dtype=np.float32)[:, None] + 0.5

            ax, ay = tx0[i], ty0[i]
            bx, by = tx1[i], ty1[i]
            cx, cy = tx2[i], ty2[i]
            ia = inv_area[i]  # negative

            w0 = ((bx - px) * (cy - py) - (by - py) * (cx - px)) * ia
            w1 = ((cx - px) * (ay - py) - (cy - py) * (ax - px)) * ia
            w2 = 1.0 - w0 - w1

            inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
            if not np.any(inside):
                continue

            z_interp = w0 * tz0[i] + w1 * tz1[i] + w2 * tz2[i]
            z_patch = zb[y0i : y1i + 1, x0i : x1i + 1]
            win = inside & (z_interp > z_patch)
            if np.any(win):
                z_patch[win] = z_interp[win]
                fb[y0i : y1i + 1, x0i : x1i + 1][win] = cols[i]

    img = Image.fromarray(fb, mode="RGB")

    # Overlay depth-tested emissive SMD LED glows + soft square diffuser glow
    glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer)

    for lx, ly, lz, rgb in led_points:
        rel = np.array([lx, ly, lz], dtype=np.float32) - center
        vx = float(rel @ right)
        vy = float(rel @ up)
        vz = float(rel @ view_dir)
        depth = max(cam_dist - vz * 0.85, 40.0)
        inv_d_test = 1.0 / max(depth - 0.7, 1.0)
        persp = cam_dist / depth
        px = int(round(cx_px + vx * scale * persp))
        py = int(round(cy_px - vy * scale * persp))
        if 0 <= px < w and 0 <= py < h and inv_d_test >= zb[py, px]:
            r_px = max(2, int(round(0.95 * scale * persp)))
            gdraw.ellipse((px - r_px * 2, py - r_px * 2, px + r_px * 2, py + r_px * 2), fill=(*rgb, 95))
            gdraw.ellipse((px - r_px, py - r_px, px + r_px, py + r_px), fill=(*rgb, 245))

    for dx, dy, dz, rgba in diff_pixels:
        rel = np.array([dx, dy, dz], dtype=np.float32) - center
        vx = float(rel @ right)
        vy = float(rel @ up)
        vz = float(rel @ view_dir)
        depth = max(cam_dist - vz * 0.85, 40.0)
        inv_d_test = 1.0 / max(depth - 0.9, 1.0)
        persp = cam_dist / depth
        px = int(round(cx_px + vx * scale * persp))
        py = int(round(cy_px - vy * scale * persp))
        if 0 <= px < w and 0 <= py < h and inv_d_test >= zb[py, px]:
            # Project tilted square pixel cell onto screen!
            half = 1.12
            corners_3d = [
                np.array([dx - half, dy - half, dz], dtype=np.float32) - center,
                np.array([dx + half, dy - half, dz], dtype=np.float32) - center,
                np.array([dx + half, dy + half, dz], dtype=np.float32) - center,
                np.array([dx - half, dy + half, dz], dtype=np.float32) - center,
            ]
            pts_2d = []
            for c3 in corners_3d:
                cvx, cvy, cvz = float(c3 @ right), float(c3 @ up), float(c3 @ view_dir)
                cp = cam_dist / max(cam_dist - cvz * 0.85, 40.0)
                pts_2d.append((cx_px + cvx * scale * cp, cy_px - cvy * scale * cp))
            gdraw.polygon(pts_2d, fill=rgba)

    glow_soft = glow_layer.filter(ImageFilter.GaussianBlur(radius=1.8))
    out = Image.alpha_composite(img.convert("RGBA"), glow_soft)
    out = Image.alpha_composite(out, glow_layer)
    return out.convert("RGB")


def hsl_to_rgb(h_deg: float, s: float = 0.92, l: float = 0.58) -> tuple[int, int, int]:
    c = (1.0 - abs(2.0 * l - 1.0)) * s
    x = c * (1.0 - abs(((h_deg / 60.0) % 2.0) - 1.0))
    m = l - 0.5 * c
    seg = int(h_deg // 60.0) % 6
    rgb1 = [
        (c, x, 0.0),
        (x, c, 0.0),
        (0.0, c, x),
        (0.0, x, c),
        (x, 0.0, c),
        (c, 0.0, x),
    ][seg]
    return (
        int(round((rgb1[0] + m) * 255)),
        int(round((rgb1[1] + m) * 255)),
        int(round((rgb1[2] + m) * 255)),
    )


def led_pattern(col: int, row: int, phase: float) -> tuple[tuple[int, int, int], float]:
    """Smooth looping rainbow wave + arcade pixel sparkle across 17x7."""
    # Phase is 0..1 over the full GIF loop so LED animation loops seamlessly too!
    angle = 2.0 * math.pi * phase
    wave = 3.0 + 2.15 * math.sin(col * 0.44 - 2.0 * angle)
    dist = abs(row - wave)
    if dist < 1.25:
        intensity = max(0.0, 1.0 - dist * 0.72)
        hue = (col * 18.0 + phase * 360.0) % 360.0
        return hsl_to_rgb(hue, 0.95, 0.60), intensity
    return (30, 34, 42), 0.0


def quantize_mesh_for_webgl(verts: np.ndarray, tris: np.ndarray) -> dict:
    """Quantize vertices to 0.01 mm int16 and pack flat arrays for compact WebGL embedding."""
    q_verts = np.round(verts * 100.0).astype(np.int16).flatten().tolist()
    q_tris = tris.astype(np.uint16).flatten().tolist()
    return {"v": q_verts, "i": q_tris}


def main() -> None:
    p = EnclosureParams()
    repo_root = Path(__file__).resolve().parent.parent
    docs_dir = repo_root / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    print("1/4 Tessellating parametric CAD solids & hardware props...")
    asm = build_enclosure(p)
    props = build_prop_boards(p)

    cad_top = tessellate_part(asm["top_shell_asm"], tol=0.07, ang_tol=0.22)
    cad_dif = tessellate_part(asm["diffuser_asm"], tol=0.07, ang_tol=0.22)
    cad_bot = tessellate_part(asm["bottom_shell_asm"], tol=0.07, ang_tol=0.22)

    prop_meshes = {
        name: (tessellate_part(part, tol=0.10, ang_tol=0.28), color)
        for name, (part, color) in props.items()
    }

    # Export gzipped WebGL bundle for docs/enclosure.html
    webgl_bundle = {
        "total_height": round(p.total_height, 2),
        "unicorn_top_z": round(p.unicorn_top_z, 2),
        "grid_cx": round(p.grid_center_x, 3),
        "grid_cy": round(p.grid_center_y, 3),
        "pitch_x": round(p.led_pitch_x, 4),
        "pitch_y": round(p.led_pitch_y, 4),
        "parts": {
            "bottom_shell": quantize_mesh_for_webgl(cad_bot[0], cad_bot[1]),
            "alu_armor": quantize_mesh_for_webgl(prop_meshes["alu_armor"][0][0], prop_meshes["alu_armor"][0][1]),
            "pi_pcb": quantize_mesh_for_webgl(prop_meshes["pi_pcb"][0][0], prop_meshes["pi_pcb"][0][1]),
            "pi_ports": quantize_mesh_for_webgl(prop_meshes["pi_ports"][0][0], prop_meshes["pi_ports"][0][1]),
            "unicorn_pcb": quantize_mesh_for_webgl(prop_meshes["unicorn_pcb"][0][0], prop_meshes["unicorn_pcb"][0][1]),
            "switches": quantize_mesh_for_webgl(prop_meshes["switches"][0][0], prop_meshes["switches"][0][1]),
            "top_shell": quantize_mesh_for_webgl(cad_top[0], cad_top[1]),
            "diffuser": quantize_mesh_for_webgl(cad_dif[0], cad_dif[1]),
        },
    }
    raw_json = json.dumps(webgl_bundle, separators=(",", ":")).encode("utf-8")
    gz_b64 = base64.b64encode(gzip.compress(raw_json, compresslevel=9)).decode("ascii")
    bundle_path = Path(tempfile.gettempdir()) / "enclosure_webgl_bundle.b64"
    bundle_path.write_text(gz_b64)
    print(f"2/4 Exported WebGL mesh bundle: {len(raw_json)/1024:.1f} KB raw -> {len(gz_b64)/1024:.1f} KB gzipped b64")

    # Render 120-frame seamless 24fps animation (5.0 seconds full 360 orbit + smooth explode/collapse!)
    n_frames = 120
    fps = 24
    render_w, render_h = 960, 560
    out_w, out_h = 680, 396

    print(f"3/4 Rendering {n_frames} Z-buffered supersampled frames ({render_w}x{render_h} -> {out_w}x{out_h})...")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        keyframes: list[Image.Image] = []

        for f in range(n_frames):
            phase = f / n_frames  # 0.0 -> 1.0 seamless

            # Smooth 360-deg orbit + gentle elevation rock (even dips slightly to show back window!)
            azim = -34.0 + 360.0 * phase
            # Smooth explode curve: closed [0..0.14], ease-out explode [0.14..0.38],
            # hold exploded [0.38..0.66], ease-in-out snap shut [0.66..0.90], closed [0.90..1.0]
            if phase < 0.14:
                ex = 0.0
            elif phase < 0.38:
                u = (phase - 0.14) / 0.24
                ex = 0.5 * (1.0 - math.cos(math.pi * u))
            elif phase < 0.66:
                ex = 1.0
            elif phase < 0.90:
                u = (phase - 0.66) / 0.24
                ex = 0.5 * (1.0 + math.cos(math.pi * u))
            else:
                ex = 0.0

            elev = 31.0 - 9.0 * math.sin(2.0 * math.pi * phase)

            z_bot = -15.5 * ex
            z_alu = -6.5 * ex
            z_uni = +3.5 * ex
            z_top = +15.0 * ex
            z_dif = +23.5 * ex

            meshes = [
                (cad_bot[0], cad_bot[1], cad_bot[2], (52, 59, 74), z_bot),
                (prop_meshes["alu_armor"][0][0], prop_meshes["alu_armor"][0][1], prop_meshes["alu_armor"][0][2], prop_meshes["alu_armor"][1], z_alu),
                (prop_meshes["pi_pcb"][0][0], prop_meshes["pi_pcb"][0][1], prop_meshes["pi_pcb"][0][2], prop_meshes["pi_pcb"][1], z_alu),
                (prop_meshes["pi_ports"][0][0], prop_meshes["pi_ports"][0][1], prop_meshes["pi_ports"][0][2], prop_meshes["pi_ports"][1], z_alu),
                (prop_meshes["unicorn_pcb"][0][0], prop_meshes["unicorn_pcb"][0][1], prop_meshes["unicorn_pcb"][0][2], prop_meshes["unicorn_pcb"][1], z_uni),
                (prop_meshes["switches"][0][0], prop_meshes["switches"][0][1], prop_meshes["switches"][0][2], prop_meshes["switches"][1], z_uni),
                (cad_top[0], cad_top[1], cad_top[2], (46, 52, 66), z_top),
                (cad_dif[0], cad_dif[1], cad_dif[2], (236, 240, 246), z_dif),
            ]

            led_pts = []
            diff_px = []
            diff_glow_factor = max(0.0, 1.0 - ex * 1.45)
            for c in range(p.led_cols):
                lx = p.grid_center_x + (c - 8.0) * p.led_pitch_x
                for r in range(p.led_rows):
                    ly = p.grid_center_y + (r - 3.0) * p.led_pitch_y
                    rgb, inten = led_pattern(c, r, phase)
                    if inten > 0.04:
                        led_pts.append((lx, ly, p.unicorn_top_z + 0.55 + z_uni, rgb))
                        if diff_glow_factor > 0.02:
                            alpha = int(round(225 * inten * diff_glow_factor))
                            diff_px.append((lx, ly, p.total_height + 0.08 + z_dif, (*rgb, alpha)))

            hi_img = zbuffer_render_frame(
                meshes,
                led_pts,
                diff_px,
                elev_deg=elev,
                azim_deg=azim,
                w=render_w,
                h=render_h,
                scale=7.3,
            )
            lo_img = hi_img.resize((out_w, out_h), Image.Resampling.LANCZOS)
            lo_img.save(tmp / f"frame_{f:04d}.png")
            if f in (0, 28, 56, 84):
                keyframes.append(lo_img)

        # Save 2x2 QA contact sheet of animation keyframes
        sheet = Image.new("RGB", (out_w * 2, out_h * 2), (16, 19, 26))
        for idx_k, kf in enumerate(keyframes):
            sheet.paste(kf, ((idx_k % 2) * out_w, (idx_k // 2) * out_h))
        qa_path = Path(tempfile.gettempdir()) / "enclosure_anim_qa.png"
        sheet.save(qa_path)

        gif_out = docs_dir / "enclosure_preview.gif"
        palette_png = tmp / "palette.png"
        print("4/4 Encoding high-quality looping GIF via ffmpeg two-pass palette...")
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-framerate",
                str(fps),
                "-i",
                str(tmp / "frame_%04d.png"),
                "-vf",
                "palettegen=max_colors=256:stats_mode=diff",
                str(palette_png),
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-framerate",
                str(fps),
                "-i",
                str(tmp / "frame_%04d.png"),
                "-i",
                str(palette_png),
                "-lavfi",
                "paletteuse=dither=sierra2_4a:diff_mode=rectangle",
                "-loop",
                "0",
                str(gif_out),
            ],
            check=True,
            capture_output=True,
        )
        print(f"Done! Saved {gif_out} ({gif_out.stat().st_size / (1024*1024):.2f} MB)")


if __name__ == "__main__":
    main()
