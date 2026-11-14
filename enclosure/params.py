"""Parametric dimensions for Unicorn HAT Mini + Pi Zero 2 W (with Waveshare PI-ZERO-CASE-B)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EnclosureParams:
    """Physical, thermal, optical, and 3D-printing parameters (in millimeters).

    Configured for:
      - Raspberry Pi Zero 2 W enclosed in Waveshare Aluminum Alloy Protection Case
        (SKU 23027 / PI-ZERO-CASE-B: 65.0 x 30.0 x 13.0 mm passive heatsink armor)
      - Pimoroni Unicorn HAT Mini plugged directly onto the Pi's 40-pin GPIO header
      - Open back heatsink window + 360-deg mid-stack cross-flow convection vents

    Right-handed assembly coordinate convention (centered on the 65 x 30 mm footprint):
      - X: -32.5 (left: Buttons A/B, microSD, mini-HDMI) to +32.5 (right: Buttons X/Y, PWR USB)
      - Y: -15.0 (bottom edge: Pi Zero USB/HDMI ports) to +15.0 (top edge: 40-pin GPIO header)
      - Z: 0.0 is exterior back of Bottom Shell; Z = total_height is exterior front display face.
    """

    # --- PCB & Waveshare PI-ZERO-CASE-B Aluminum Block Footprint ---
    pcb_length: float = 65.0
    pcb_width: float = 30.0
    pcb_corner_radius: float = 3.0
    alu_corner_radius: float = 2.20  # Extra corner relief for CNC-machined aluminum block
    mount_hole_span_x: float = 58.0  # ±29.0 mm from center (3.5 mm inset)
    mount_hole_span_y: float = 23.0  # ±11.5 mm from center (3.5 mm inset)
    mount_hole_diam: float = 2.75

    # --- Vertical Stackup with Waveshare 13.0 mm Aluminum Armor ---
    back_lip_thick: float = 1.40  # Slim perimeter bezel retaining the aluminum heatsink back
    alu_case_height: float = 13.00  # Official PI-ZERO-CASE-B height (65 x 30 x 13 mm)
    alu_bottom_to_pi_pcb: float = 3.50  # Distance from bottom of aluminum block to Pi PCB bottom
    pi_zero_pcb_thick: float = 1.00
    # Standard 2.54 mm mated header gap (11.0 mm) + 0.20 mm axial tolerance
    board_to_board_gap: float = 11.20
    unicorn_pcb_thick: float = 1.60

    # --- Open Back Heatsink Window & Cross-Flow Convection Vents ---
    heatsink_win_length: float = 50.00  # Exposes >70% of bottom aluminum heatsink directly to air
    heatsink_win_width: float = 21.60
    heatsink_win_radius: float = 3.20
    heatsink_win_chamfer: float = 0.70
    side_vent_width: float = 1.50  # Support-free vertical stadium slots below Unicorn PCB
    side_vent_height: float = 5.00
    side_vent_pitch: float = 3.60

    # --- 17x7 RGB LED Matrix & Optical Diffuser / Baffle ---
    led_cols: int = 17
    led_rows: int = 7
    led_pitch_x: float = 3.00
    led_pitch_y: float = 3.00
    grid_center_x: float = 0.00
    grid_center_y: float = 0.00

    diffuser_thick: float = 0.40  # 2 layers at 0.20 mm layer height (White / Matte / Natural PLA)
    baffle_wall_thick: float = 0.76  # Clean 2-line / Arachne wall on 0.4 mm nozzle
    baffle_depth: float = 2.40  # Isolates each pixel into crisp 2.24 x 2.24 mm squares
    led_top_clearance: float = 1.00  # Clearance from Unicorn PCB top to baffle bottom

    # --- Built-in Vertical-Cantilever Flex Buttons (A, B on left; X, Y on right) ---
    btn_offset_x: float = 29.00
    btn_offset_y: float = 4.25
    btn_cap_w: float = 4.00
    btn_cap_h: float = 4.20
    btn_cap_corner_r: float = 1.00
    btn_arm_w: float = 2.80
    btn_arm_end_y: float = 8.60
    btn_slot_gap: float = 0.55
    btn_flex_thick: float = 0.60  # 3 layers at 0.20 mm -> ~250 gf crisp click
    btn_cap_thick: float = 1.10
    btn_switch_height: float = 2.00
    btn_pretravel_gap: float = 0.15
    btn_plunger_diam: float = 2.80

    # --- Case Shell Geometry & Print Tolerances ---
    alu_xy_clearance: float = 0.50  # Per-side clearance around anodized 65 x 30 mm aluminum case
    unicorn_xy_clearance: float = 0.35
    wall_thick: float = 2.80  # Accommodates internal blind pocket for 2.2 mm microSD protrusion
    outer_chamfer: float = 0.60

    # --- Unicorn Alignment Pins & Snap-Fit Joint ---
    # Note: align_pin_len (1.20 mm) stays strictly inside the 1.60 mm Unicorn PCB so it never
    # touches the screw heads on top of the Waveshare aluminum case underneath!
    align_pin_diam: float = 2.40
    align_pin_len: float = 1.20
    boss_diam: float = 5.40
    snap_lip_height: float = 1.80
    snap_lip_thick: float = 0.95
    snap_clearance: float = 0.15
    snap_ridge_depth: float = 0.22

    # --- Raspberry Pi Zero 2 W Power Micro-USB Cutout (54.0 mm from left PCB edge) ---
    pwr_usb_from_left: float = 54.00
    pwr_usb_width: float = 9.40
    pwr_usb_height: float = 4.60  # Generous vertical window for aluminum case stack tolerance
    pwr_usb_shroud_w: float = 13.20
    pwr_usb_shroud_h: float = 8.00
    pwr_usb_shroud_depth: float = 1.15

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
        """Split plane right at top of micro-USB opening -> zero bridges & easy drop-in."""
        return self.pi_top_z + 3.90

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
