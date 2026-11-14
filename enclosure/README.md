# Unicorn HAT Mini + Raspberry Pi Zero 2 W Handheld Enclosure (Aluminum Heatsink Edition)

![3D Enclosure Orbiting & Exploded Preview](../docs/enclosure_preview.gif)

> **Interactive 3D Viewer:** Open [`docs/enclosure.html`](../docs/enclosure.html) locally in any browser (or via GitHub Pages at [`lahirumaramba.github.io/unicornhatmini-lab/enclosure.html`](https://lahirumaramba.github.io/unicornhatmini-lab/enclosure.html)) to orbit, zoom, explode layers, toggle X-ray mode, and preview live `17×7` game scenes.

Parametric `build123d` enclosure tailored for a **Raspberry Pi Zero 2 W inside the Waveshare Aluminum Alloy Protection Case (`PI-ZERO-CASE-B` / SKU 23027, `65 × 30 × 13 mm`)** + **Pimoroni Unicorn HAT Mini** plugged directly onto the 40-pin GPIO header (`72.0 × 37.0 × 22.5 mm` outer dimensions):

- **Hardware-Calibrated `17×7` Display Front (`0.40 mm` Diffuser + `2.40 mm` Dark Pixel Baffle):** Calibrated directly to the physical Unicorn HAT Mini PCB (`3.400 mm` symmetric pitch, centered at `X = 0.00 mm, Y = -3.26 mm`), hiding unlit SMD LEDs and isolating all 119 RGB LEDs into crisp `2.10 × 2.10 mm` square pixels with zero bleed.
- **Open Heatsink Window + 24 Cross-Flow Convection Vents:**
  - A chamfered **`50.0 × 21.6 mm` open window** on the back exposes over 70% of the anodized aluminum heatsink directly to ambient air while retaining the block securely around its perimeter (with 4 internal `Ø6.4 mm` relief pockets in case bottom M2.5 screw heads sit slightly proud).
  - **24 support-free vertical stadium vents** (`11` top chimney exhaust, `7` bottom intake, `3 + 3` left/right cross-vents) sweep air directly between the top aluminum heatsink plate and the underside of the Unicorn HAT Mini (`HT16D35A` LED drivers) while staying strictly below the opaque Unicorn PCB so **zero RGB light leaks out the sides**.
- **Hidden Overhang Pockets:** Internal blind reliefs automatically clear an inserted **microSD card** (`~2.2 mm` overhang on the left edge) and the unexposed **mini-HDMI & USB OTG lips** (`~1.0 mm` overhang on the bottom edge) while keeping the exterior completely clean except for the **PWR IN micro-USB** port.
- **4× Symmetric Opposing-Cantilever Buttons (`A, B, X, Y`) + 2× `+Y` Alignment Pins:** Plungers align directly over the SMD tactile switch stems (`X = ±30.85 mm`; `Y = -8.58 mm` and `+2.25 mm`). Tapered M2.5 alignment pins sit ONLY on the two `+Y` GPIO-side holes (`(±29.0, +11.5)`) while 4 pin-free PCB-stop pads level the `-Y` & inter-button bare FR4 zones.

---

## Generated Files (`enclosure/out/`)

| File | Purpose |
| :--- | :--- |
| `fit_check_stencil.stl` | **Print this first (~3 min, ~1.4 g)!** Self-pinning `0.8 mm` calibration card with 2 integrated M2.5 pins that click into the Unicorn HAT Mini's two `+Y` mounting holes to verify hands-free alignment of all 119 LEDs and 4 switch stems. |
| `unicorn_zero_case_bambu.3mf` | **Recommended for Bambu Studio.** Contains `Top_Shell_With_Diffuser` (locked multi-part object with white `0.4 mm` diffuser + dark baffle/shell) and `Bottom_Shell_Dark`, pre-oriented flat on `Z = 0`. |
| `top_shell.stl` / `.step` | Dark top shell, 17×7 pixel baffle, 24 cross-flow vents, and 4 cantilever buttons (face-down print orientation). |
| `diffuser_0_4mm.stl` / `.step` | `0.40 mm` white/translucent screen insert (co-registered with `top_shell`). |
| `bottom_shell.stl` / `.step` | Back bumper cradle with `50 × 21.6 mm` open aluminum heatsink window, microSD/HDMI internal reliefs, PWR micro-USB slot, and snap tongue. |
| `full_assembly.step` | Assembled 3D CAD model for inspection in CAD viewers. |

---

## Bambu Studio Slicing Guide

1. **Quick Fit Check (~3 min):**
   - Print `out/fit_check_stencil.stl` (`0.20 mm` layer height) and lay it over your Unicorn HAT Mini PCB to confirm all 119 LEDs and 4 switches sit centered.
2. **Slicing `unicorn_zero_case_bambu.3mf`:**
   - **Build Plate:** Textured PEI gives a matte anti-glare "display" texture; Smooth PEI gives a glossy screen finish.
   - **Layer Height:** `0.20 mm` (First layer `0.20 mm` as well, so the `0.40 mm` diffuser prints as **2 solid layers**).
   - **Wall Generator:** **Arachne** (default in Bambu Studio).
   - **Supports:** **Off** (100% support-free).
   - **Material Note:** Matte White PLA/PETG for the `0.40 mm` diffuser and opaque Matte Black/Charcoal PLA or **PETG** for the shells (PETG is especially nice if you run LEDs at 100% white brightness or heavy CPU loads).
   - **Single-Spool (No AMS) Option:** Set `Top_Shell_With_Diffuser` to White, slice at `0.20 mm`, add a **Pause at Layer 3 (`0.60 mm`)**, and swap to Black filament.

---

## Regenerating After Parameter Edits

Edit any dimension in `enclosure/params.py` (such as `alu_case_height`, `alu_bottom_to_pi_pcb`, `board_to_board_gap`, or `led_pitch_x`) and run:

```bash
python enclosure/generate.py
```
