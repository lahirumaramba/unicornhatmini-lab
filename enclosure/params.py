"""Parametric dimensions for Unicorn HAT Mini + Pi Zero 2 W (with Waveshare PI-ZERO-CASE-B)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EnclosureParams:
    """Physical, thermal, optical, and 3D-printing parameters (in millimeters).

    Hardware-calibrated against physical assembly & feeler-gauge fit checks:
      - Raspberry Pi Zero 2 W inside Waveshare Aluminum Alloy Protection Case (PI-ZERO-CASE-B):
          * 65.0 x 30.0 mm footprint, flat anodized underside with flush counterbored screws
          * Restored verified 0.60 mm/side XY clearance (66.20 x 31.20 mm, R2.00 corners)
      - Pimoroni Unicorn HAT Mini plugged onto the 40-pin GPIO header:
          * Calibrated 16.60 mm internal stack height (-2.20 mm / 11 layers from 18.80 mm)
            while keeping Bottom Shell 100% unchanged (split_z = 10.30 mm) so Bottom Shell
            holds the stack snug against Top Shell's ceiling!
          * Symmetric 17x7 RGB LED grid on 3.400 mm pitch, centered at (0.00, -3.26) mm
          * Pin-free flush ceiling seat + continuous wide end-channels for SMD switch bodies & pins
          * 4x integrated flush opposing-cantilever flap buttons centered over measured stems:
              B = (-30.55, -8.60), A = (-30.55, +2.25),
              Y = (+30.55, -8.60), X = (+30.55, +2.25)

    Right-handed assembly coordinate convention (centered on the 65 x 30 mm footprint):
      - X: -32.5 (left: Buttons A/B, microSD, mini-HDMI) to +32.5 (right: Buttons X/Y, PWR USB)
      - Y: -15.0 (bottom edge: Pi Zero USB/HDMI ports) to +15.0 (top edge: 40-pin GPIO header)
      - Z: 0.0 is exterior back of Bottom Shell; Z = total_height is exterior front display face.
    """

    # --- PCB & Waveshare PI-ZERO-CASE-B Aluminum Footprint ---
    pcb_length: float = 65.0
    pcb_width: float = 30.0
    pcb_corner_radius: float = 3.0
    alu_corner_radius: float = 1.40  # Verified corner relief from working fit
    mount_hole_span_x: float = 58.0  # ±29.00 mm (used only on optional fit_check_stencil)
    mount_hole_span_y: float = 23.0  # +11.50 mm on Unicorn (+Y only)
    mount_hole_diam: float = 2.75

    # --- Calibrated 16.60 mm Stackup (Bottom Shell 100% Unchanged; -2.20 mm Taken Out Above Seam!) ---
    back_lip_thick: float = 1.40       # Flat perimeter bezel pressing aluminum heatsink upward
    alu_case_height: float = 8.60      # Preserves verified Bottom Shell clearances
    alu_bottom_to_pi_pcb: float = 3.85 # Preserves exact pi_top_z = 6.65 mm & split_z = 10.30 mm!
    pi_zero_pcb_thick: float = 1.40
    board_to_board_gap: float = 9.75   # 11.95 - 2.20 mm = 9.75 mm -> exact 16.60 mm stack height!
    unicorn_pcb_thick: float = 1.60    # unicorn_top_z = 18.00 mm (exact Layer 90 @ 0.20 mm!)

    # --- Open Back Heatsink Window & Cross-Flow Convection Vents ---
    heatsink_win_length: float = 50.00  # Exposes >70% of flat aluminum heatsink directly to air
    heatsink_win_width: float = 21.60
    heatsink_win_radius: float = 3.00
    side_vent_width: float = 1.50       # Support-free teardrop-arch stadium slots below Unicorn PCB

    # --- 17x7 RGB LED Matrix & Optical Diffuser / Baffle ---
    led_cols: int = 17
    led_rows: int = 7
    led_pitch_x: float = 3.40   # 16 steps = 54.40 mm (Col 0 = -27.20 mm, Col 16 = +27.20 mm)
    led_pitch_y: float = 3.40   #  6 steps = 20.40 mm (Row 0 = -13.46 mm, Row 6  = +6.94 mm)
    grid_center_x: float = 0.00
    grid_center_y: float = -3.26

    diffuser_thick: float = 0.40     # 2 layers at 0.20 mm layer height (White / Natural PLA)
    baffle_wall_thick: float = 1.30  # Yields 2.10 x 2.10 mm isolated square pixel wells
    baffle_depth: float = 1.80       # 9 layers @ 0.20 mm deep dark pixel wells
    led_top_clearance: float = 1.60  # 8 layers @ 0.20 mm: clears 1.40 mm SMD switch bases seamlessly!

    # --- 4x Integrated Flush Flap Buttons over Wide Open Switch Channels ---
    btn_x_left: float = -30.55   # Photogrammetry-calibrated SMD switch stem X for B (-Y) and A (+Y)
    btn_x_right: float = 30.55   # Photogrammetry-calibrated SMD switch stem X for Y (-Y) and X (+Y)
    btn_y_bottom: float = -8.60  # Physical SMD switch stem Y for B (-X) and Y (+X)
    btn_y_top: float = 2.25      # Physical SMD switch stem Y for A (-X) and X (+X)

    btn_cap_x_left: float = -31.15
    btn_cap_x_right: float = 31.15
    btn_cap_w: float = 2.90          # Width along X ([±29.70, ±32.60]) -> U-slot outer flush at ±33.10!
    btn_cap_h: float = 3.50          # Height along Y -> supple 3.20 mm flex span
    btn_cap_corner_r: float = 0.85
    btn_arm_w: float = 1.80          # Supple 1.80 mm arm (~40% lighter click force)
    btn_arm_anchor_bottom: float = -3.65
    btn_arm_anchor_top: float = -2.65
    btn_slot_gap: float = 0.50       # Clean 0.50 mm U-slot clearance, leaves 0.73 mm solid dark border
    btn_flex_thick: float = 0.60     # 3 layers at 0.20 mm
    btn_cap_thick: float = 1.00      # 5 layers at 0.20 mm -> 1.00 mm free travel underneath
    btn_switch_height: float = 2.00
    btn_pretravel_gap: float = 0.10  # Close-coupled wide pill plunger over ±30.55 mm switch stems
    btn_plunger_w: float = 2.20      # Wide [±29.75, ±31.85] plunger covers >90% of white oval stems!
    btn_plunger_h: float = 2.80

    # --- Restored Working Inner XY Clearances (66.20 x 31.20 mm Cavity!) ---
    alu_xy_clearance: float = 0.60      # Restored working slip-fit around 65 x 30 mm Pi + Alu case!
    unicorn_xy_clearance: float = 0.60  # Restored working slip-fit around Unicorn PCB!
    wall_thick: float = 3.30            # 72.80 x 37.80 mm exterior + deep 2.95 mm microSD pocket
    outer_chamfer: float = 0.60

    # --- Positive 4-Latch Slotted Snap-Lock Joint (100% Compatible with Working Bottom Shell!) ---
    align_pin_diam: float = 2.35     # Used only on optional fit_check_stencil
    snap_lip_height: float = 2.60    # Exact 2.60 mm tongue matching working Bottom Shell!
    snap_lip_thick: float = 1.10     # Resilient 2-3 wall slotted spring latches
    snap_clearance: float = 0.12     # Verified snug telescoping fit
    snap_ridge_depth: float = 0.48   # 0.36 mm net mechanical undercut per side

    # --- Raspberry Pi Zero 2 W Power Micro-USB Cutout (54.0 mm from left PCB edge) ---
    pwr_usb_from_left: float = 54.00
    pwr_usb_width: float = 9.60
    pwr_usb_shroud_w: float = 13.60
    pwr_usb_shroud_h: float = 8.20
    pwr_usb_shroud_depth: float = 1.45

    @property
    def alu_bottom_z(self) -> float:
        return self.back_lip_thick

    @property
    def alu_top_z(self) -> float:
        return self.alu_bottom_z + self.alu_case_height

    @property
    def pi_bottom_z(self) -> float:
        return self.alu_bottom_z + self.alu_bottom_to_pi_pcb

    @property
    def pi_top_z(self) -> float:
        return self.pi_bottom_z + self.pi_zero_pcb_thick

    @property
    def unicorn_bottom_z(self) -> float:
        return self.pi_top_z + self.board_to_board_gap

    @property
    def unicorn_top_z(self) -> float:
        return self.unicorn_bottom_z + self.unicorn_pcb_thick

    @property
    def baffle_bottom_z(self) -> float:
        return self.unicorn_top_z + self.led_top_clearance

    @property
    def diffuser_bottom_z(self) -> float:
        return self.baffle_bottom_z + self.baffle_depth

    @property
    def total_height(self) -> float:
        return self.diffuser_bottom_z + self.diffuser_thick

    @property
    def split_z(self) -> float:
        """Unchanged at 10.30 mm so existing working Bottom Shell mates directly!"""
        return self.pi_top_z + 3.65

    @property
    def inner_length(self) -> float:
        return self.pcb_length + 2.0 * self.alu_xy_clearance

    @property
    def inner_width(self) -> float:
        return self.pcb_width + 2.0 * self.alu_xy_clearance

    @property
    def outer_length(self) -> float:
        return self.inner_length + 2.0 * self.wall_thick

    @property
    def outer_width(self) -> float:
        return self.inner_width + 2.0 * self.wall_thick

    @property
    def outer_corner_radius(self) -> float:
        return self.pcb_corner_radius + self.alu_xy_clearance + self.wall_thick

    @property
    def inner_corner_radius(self) -> float:
        return self.alu_corner_radius + self.alu_xy_clearance

    @property
    def pwr_usb_center_x(self) -> float:
        return -0.5 * self.pcb_length + self.pwr_usb_from_left
