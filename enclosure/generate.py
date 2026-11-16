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


def _teardrop_slot_2d(w: float, h: float) -> bd.Sketch:
    """Vertical slot rounded on +Y and 45-deg teardrop-pointed on -Y (becomes top arch when flipped!)."""
    r = 0.5 * w
    body_h = max(0.4, h - 2.0 * r)
    rect = bd.Rectangle(w, body_h)
    top_cap = bd.Pos(0.0, +0.5 * body_h) * bd.Circle(r)
    tip_y = -0.5 * body_h - r
    tri = bd.Polygon(
        [
            (-r, -0.5 * body_h + 0.02),
            (+r, -0.5 * body_h + 0.02),
            (0.0, tip_y),
        ],
        align=None,
    )
    return rect + top_cap + tri


def _stadium_xz_solid(width_x: float, height_z: float, depth_y: float, r: float) -> bd.Part:
    """Create a Y-extruded rounded rectangle centered at the origin (width along X, height along Z)."""
    sk = _rounded_rect_sketch(width_x, height_z, min(r, 0.49 * min(width_x, height_z)))
    return bd.Rot(90, 0, 0) * bd.extrude(sk, amount=depth_y / 2.0, both=True)


def _vent_xz_solid(width_x: float, height_z: float, depth_y: float) -> bd.Part:
    """Print-friendly Y-extruded vent with 45-deg teardrop arch at assembly -Z (print +Z!)."""
    sk = _teardrop_slot_2d(width_x, height_z)
    return bd.Rot(90, 0, 0) * bd.extrude(sk, amount=depth_y / 2.0, both=True)


def _vent_yz_solid(width_y: float, height_z: float, depth_x: float) -> bd.Part:
    """Print-friendly X-extruded vent with 45-deg teardrop arch at assembly -Z (print +Z!)."""
    sk = bd.Rot(0, 0, 90) * _teardrop_slot_2d(width_y, height_z)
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
    # PART 1 & 2: TOP SHELL + 0.4 MM DIFFUSER
    # (Restored 66.20 x 31.20 mm Inner XY + 16.60 mm Stack + Wide Switch Bays + Flap Buttons)
    # -------------------------------------------------------------------------
    top_splitter = bd.Pos(0, 0, p.split_z + (H - p.split_z) / 2.0 + 1.0) * bd.Box(
        p.outer_length + 10.0, p.outer_width + 10.0, H - p.split_z + 2.0
    )
    top_shell = envelope & top_splitter

    # Restored working straight-walled cavity (66.20 x 31.20 mm, R2.00) up to unicorn_top_z
    inner_sk = _rounded_rect_sketch(p.inner_length, p.inner_width, p.inner_corner_radius)
    main_top_cav = bd.Pos(0, 0, p.split_z - 1.0) * bd.extrude(
        inner_sk, amount=(p.unicorn_top_z - (p.split_z - 1.0))
    )
    top_shell -= main_top_cav

    # LED Matrix + Continuous Wide Lower Switch-Body Relief (Z = unicorn_top_z .. baffle_bottom_z)
    cell_w = p.led_pitch_x - p.baffle_wall_thick
    cell_h = p.led_pitch_y - p.baffle_wall_thick
    grid_open_w = (p.led_cols - 1) * p.led_pitch_x + cell_w
    grid_open_h = (p.led_rows - 1) * p.led_pitch_y + cell_h

    led_relief_sk = bd.Pos(p.grid_center_x, p.grid_center_y) * _rounded_rect_sketch(
        grid_open_w + 0.60, grid_open_h + 0.60, 0.80
    )
    led_relief = bd.Pos(0, 0, p.unicorn_top_z - 0.20) * bd.extrude(
        led_relief_sk, amount=p.led_top_clearance + 0.20
    )
    top_shell -= led_relief

    # Continuous wide switch-body bays on -X and +X (X in [±28.20, ±33.10], Y in [-13.00, +6.80])
    bay_outer_x = 0.5 * p.inner_length  # 33.10 mm (flush with main_top_cav!)
    low_bay_w = bay_outer_x - 28.20
    low_bay_cx = 0.5 * (bay_outer_x + 28.20)
    low_bay_ymin, low_bay_ymax = -13.00, +6.80
    for sx in (-1.0, +1.0):
        low_bay = bd.Pos(
            sx * low_bay_cx,
            0.5 * (low_bay_ymin + low_bay_ymax),
            p.unicorn_top_z - 0.20,
        ) * bd.Box(
            low_bay_w,
            low_bay_ymax - low_bay_ymin,
            p.led_top_clearance + 0.20,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        top_shell -= low_bay

    # Continuous mid-height switch channel below the central flex-arm anchor web
    # (Z = baffle_bottom_z - 0.10 .. cap_travel_floor_z, X in [±28.95, ±33.10], Y in [-12.60, +6.40])
    cap_travel_floor_z = p.unicorn_top_z + 1.80  # Full 1.00 mm free button travel!
    mid_bay_w = bay_outer_x - 28.95
    mid_bay_cx = 0.5 * (bay_outer_x + 28.95)
    mid_bay_ymin, mid_bay_ymax = -12.60, +6.40
    for sx in (-1.0, +1.0):
        mid_bay = bd.Pos(
            sx * mid_bay_cx,
            0.5 * (mid_bay_ymin + mid_bay_ymax),
            p.baffle_bottom_z - 0.10,
        ) * bd.Box(
            mid_bay_w,
            mid_bay_ymax - mid_bay_ymin,
            (cap_travel_floor_z + 0.02) - (p.baffle_bottom_z - 0.10),
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        top_shell -= mid_bay

    # Diffuser display aperture (overlaps outer baffle wall by 0.22 mm per side)
    diff_w = grid_open_w + 0.44
    diff_h = grid_open_h + 0.44
    diff_r = 0.70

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

    # 4x Integrated Flush Opposing-Cantilever Flap Buttons (B, A on -X; Y, X on +X)
    anchor_bot_y = -3.85
    anchor_top_y = -2.45
    button_specs = [
        ("B", -1.0, p.btn_cap_x_left,  -30.80, p.btn_y_bottom, anchor_bot_y, -12.20, -3.75),
        ("A", -1.0, p.btn_cap_x_left,  -30.80, p.btn_y_top,    anchor_top_y,  -2.55, +5.90),
        ("Y", +1.0, p.btn_cap_x_right, +30.80, p.btn_y_bottom, anchor_bot_y, -12.20, -3.75),
        ("X", +1.0, p.btn_cap_x_right, +30.80, p.btn_y_top,    anchor_top_y,  -2.55, +5.90),
    ]
    gap = p.btn_slot_gap
    sw_clear_top_z = p.unicorn_top_z + p.btn_switch_height + 0.35

    for _bname, sx, cap_x, plg_x, by, anchor_y, stem_ymin, stem_ymax in button_specs:
        arm_dir = 1.0 if anchor_y > by else -1.0

        # 1) Upper white-stem clearance bay (Z = cap_travel_floor_z .. sw_clear_top_z, X in [±28.95, ±33.10])
        stem_bay = bd.Pos(
            sx * mid_bay_cx,
            0.5 * (stem_ymin + stem_ymax),
            cap_travel_floor_z - 0.05,
        ) * bd.Box(
            mid_bay_w,
            stem_ymax - stem_ymin,
            sw_clear_top_z - (cap_travel_floor_z - 0.05),
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        top_shell -= stem_bay

        # 2) Upper movable-cap pocket directly under cap_x (X in [±29.08, ±33.10], strictly inside stem_bay!)
        y_outer_edge = by - arm_dir * (0.5 * p.btn_cap_h + gap + 0.20)
        y_inner_edge = anchor_y + arm_dir * 0.10
        cap_pock_ymin = min(y_outer_edge, y_inner_edge)
        cap_pock_ymax = max(y_outer_edge, y_inner_edge)
        cap_pock_xmin = 29.08
        cap_pock_xmax = bay_outer_x
        cap_pocket = bd.Pos(
            sx * 0.5 * (cap_pock_xmin + cap_pock_xmax),
            0.5 * (cap_pock_ymin + cap_pock_ymax),
            cap_travel_floor_z,
        ) * bd.Box(
            cap_pock_xmax - cap_pock_xmin,
            cap_pock_ymax - cap_pock_ymin,
            (H - p.btn_cap_thick) - cap_travel_floor_z,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        top_shell -= cap_pocket

        # 3) Supple 3-layer living-hinge thinning pocket (0.60 mm = 3 layers at 0.20 mm)
        hinge_y0 = by + arm_dir * (0.5 * p.btn_cap_h)
        hinge_y1 = anchor_y + arm_dir * 0.10
        hinge_relief = bd.Pos(
            cap_x,
            0.5 * (hinge_y0 + hinge_y1),
            cap_travel_floor_z,
        ) * bd.Box(
            p.btn_arm_w + 2.0 * gap + 0.20,
            abs(hinge_y1 - hinge_y0),
            (H - p.btn_flex_thick) - cap_travel_floor_z,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        top_shell -= hinge_relief

        # 4) Clean U-shaped through-slot isolating button pad & flex arm on 3 sides
        outer_pad = bd.Pos(cap_x, by) * _rounded_rect_sketch(
            p.btn_cap_w + 2.0 * gap,
            p.btn_cap_h + 2.0 * gap,
            p.btn_cap_corner_r + gap,
        )
        outer_arm = bd.Pos(cap_x, 0.5 * (by + anchor_y)) * bd.Rectangle(
            p.btn_arm_w + 2.0 * gap, abs(anchor_y - by)
        )
        outer_u = outer_pad + outer_arm

        inner_pad = bd.Pos(cap_x, by) * _rounded_rect_sketch(
            p.btn_cap_w, p.btn_cap_h, p.btn_cap_corner_r
        )
        anchor_ext = anchor_y + arm_dir * 1.0
        inner_arm = bd.Pos(cap_x, 0.5 * (by + anchor_ext)) * bd.Rectangle(
            p.btn_arm_w, abs(anchor_ext - by)
        )
        kept_tongue = inner_pad + inner_arm

        u_slot_sk = outer_u - kept_tongue
        u_slot_cut = bd.Pos(0, 0, sw_clear_top_z - 0.10) * bd.extrude(
            u_slot_sk, amount=(H - (sw_clear_top_z - 0.10) + 0.50)
        )
        top_shell -= u_slot_cut

        # 5) Wide rounded-pill plunger ([±29.75, ±31.85] x 2.80 mm) squarely over ±30.55 mm stems!
        plunger_z0 = p.unicorn_top_z + p.btn_switch_height + p.btn_pretravel_gap
        plunger_z1 = H - 0.5 * p.btn_cap_thick
        plg_sk = bd.Pos(plg_x, by) * _rounded_rect_sketch(
            p.btn_plunger_w - 0.10, p.btn_plunger_h, 0.70
        )
        plunger = bd.Pos(0, 0, plunger_z0) * bd.extrude(plg_sk, amount=(plunger_z1 - plunger_z0))
        top_shell += plunger

        # 6) Subtle flush tactile locator ring on exterior button face
        ring_sk = bd.Pos(cap_x, by) * (bd.Circle(0.95) - bd.Circle(0.52))
        ring_cut = bd.Pos(0, 0, H - 0.20) * bd.extrude(ring_sk, amount=0.30)
        top_shell -= ring_cut

    # Snap-fit stepped rabbet inside bottom rim of Top Shell (mates with existing printed Bottom Shell!)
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

    # 4-Latch Positive Snap Detent Grooves (+Y left & right, -Y port-free span, +X right end)
    snap_z = p.split_z + 0.58 * p.snap_lip_height
    rabbet_half_y = 0.5 * p.inner_width + rabbet_expand
    rabbet_half_x = 0.5 * p.inner_length + rabbet_expand
    groove_diag = 1.41421356 * (p.snap_ridge_depth + 0.04)

    y_grooves = [
        (-16.0, +1.0, 14.8),
        (+16.0, +1.0, 14.8),
        (-5.0, -1.0, 13.2),
    ]
    for gx, sy, gspan in y_grooves:
        groove = (
            bd.Pos(gx, sy * rabbet_half_y, snap_z)
            * bd.Rot(45, 0, 0)
            * bd.Box(gspan, groove_diag, groove_diag)
        )
        top_shell -= groove

    x_groove = (
        bd.Pos(+rabbet_half_x, 0.0, snap_z)
        * bd.Rot(0, 45, 0)
        * bd.Box(groove_diag, 11.8, groove_diag)
    )
    top_shell -= x_groove

    # 360-deg Mid-Stack Cross-Flow Convection Vents (strictly between snap rabbet & Unicorn PCB!)
    rabbet_top_z = p.split_z + p.snap_lip_height + 0.20
    vent_z_min = rabbet_top_z + 0.40
    vent_z_max = p.unicorn_bottom_z - 0.45
    vent_h = max(2.20, vent_z_max - vent_z_min)
    vent_cz = 0.5 * (vent_z_min + vent_z_max)
    vent_w = p.side_vent_width

    # Top wall (+Y): 11 teardrop-arch chimney exhaust slots
    for i in range(11):
        vx = -20.0 + i * 4.0
        slot = bd.Pos(vx, 0.5 * p.outer_width - 1.6, vent_cz) * _vent_xz_solid(
            vent_w, vent_h, 8.0
        )
        top_shell -= slot

    # Bottom wall (-Y): 7 teardrop-arch cool-air intake slots left of the PWR micro-USB shroud
    for i in range(7):
        vx = -22.0 + i * 4.0
        slot = bd.Pos(vx, -0.5 * p.outer_width + 1.6, vent_cz) * _vent_xz_solid(
            vent_w, vent_h, 8.0
        )
        top_shell -= slot

    # Left & Right short walls (±X): 3 teardrop-arch cross-breeze slots per side
    for sx in (-1.0, +1.0):
        for vy in (-4.0, 0.0, +4.0):
            slot = bd.Pos(sx * (0.5 * p.outer_length - 1.6), vy, vent_cz) * _vent_yz_solid(
                vent_w, vent_h, 8.0
            )
            top_shell -= slot

    # Clean fingernail/coin pry slot on left short edge (-X) at split seam
    pry = bd.Pos(-0.5 * p.outer_length, 0.0, p.split_z + 0.45) * bd.Box(1.30, 8.00, 0.90)
    top_shell -= pry

    # Exterior micro-USB plug overmold shroud relief (shared across split line)
    usb_cz = p.pi_top_z + 1.55
    wall_cy = -0.5 * p.outer_width + 0.5 * p.pwr_usb_shroud_depth
    shroud_cut = bd.Pos(p.pwr_usb_center_x, wall_cy, usb_cz) * _stadium_xz_solid(
        p.pwr_usb_shroud_w, p.pwr_usb_shroud_h, p.pwr_usb_shroud_depth + 1.0, 2.2
    )
    top_shell -= shroud_cut

    # -------------------------------------------------------------------------
    # PART 3: BOTTOM SHELL (100% IDENTICAL TO WORKING BOTTOM SHELL: vol = 7611.3 mm^3!)
    # -------------------------------------------------------------------------
    bot_splitter = bd.Pos(0, 0, 0.5 * p.split_z - 0.5) * bd.Box(
        p.outer_length + 10.0, p.outer_width + 10.0, p.split_z + 1.0
    )
    bottom_shell = envelope & bot_splitter

    bot_cavity = bd.Pos(0, 0, p.back_lip_thick) * bd.extrude(
        inner_sk, amount=p.split_z + 5.0
    )
    bottom_shell -= bot_cavity

    win_sk = _rounded_rect_sketch(
        p.heatsink_win_length, p.heatsink_win_width, p.heatsink_win_radius
    )
    win_cut = bd.Pos(0, 0, -0.2) * bd.extrude(win_sk, amount=p.back_lip_thick + 0.5)
    bottom_shell -= win_cut

    win_bottom_edges = [
        e for e in bottom_shell.edges()
        if abs(e.center().Z - 0.0) < 1e-3
        and abs(e.center().X) < 0.5 * p.heatsink_win_length + 1.0
        and abs(e.center().Y) < 0.5 * p.heatsink_win_width + 1.0
    ]
    if win_bottom_edges:
        bottom_shell = bd.chamfer(win_bottom_edges, length=0.50)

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

    tongue_half_y = 0.5 * p.inner_width + p.snap_lip_thick
    tongue_half_x = 0.5 * p.inner_length + p.snap_lip_thick
    ridge_diag = 1.41421356 * p.snap_ridge_depth

    y_latches = [
        (-16.0, +1.0, 13.6),
        (+16.0, +1.0, 13.6),
        (-5.0, -1.0, 12.0),
    ]
    for lx, sy, lspan in y_latches:
        ridge = (
            bd.Pos(lx, sy * tongue_half_y, snap_z)
            * bd.Rot(45, 0, 0)
            * bd.Box(lspan, ridge_diag, ridge_diag)
        )
        bottom_shell += ridge
        for end_sign in (-1.0, +1.0):
            slit_x = lx + end_sign * (0.5 * lspan + 0.85)
            slit = bd.Pos(slit_x, sy * tongue_half_y, p.split_z + 0.15) * bd.Box(
                1.30,
                2.0 * p.snap_lip_thick + 1.6,
                p.snap_lip_height + 1.0,
                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
            )
            bottom_shell -= slit

    x_ridge = (
        bd.Pos(+tongue_half_x, 0.0, snap_z)
        * bd.Rot(0, 45, 0)
        * bd.Box(ridge_diag, 10.6, ridge_diag)
    )
    bottom_shell += x_ridge
    for end_sign in (-1.0, +1.0):
        slit_y = end_sign * (0.5 * 10.6 + 0.85)
        slit = bd.Pos(+tongue_half_x, slit_y, p.split_z + 0.15) * bd.Box(
            2.0 * p.snap_lip_thick + 1.6,
            1.30,
            p.snap_lip_height + 1.0,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        bottom_shell -= slit

    bottom_shell -= bd.Pos(0, 0, p.back_lip_thick) * bd.extrude(inner_sk, amount=p.split_z + 5.0)

    sd_reach_x = -0.5 * p.pcb_length - 2.95
    sd_pocket_w = (-0.5 * p.inner_length + 1.2) - sd_reach_x
    sd_pocket_cx = 0.5 * (sd_reach_x + (-0.5 * p.inner_length + 1.2))
    sd_z0 = p.alu_bottom_z + 1.80
    sd_pocket = bd.Pos(sd_pocket_cx, +1.50, sd_z0) * bd.Box(
        sd_pocket_w,
        20.0,
        (p.split_z + p.snap_lip_height + 1.0) - sd_z0,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    bottom_shell -= sd_pocket
    top_sd_pocket = bd.Pos(sd_pocket_cx, +1.50, p.split_z - 0.5) * bd.Box(
        sd_pocket_w,
        20.0,
        p.snap_lip_height + 1.0,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    top_shell -= top_sd_pocket

    port_reach_y = -0.5 * p.pcb_width - 1.80
    port_pocket_d = (-0.5 * p.inner_width + 1.2) - port_reach_y
    port_pocket_cy = 0.5 * (port_reach_y + (-0.5 * p.inner_width + 1.2))
    port_z0 = p.alu_bottom_z + 2.80
    for pch_cx, pch_w in [(-20.4, 14.4), (+15.0, 23.6)]:
        bot_chute = bd.Pos(pch_cx, port_pocket_cy, port_z0) * bd.Box(
            pch_w,
            port_pocket_d,
            (p.split_z + p.snap_lip_height + 1.0) - port_z0,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        bottom_shell -= bot_chute
        top_chute = bd.Pos(pch_cx, port_pocket_cy, p.split_z - 0.5) * bd.Box(
            pch_w,
            port_pocket_d,
            p.snap_lip_height + 1.0,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        top_shell -= top_chute

    usb_open_z0 = p.pi_top_z - 0.80
    usb_open_z1 = p.split_z + p.snap_lip_height + 1.0
    usb_open_cz = 0.5 * (usb_open_z0 + usb_open_z1)
    usb_through = bd.Pos(
        p.pwr_usb_center_x, -0.5 * p.outer_width + 2.2, usb_open_cz
    ) * _stadium_xz_solid(
        p.pwr_usb_width, usb_open_z1 - usb_open_z0, 10.0, 1.2
    )
    bottom_shell -= usb_through
    bottom_shell -= shroud_cut

    # -------------------------------------------------------------------------
    # PART 4: OPTIONAL FIT-CHECK STENCIL (0.80 mm card + 2x M2.5 sight pins)
    # -------------------------------------------------------------------------
    hole_xs = (-0.5 * p.mount_hole_span_x, +0.5 * p.mount_hole_span_x)
    unicorn_hole_y = +0.5 * p.mount_hole_span_y
    stencil_base_sk = _rounded_rect_sketch(p.pcb_length, p.pcb_width, p.pcb_corner_radius)
    btn_sight_sk = bd.Sketch() + [
        bd.Pos(bx_s, by_s) * _rounded_rect_sketch(2.20, 3.10, 0.85)
        for bx_s in (p.btn_x_left, p.btn_x_right)
        for by_s in (p.btn_y_bottom, p.btn_y_top)
    ]
    stencil_2d = stencil_base_sk - btn_sight_sk - pixel_sk
    stencil_card = bd.extrude(stencil_2d, amount=0.80)
    for hx in hole_xs:
        s_boss = bd.Pos(hx, unicorn_hole_y, -1.40) * bd.Cylinder(
            radius=2.30,
            height=1.50,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        s_pin = bd.Pos(hx, unicorn_hole_y, -2.50) * bd.Cone(
            bottom_radius=0.5 * (p.align_pin_diam - 0.35),
            top_radius=0.5 * p.align_pin_diam,
            height=1.25,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        stencil_card += s_boss + s_pin
        sight_bore = bd.Pos(hx, unicorn_hole_y, -3.0) * bd.Cylinder(
            radius=0.55,
            height=4.5,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        stencil_card -= sight_bore

    return {
        "top_shell_asm": top_shell,
        "diffuser_asm": diffuser_sheet,
        "bottom_shell_asm": bottom_shell,
        "fit_check_stencil_asm": stencil_card,
    }


def to_print_orientation(
    parts: dict[str, bd.Part], p: EnclosureParams = EnclosureParams()
) -> dict[str, bd.Part]:
    """Orient all parts flat on Z=0 for zero-support printing on Bambu PEI plates."""
    H = p.total_height
    flip_top = bd.Pos(0, 0, H) * bd.Rot(180, 0, 0)
    flip_stencil = bd.Pos(0, 0, 0.80) * bd.Rot(180, 0, 0)
    top_print = flip_top * parts["top_shell_asm"]
    diff_print = flip_top * parts["diffuser_asm"]
    bot_print = parts["bottom_shell_asm"]
    stencil_print = flip_stencil * parts["fit_check_stencil_asm"]

    return {
        "top_shell": top_print,
        "diffuser_0_4mm": diff_print,
        "bottom_shell": bot_print,
        "fit_check_stencil": stencil_print,
    }


def export_bambu_3mf(
    top_print: bd.Part,
    diff_print: bd.Part,
    bot_print: bd.Part,
    out_path: Path,
    p: EnclosureParams = EnclosureParams(),
) -> None:
    """Export a Bambu-Studio-ready multi-part 3MF with Top+Diffuser locked & Bottom alongside."""
    top_placed = bd.Pos(0, -24.0, 0) * top_print
    diff_placed = bd.Pos(0, -24.0, 0) * diff_print
    bot_placed = bd.Pos(0, +24.0, 0) * bot_print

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
        orig_items = [item.attrib["objectid"] for item in list(build)]
        if len(orig_items) >= 3:
            top_id, diff_id = orig_items[0], orig_items[1]
            other_ids = orig_items[2:]

            asm_obj = ET.SubElement(
                resources,
                f"{{{ns_core}}}object",
                {
                    "id": "900",
                    "name": "Top_Shell_With_Diffuser",
                    "type": "model",
                    f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555555",
                },
            )
            comps = ET.SubElement(asm_obj, f"{{{ns_core}}}components")
            ET.SubElement(
                comps,
                f"{{{ns_core}}}component",
                {"objectid": top_id, f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555556"},
            )
            ET.SubElement(
                comps,
                f"{{{ns_core}}}component",
                {"objectid": diff_id, f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555557"},
            )
            for item in list(build):
                build.remove(item)
            ET.SubElement(
                build,
                f"{{{ns_core}}}item",
                {"objectid": "900", f"{{{ns_prod}}}UUID": "11111111-2222-4333-8444-555555555558"},
            )
            for idx, oid in enumerate(other_ids):
                ET.SubElement(
                    build,
                    f"{{{ns_core}}}item",
                    {
                        "objectid": oid,
                        f"{{{ns_prod}}}UUID": f"11111111-2222-4333-8444-{555555555560 + idx:012d}",
                    },
                )
            entries["3D/3dmodel.model"] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, content in entries.items():
            zout.writestr(name, content)


def main() -> None:
    p = EnclosureParams()
    out_dir = Path(__file__).resolve().parent / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old_btn in ("buttons_4x.stl", "buttons_4x.step"):
        (out_dir / old_btn).unlink(missing_ok=True)

    print("Building parametric CAD solids (Restored 0.60mm XY + 16.60mm Stack + Unchanged Bottom Shell)...")
    asm_parts = build_enclosure(p)
    print_parts = to_print_orientation(asm_parts, p)

    for name, part in print_parts.items():
        bb = part.bounding_box()
        n_solids = len(part.solids())
        vol = sum(s.volume for s in part.solids())
        print(
            f"  {name:20s} | valid={part.is_valid} | solids={n_solids} | vol={vol:8.1f} mm^3 | "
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
