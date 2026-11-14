"""Generate STEP, STL, and multi-color Bambu 3MF files for the Unicorn HAT Mini + Pi Zero 2 W case."""

from __future__ import annotations

from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

import build123d as bd

from params import EnclosureParams


def _rounded_rect_sketch(w: float, h: float, r: float) -> bd.Sketch:
    rect = bd.Rectangle(w, h)
    if r > 0:
        rect = bd.fillet(rect.vertices(), min(r, 0.49 * min(w, h)))
    return rect


def _stadium_xz_solid(width_x: float, height_z: float, depth_y: float, r: float) -> bd.Part:
    """Create a Y-extruded rounded rectangle centered at the origin."""
    sk = _rounded_rect_sketch(width_x, height_z, min(r, 0.49 * min(width_x, height_z)))
    return bd.Rot(90, 0, 0) * bd.extrude(sk, amount=depth_y / 2.0, both=True)


def _stadium_yz_solid(width_y: float, height_z: float, depth_x: float, r: float) -> bd.Part:
    """Create an X-extruded rounded rectangle centered at the origin."""
    sk = _rounded_rect_sketch(width_y, height_z, min(r, 0.49 * min(width_y, height_z)))
    return bd.Rot(0, 90, 0) * bd.extrude(sk, amount=depth_x / 2.0, both=True)


def build_enclosure(p: EnclosureParams = EnclosureParams()) -> dict[str, bd.Part]:
    """Construct all solids in right-handed assembly coordinates (Z=0 back -> Z=H front)."""
    H = p.total_height

    # 1. Master exterior envelope (with print-friendly 0.60 mm top/bottom rim chamfers)
    outer_sk = _rounded_rect_sketch(p.outer_length, p.outer_width, p.outer_corner_radius)
    envelope = bd.extrude(outer_sk, amount=H)
    chamf = min(p.outer_chamfer, 0.60)
    top_bot_edges = [
        e for e in envelope.edges()
        if abs(e.center().Z - 0.0) < 1e-3 or abs(e.center().Z - H) < 1e-3
    ]
    envelope = bd.chamfer(top_bot_edges, length=chamf)

    # -------------------------------------------------------------------------
    # PART 1 & 2: TOP SHELL + 0.4 MM DIFFUSER SHEET
    # -------------------------------------------------------------------------
    top_splitter = bd.Pos(0, 0, p.split_z + (H - p.split_z) / 2.0 + 1.0) * bd.Box(
        p.outer_length + 10.0, p.outer_width + 10.0, H - p.split_z + 2.0
    )
    top_shell = envelope & top_splitter

    # Hollow interior up to baffle_bottom_z
    inner_sk = _rounded_rect_sketch(p.inner_length, p.inner_width, p.inner_corner_radius)
    main_cavity = bd.Pos(0, 0, p.split_z - 1.0) * bd.extrude(
        inner_sk, amount=(p.baffle_bottom_z - (p.split_z - 1.0))
    )
    top_shell -= main_cavity

    # Diffuser display aperture (overlaps outer baffle wall by 0.28 mm per side)
    cell_w = p.led_pitch_x - p.baffle_wall_thick
    cell_h = p.led_pitch_y - p.baffle_wall_thick
    grid_open_w = (p.led_cols - 1) * p.led_pitch_x + cell_w
    grid_open_h = (p.led_rows - 1) * p.led_pitch_y + cell_h
    diff_w = grid_open_w + 0.56
    diff_h = grid_open_h + 0.56
    diff_r = 0.80

    diff_sk = bd.Pos(p.grid_center_x, p.grid_center_y) * _rounded_rect_sketch(diff_w, diff_h, diff_r)
    diffuser_cut = bd.Pos(0, 0, p.diffuser_bottom_z) * bd.extrude(
        diff_sk, amount=p.diffuser_thick + 0.5
    )
    top_shell -= diffuser_cut

    diffuser_sheet = bd.Pos(0, 0, p.diffuser_bottom_z) * bd.extrude(
        diff_sk, amount=p.diffuser_thick
    )

    # 17x7 dark pixel baffle grid (119 isolated square light wells)
    pixel_centers = [
        (
            p.grid_center_x + (c - (p.led_cols - 1) / 2.0) * p.led_pitch_x,
            p.grid_center_y + (r - (p.led_rows - 1) / 2.0) * p.led_pitch_y,
        )
        for c in range(p.led_cols)
        for r in range(p.led_rows)
    ]
    pixel_sk = bd.Sketch() + [
        bd.Pos(px, py) * bd.Rectangle(cell_w, cell_h) for px, py in pixel_centers
    ]
    baffle_wells = bd.Pos(0, 0, p.baffle_bottom_z - 0.2) * bd.extrude(
        pixel_sk, amount=p.baffle_depth + 0.205
    )
    top_shell -= baffle_wells

    # 4x Corner PCB-stop bosses + tapered M2.5 self-centering alignment pins for Unicorn HAT Mini
    # Note: align_pin_len (1.20 mm) stays inside the 1.60 mm Unicorn PCB -> clears aluminum case screws!
    hole_xs = (-0.5 * p.mount_hole_span_x, +0.5 * p.mount_hole_span_x)
    hole_ys = (-0.5 * p.mount_hole_span_y, +0.5 * p.mount_hole_span_y)
    boss_h = (p.baffle_bottom_z + 0.40) - p.unicorn_top_z
    for hx in hole_xs:
        for hy in hole_ys:
            boss = bd.Pos(hx, hy, p.unicorn_top_z) * bd.Cylinder(
                radius=0.5 * p.boss_diam,
                height=boss_h,
                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
            )
            pin = bd.Pos(hx, hy, p.unicorn_top_z - p.align_pin_len) * bd.Cone(
                bottom_radius=0.5 * (p.align_pin_diam - 0.35),
                top_radius=0.5 * p.align_pin_diam,
                height=p.align_pin_len + 0.20,
                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
            )
            top_shell += boss + pin

    # 4x Built-in Vertical-Cantilever Flex Buttons (A, B on left; X, Y on right)
    for sx in (-1.0, +1.0):
        bx = sx * p.btn_offset_x
        for sy in (-1.0, +1.0):
            by = sy * p.btn_offset_y
            gap = p.btn_slot_gap

            # 1) Interior switch-body pocket
            pocket_y_min = min(by - 0.5 * p.btn_cap_h - gap, sy * p.btn_arm_end_y)
            pocket_y_max = max(by + 0.5 * p.btn_cap_h + gap, sy * p.btn_arm_end_y)
            pocket_cy = 0.5 * (pocket_y_min + pocket_y_max)
            pocket_h = abs(pocket_y_max - pocket_y_min)
            pocket_w = p.btn_cap_w + 2.0 * gap + 0.40
            sw_pocket = bd.Pos(bx, pocket_cy, p.unicorn_top_z - 0.5) * bd.Box(
                pocket_w,
                pocket_h,
                (H - p.btn_cap_thick) - (p.unicorn_top_z - 0.5),
                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
            )
            top_shell -= sw_pocket

            # 2) Living-hinge thinning pocket (0.60 mm = 3-layer flex beam)
            hinge_y0 = by + sy * (0.5 * p.btn_cap_h)
            hinge_y1 = sy * (p.btn_arm_end_y + 0.15)
            hinge_cy = 0.5 * (hinge_y0 + hinge_y1)
            hinge_len = abs(hinge_y1 - hinge_y0)
            hinge_relief = bd.Pos(bx, hinge_cy, p.unicorn_top_z - 0.5) * bd.Box(
                p.btn_arm_w + 2.0 * gap + 0.40,
                hinge_len,
                (H - p.btn_flex_thick) - (p.unicorn_top_z - 0.5),
                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
            )
            top_shell -= hinge_relief

            # 3) U-shaped through-slot isolating button pad & flex arm on 3 sides
            arm_mid_y = 0.5 * (by + sy * p.btn_arm_end_y)
            arm_span_y = abs(sy * p.btn_arm_end_y - by)

            outer_pad = bd.Pos(bx, by) * _rounded_rect_sketch(
                p.btn_cap_w + 2.0 * gap,
                p.btn_cap_h + 2.0 * gap,
                p.btn_cap_corner_r + gap,
            )
            outer_arm = bd.Pos(bx, arm_mid_y) * bd.Rectangle(
                p.btn_arm_w + 2.0 * gap, arm_span_y
            )
            outer_u = outer_pad + outer_arm

            inner_pad = bd.Pos(bx, by) * _rounded_rect_sketch(
                p.btn_cap_w, p.btn_cap_h, p.btn_cap_corner_r
            )
            inner_arm_mid_y = 0.5 * (by + sy * (p.btn_arm_end_y + 1.0))
            inner_arm_span_y = abs(sy * (p.btn_arm_end_y + 1.0) - by)
            inner_arm = bd.Pos(bx, inner_arm_mid_y) * bd.Rectangle(
                p.btn_arm_w, inner_arm_span_y
            )
            kept_tongue = inner_pad + inner_arm

            u_slot_sk = outer_u - kept_tongue
            u_slot_cut = bd.Pos(0, 0, p.unicorn_top_z - 0.5) * bd.extrude(
                u_slot_sk, amount=(H - p.unicorn_top_z + 1.0)
            )
            top_shell -= u_slot_cut

            # 4) Cylindrical switch-actuator plunger behind button cap
            plunger_z0 = p.unicorn_top_z + p.btn_switch_height + p.btn_pretravel_gap
            plunger_z1 = H - 0.5 * p.btn_cap_thick
            plunger = bd.Pos(bx, by, plunger_z0) * bd.Cylinder(
                radius=0.5 * p.btn_plunger_diam,
                height=plunger_z1 - plunger_z0,
                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
            )
            top_shell += plunger

            # 5) Flush-friendly recessed tactile ring on exterior button face
            ring_sk = bd.Pos(bx, by) * (bd.Circle(1.15) - bd.Circle(0.65))
            ring_cut = bd.Pos(0, 0, H - 0.20) * bd.extrude(ring_sk, amount=0.30)
            top_shell -= ring_cut

    # Snap-fit stepped rabbet inside bottom rim of Top Shell
    rabbet_expand = p.snap_lip_thick + p.snap_clearance
    rabbet_sk = _rounded_rect_sketch(
        p.inner_length + 2.0 * rabbet_expand,
        p.inner_width + 2.0 * rabbet_expand,
        p.inner_corner_radius + rabbet_expand,
    )
    rabbet_cut = bd.Pos(0, 0, p.split_z - 0.2) * bd.extrude(
        rabbet_sk, amount=p.snap_lip_height + 0.40
    )
    top_shell -= rabbet_cut

    # 45-degree snap detent grooves along top & bottom long walls (x in [-16, +8])
    snap_z = p.split_z + 0.55 * p.snap_lip_height
    snap_span_x = 24.0
    snap_cx = -4.0
    rabbet_half_y = 0.5 * p.inner_width + rabbet_expand
    diag = 1.41421356 * p.snap_ridge_depth
    for sy in (-1.0, +1.0):
        groove = (
            bd.Pos(snap_cx, sy * rabbet_half_y, snap_z)
            * bd.Rot(45, 0, 0)
            * bd.Box(snap_span_x, diag, diag)
        )
        top_shell -= groove

    # 360-deg Mid-Stack Cross-Flow Convection Vents (between top aluminum plate & Unicorn PCB)
    # Positioned strictly below unicorn_bottom_z (17.10 mm) so zero LED light leaks sideways!
    rabbet_top_z = p.split_z + p.snap_lip_height + 0.20
    vent_z_min = rabbet_top_z + 0.55
    vent_z_max = p.unicorn_bottom_z - 0.45
    vent_h = max(3.60, vent_z_max - vent_z_min)
    vent_cz = 0.5 * (vent_z_min + vent_z_max)
    vent_w = p.side_vent_width

    # Top wall (+Y): 11 chimney exhaust slots across full width
    for i in range(11):
        vx = -20.0 + i * 4.0
        slot = bd.Pos(vx, 0.5 * p.outer_width - 1.5, vent_cz) * _stadium_xz_solid(
            vent_w, vent_h, 8.0, 0.5 * vent_w
        )
        top_shell -= slot

    # Bottom wall (-Y): 7 cool-air intake slots left of the PWR micro-USB shroud
    for i in range(7):
        vx = -22.0 + i * 4.0
        slot = bd.Pos(vx, -0.5 * p.outer_width + 1.5, vent_cz) * _stadium_xz_solid(
            vent_w, vent_h, 8.0, 0.5 * vent_w
        )
        top_shell -= slot

    # Left & Right short walls (±X): 3 cross-breeze slots per side
    for sx in (-1.0, +1.0):
        for vy in (-4.0, 0.0, +4.0):
            slot = bd.Pos(sx * (0.5 * p.outer_length - 1.5), vy, vent_cz) * _stadium_yz_solid(
                vent_w, vent_h, 8.0, 0.5 * vent_w
            )
            top_shell -= slot

    # Subtle fingernail pry groove on left short edge at split seam
    pry = bd.Pos(-0.5 * p.outer_length, 0.0, p.split_z + 0.35) * bd.Box(1.00, 6.50, 0.80)
    top_shell -= pry

    # Exterior micro-USB plug overmold shroud relief (shared across split line)
    usb_cz = p.pi_top_z + 1.60
    wall_cy = -0.5 * p.outer_width + 0.5 * p.pwr_usb_shroud_depth
    shroud_cut = bd.Pos(p.pwr_usb_center_x, wall_cy, usb_cz) * _stadium_xz_solid(
        p.pwr_usb_shroud_w, p.pwr_usb_shroud_h, p.pwr_usb_shroud_depth + 1.0, 2.2
    )
    top_shell -= shroud_cut

    # -------------------------------------------------------------------------
    # PART 3: BOTTOM SHELL (ALUMINUM CASE CRADLE + OPEN HEATSINK WINDOW + USB)
    # -------------------------------------------------------------------------
    bot_splitter = bd.Pos(0, 0, 0.5 * p.split_z - 0.5) * bd.Box(
        p.outer_length + 10.0, p.outer_width + 10.0, p.split_z + 1.0
    )
    bottom_shell = envelope & bot_splitter

    # Hollow interior from back_lip_thick (1.40 mm) upward to cradle 65 x 30 x 13 mm aluminum case
    bot_cavity = bd.Pos(0, 0, p.back_lip_thick) * bd.extrude(
        inner_sk, amount=p.split_z + 5.0
    )
    bottom_shell -= bot_cavity

    # Open Back Heatsink Window (50.0 x 21.6 mm) exposing anodized aluminum heatsink directly to air
    win_sk = _rounded_rect_sketch(
        p.heatsink_win_length, p.heatsink_win_width, p.heatsink_win_radius
    )
    win_cut = bd.Pos(0, 0, -0.2) * bd.extrude(win_sk, amount=p.back_lip_thick + 0.5)
    bottom_shell -= win_cut

    # Chamfer exterior edge of the back heatsink window on Z=0 for a clean framed look
    win_bottom_edges = [
        e for e in bottom_shell.edges()
        if abs(e.center().Z - 0.0) < 1e-3
        and abs(e.center().X) < 0.5 * p.heatsink_win_length + 1.0
        and abs(e.center().Y) < 0.5 * p.heatsink_win_width + 1.0
    ]
    if win_bottom_edges:
        bottom_shell = bd.chamfer(win_bottom_edges, length=0.50)

    # 4x Internal screw-head relief pockets in the 1.40 mm back retaining lip
    # Ensures flat seating even if PI-ZERO-CASE-B bottom M2.5 screws sit slightly proud
    for hx in hole_xs:
        for hy in hole_ys:
            screw_relief = bd.Pos(hx, hy, p.back_lip_thick - 0.80) * bd.Cylinder(
                radius=3.20,
                height=1.20,
                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
            )
            bottom_shell -= screw_relief

    # Perimeter snap-fit tongue rising above split_z
    tongue_outer_sk = _rounded_rect_sketch(
        p.inner_length + 2.0 * p.snap_lip_thick,
        p.inner_width + 2.0 * p.snap_lip_thick,
        p.inner_corner_radius + p.snap_lip_thick,
    )
    tongue_sk = tongue_outer_sk - inner_sk
    tongue = bd.Pos(0, 0, p.split_z - 0.20) * bd.extrude(
        tongue_sk, amount=p.snap_lip_height + 0.20
    )
    bottom_shell += tongue

    # Matching 45-degree snap ridges on outer face of long-wall tongues
    tongue_half_y = 0.5 * p.inner_width + p.snap_lip_thick
    snap_span_bot = 22.0
    for sy in (-1.0, +1.0):
        ridge = (
            bd.Pos(snap_cx, sy * tongue_half_y, snap_z)
            * bd.Rot(45, 0, 0)
            * bd.Box(snap_span_bot, diag, diag)
        )
        bottom_shell += ridge
    bottom_shell -= bd.Pos(0, 0, p.back_lip_thick) * bd.extrude(inner_sk, amount=p.split_z + 5.0)

    # Internal blind pocket on left wall (-X) clearing inserted microSD card (~2.2 mm overhang!)
    sd_reach_x = -0.5 * p.pcb_length - 2.35  # Reaches x = -34.85 mm (leaves ~1.25 mm outer skin)
    sd_pocket_w = (-0.5 * p.inner_length + 1.0) - sd_reach_x
    sd_pocket_cx = 0.5 * (sd_reach_x + (-0.5 * p.inner_length + 1.0))
    sd_pocket = bd.Pos(sd_pocket_cx, 0.0, p.pi_bottom_z - 1.20) * bd.Box(
        sd_pocket_w,
        18.0,
        (p.split_z + p.snap_lip_height + 1.0) - (p.pi_bottom_z - 1.20),
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    bottom_shell -= sd_pocket
    # Also relieve microSD pocket slightly into Top Shell rabbet if card sits near split_z
    top_sd_pocket = bd.Pos(sd_pocket_cx, 0.0, p.split_z - 0.5) * bd.Box(
        sd_pocket_w,
        18.0,
        p.snap_lip_height + 1.0,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    top_shell -= top_sd_pocket

    # Internal blind relief along bottom wall (-Y) clearing covered mini-HDMI & USB OTG ~1.0 mm overhang
    port_reach_y = -0.5 * p.pcb_width - 1.40  # Reaches y = -16.40 mm
    port_pocket_d = (-0.5 * p.inner_width + 1.0) - port_reach_y
    port_pocket_cy = 0.5 * (port_reach_y + (-0.5 * p.inner_width + 1.0))
    port_relief = bd.Pos(-6.0, port_pocket_cy, p.pi_top_z - 0.60) * bd.Box(
        42.0,  # Covers x from -27.0 (mini-HDMI) to +15.0 (USB OTG)
        port_pocket_d,
        (p.split_z + p.snap_lip_height + 1.0) - (p.pi_top_z - 0.60),
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    bottom_shell -= port_relief
    top_port_relief = bd.Pos(-6.0, port_pocket_cy, p.split_z - 0.5) * bd.Box(
        42.0,
        port_pocket_d,
        p.snap_lip_height + 1.0,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    top_shell -= top_port_relief

    # Power micro-USB U-opening (open through split plane -> zero bridges & easy drop-in)
    usb_open_z0 = p.pi_top_z - 0.70
    usb_open_z1 = p.split_z + p.snap_lip_height + 1.0
    usb_open_cz = 0.5 * (usb_open_z0 + usb_open_z1)
    usb_through = bd.Pos(
        p.pwr_usb_center_x, -0.5 * p.outer_width + 2.0, usb_open_cz
    ) * _stadium_xz_solid(
        p.pwr_usb_width, usb_open_z1 - usb_open_z0, 10.0, 1.2
    )
    bottom_shell -= usb_through
    bottom_shell -= shroud_cut

    # -------------------------------------------------------------------------
    # PART 4: 3-MINUTE FIT-CHECK STENCIL (0.80 mm calibration card)
    # -------------------------------------------------------------------------
    stencil_base_sk = _rounded_rect_sketch(p.pcb_length, p.pcb_width, p.pcb_corner_radius)
    hole_sk = bd.Sketch() + [
        bd.Pos(hx, hy) * bd.Circle(0.5 * (p.mount_hole_diam + 0.15))
        for hx in hole_xs
        for hy in hole_ys
    ]
    btn_sight_sk = bd.Sketch() + [
        bd.Pos(sx * p.btn_offset_x, sy * p.btn_offset_y) * bd.Circle(1.65)
        for sx in (-1.0, +1.0)
        for sy in (-1.0, +1.0)
    ]
    stencil_2d = stencil_base_sk - hole_sk - btn_sight_sk - pixel_sk
    fit_check_stencil = bd.extrude(stencil_2d, amount=0.80)

    return {
        "top_shell_asm": top_shell,
        "diffuser_asm": diffuser_sheet,
        "bottom_shell_asm": bottom_shell,
        "fit_check_stencil": fit_check_stencil,
    }


def to_print_orientation(
    parts: dict[str, bd.Part], p: EnclosureParams = EnclosureParams()
) -> dict[str, bd.Part]:
    """Orient all parts flat on Z=0 for zero-support printing on Bambu PEI plates."""
    H = p.total_height
    flip_top = bd.Pos(0, 0, H) * bd.Rot(180, 0, 0)
    top_print = flip_top * parts["top_shell_asm"]
    diff_print = flip_top * parts["diffuser_asm"]
    bot_print = parts["bottom_shell_asm"]
    return {
        "top_shell": top_print,
        "diffuser_0_4mm": diff_print,
        "bottom_shell": bot_print,
        "fit_check_stencil": parts["fit_check_stencil"],
    }


def export_bambu_3mf(
    top_print: bd.Part,
    diff_print: bd.Part,
    bot_print: bd.Part,
    out_path: Path,
    p: EnclosureParams = EnclosureParams(),
) -> None:
    """Export a Bambu-Studio-ready multi-part 3MF with Top+Diffuser locked & Bottom alongside."""
    top_placed = bd.Pos(0, -23.0, 0) * top_print
    diff_placed = bd.Pos(0, -23.0, 0) * diff_print
    bot_placed = bd.Pos(0, +23.0, 0) * bot_print

    top_placed.label = "Top_Shell_and_17x7_Baffle_Dark"
    top_placed.color = bd.Color(0.14, 0.15, 0.18, 1.0)

    diff_placed.label = "Diffuser_Face_0_4mm_White"
    diff_placed.color = bd.Color(0.96, 0.96, 0.98, 1.0)

    bot_placed.label = "Bottom_Shell_Dark"
    bot_placed.color = bd.Color(0.14, 0.15, 0.18, 1.0)

    mesher = bd.Mesher()
    mesher.add_shape(
        [top_placed, diff_placed, bot_placed],
        linear_deflection=0.015,
        angular_deflection=0.15,
    )
    tmp_3mf = out_path.with_suffix(".raw.3mf")
    mesher.write(tmp_3mf)

    # Group Top Shell (id=1) + 0.4mm Diffuser (id=4) into one locked multi-part 3MF assembly
    ns_core = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    ns_prod = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
    ET.register_namespace("", ns_core)
    ET.register_namespace("m", "http://schemas.microsoft.com/3dmanufacturing/material/2015/02")
    ET.register_namespace("p", ns_prod)

    with zipfile.ZipFile(tmp_3mf, "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}
    tmp_3mf.unlink(missing_ok=True)

    root = ET.fromstring(entries["3D/3dmodel.model"])
    resources = root.find(f"{{{ns_core}}}resources")
    build = root.find(f"{{{ns_core}}}build")
    if resources is not None and build is not None:
        asm_obj = ET.SubElement(
            resources,
            f"{{{ns_core}}}object",
            {
                "id": "100",
                "name": "Top_Shell_With_Diffuser",
                "type": "model",
                f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555555",
            },
        )
        comps = ET.SubElement(asm_obj, f"{{{ns_core}}}components")
        ET.SubElement(
            comps,
            f"{{{ns_core}}}component",
            {"objectid": "1", f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555556"},
        )
        ET.SubElement(
            comps,
            f"{{{ns_core}}}component",
            {"objectid": "4", f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555557"},
        )
        for item in list(build):
            build.remove(item)
        ET.SubElement(
            build,
            f"{{{ns_core}}}item",
            {"objectid": "100", f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555558"},
        )
        ET.SubElement(
            build,
            f"{{{ns_core}}}item",
            {"objectid": "7", f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555559"},
        )
        entries["3D/3dmodel.model"] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, content in entries.items():
            zout.writestr(name, content)


def main() -> None:
    p = EnclosureParams()
    out_dir = Path(__file__).resolve().parent / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("Building parametric CAD solids (Aluminum Armor Heatsink Edition)...")
    asm_parts = build_enclosure(p)
    print_parts = to_print_orientation(asm_parts, p)

    for name, part in print_parts.items():
        bb = part.bounding_box()
        print(
            f"  {name:20s} | valid={part.is_valid} | vol={part.volume:8.1f} mm^3 | "
            f"bbox=({bb.size.X:.2f} x {bb.size.Y:.2f} x {bb.size.Z:.2f}) mm | "
            f"z=[{bb.min.Z:.2f}, {bb.max.Z:.2f}]"
        )
        bd.export_stl(part, out_dir / f"{name}.stl", tolerance=0.015, angular_tolerance=0.15)
        bd.export_step(part, out_dir / f"{name}.step")

    full_asm = bd.Compound(
        label="Unicorn_PiZero2W_AluArmor_Enclosure",
        children=[
            asm_parts["top_shell_asm"],
            asm_parts["diffuser_asm"],
            asm_parts["bottom_shell_asm"],
        ],
    )
    bd.export_step(full_asm, out_dir / "full_assembly.step")

    bambu_3mf = out_dir / "unicorn_zero_case_bambu.3mf"
    export_bambu_3mf(
        print_parts["top_shell"],
        print_parts["diffuser_0_4mm"],
        print_parts["bottom_shell"],
        bambu_3mf,
        p,
    )
    print(f"Exported Bambu Studio multi-part 3MF -> {bambu_3mf}")


if __name__ == "__main__":
    main()
