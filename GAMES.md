# Unicorn HAT Mini — Game Progression Roadmap

A curated progression of 12 pixel games tailored specifically for the **Pimoroni Unicorn HAT Mini** (`17 × 7` RGB LEDs + 4 tactile buttons: `A`, `B`, `X`, `Y`), ordered from simplest to most complex.

---

## Tier 1: Tiny & Immediate (Timing, State & Basic Input)

- [x] **1. Mattel Auto Race (1976)** ([games/01_auto_race.py](games/01_auto_race.py))
  - **Gameplay:** Vertical `7 × 17` handheld 4-lap time-trial racer inspired by the 1976 Mattel Electronics classic. Shift gears `1–4` to climb up the highway while weaving across 3 lanes; collisions push you back and downshift to Gear 1 while racing the shoulder timer bar.
  - **Controls:** `A`/`←` (Steer Left), `B`/`→` (Steer Right), `X`/`↑` (Gear Up), `Y`/`↓` (Gear Down)
  - **Builds:** Portrait `set_rotation(90)` coordinate layout, multi-gear speed curves, fair traffic spawning, push-back collision recovery, `3×5` pixel score/lap glyphs.

- [ ] **2. Reflex Tug-of-War** *(1P or 2P)*
  - **Gameplay:** Wait for the center LED to flash green, then press first (`A` vs. `X`) to pull a glowing marker toward your end of the 17-pixel bar. Pressing too early pushes it the wrong way!
  - **Controls:** `A` (Left player), `X` (Right player / vs. CPU), `B` (Reset)
  - **Builds:** Frame timing, edge-triggered button callbacks, 1D score/position rendering.

- [x] **2. Simon Says (4-Corner Memory)** ([games/02_simon_says.py](games/02_simon_says.py))
  - **Gameplay:** The four corners of the `17 × 7` matrix (`A`=Red, `B`=Blue, `X`=Cyan, `Y`=Green) pulse an expanding color pattern; repeat it using the matching corner buttons.
  - **Controls:** `A`, `B`, `X`, `Y` (direct 1:1 match with the 4 physical corners)
  - **Builds:** Simple game state machine (`WATCH` → `INPUT` → `DYING` → `GAME_OVER`), tiered sequence playback, radial color-fade animations, musical triad SFX, expected-corner hint, `3×5` score readout.

- [x] **3. Falling Catcher** ([games/03_falling_catcher.py](games/03_falling_catcher.py))
  - **Gameplay:** Slide a 3-pixel shield paddle along the bottom row to catch falling emerald sparks (and rare ice-cyan shield stars) while dodging crimson meteors as drop speed increases.
  - **Controls:** `B` (Move Left, tap or hold), `Y` (Move Right, tap or hold), `A` (Start / Restart)
  - **Builds:** Reachability-fair continuous entity spawning, tick speed-up, paddle shield encoding, DAS auto-shift, point/paddle collision, `3×5` score readout.

---

## Tier 2: Classic Arcade Loops (2D Motion, Physics & Grids)

- [x] **4. Flappy Pixel** ([games/04_flappy_pixel.py](games/04_flappy_pixel.py))
  - **Gameplay:** Guide a single bright pixel across the 17-column corridor by tapping to flap through scrolling vertical wall gaps.
  - **Controls:** Any button (`A`/`B`/`X`/`Y`) to flap
  - **Builds:** Float gravity & velocity quantized cleanly onto a 7-pixel-tall vertical axis, scrolling obstacle columns, velocity-tinted bird & wing puffs, retro SFX, `3×5` score & high-score readout.

- [ ] **5. Micro Pong** *(1P vs. AI or 2P Local)*
  - **Gameplay:** Classic paddle rally across the `17 × 7` court, with dim score pips rendered along the top border.
  - **Controls:** `A`/`B` (Left paddle Up/Down), `X`/`Y` (Right paddle Up/Down — or toggle AI opponent)
  - **Builds:** 2D ball velocity, paddle deflection angles, simple AI tracking.

- [x] **6. Gradient Snake** ([games/06_snake.py](games/06_snake.py))
  - **Gameplay:** Classic growing snake across all 119 cells (`17 × 7`), using a head-to-tail color gradient so the body path stays readable even when tightly coiled.
  - **Controls:** 4-button cardinal mode (`A`/`←`=Left, `B`/`→`=Right, `X`/`↑`=Up, `Y`/`↓`=Down) or 2-button relative steering (`--relative`: `A` = Turn Left, `X` = Turn Right)
  - **Builds:** Deque grid body management, buffered turn queue, simultaneous tail-vacate collision, unoccupied food spawning, HSV trail gradients & digestive gulp pulses, `3×5` score readout.

---

## Tier 3: Multi-Entity Action (Projectiles, HP Colors & Rotation)

- [ ] **7. RGB Breakout**
  - **Gameplay:** Bounce a ball off a bottom paddle to clear multi-hit brick rows where LED color encodes remaining brick HP (Magenta → Cyan → Green), plus occasional wide-paddle drops.
  - **Controls:** `B` (Left), `Y` (Right), `A`/`X` (Launch ball)
  - **Builds:** Destructible grid tiles, color-encoded state, corner bounce resolution, power-up drops.

- [ ] **8. Side-Scrolling Space Shooter**
  - **Gameplay:** Pilot a ship on the left column (`x=0`) firing lasers across the 17-column expanse against incoming enemy waves, asteroids, and a multi-pixel boss.
  - **Controls:** `A` (Up), `B` (Down), `X` (Fire laser), `Y` (Shield / Smart bomb)
  - **Builds:** Multiple entity pools (projectiles, enemies, hit particles), fire cooldowns, wave scripting.

- [ ] **9. 4-Lane Rhythm Drop**
  - **Gameplay:** Colored beat notes stream across 4 lanes toward a hit zone; press `A`, `B`, `X`, or `Y` on beat for color-burst accuracy feedback (Perfect / Good / Miss).
  - **Controls:** `A`, `B`, `X`, `Y` (one button per lane)
  - **Builds:** Millisecond timing windows, pattern/chart data structures, visual combo feedback without text.

---

## Tier 4: Systems & Worlds (Matrix Transforms, Cameras & Terrain)

- [x] **10. Micro Tetris / Portrait Stacker (`7 × 17`)** ([games/10_tetris.py](games/10_tetris.py) · [screenshots](docs/micro_tetris.md))
  - **Gameplay:** Uses `set_rotation(90)` to turn the board into a tall `7 × 17` handheld well. Shift, rotate, and drop 7-bag tetrominoes with wall kicks, a dim ghost landing preview, line-clear & quad-Tetris animations, retro SFX, and a `3×5` lines readout on Game Over.
  - **Controls:** `A`/`←` (Left), `B`/`→` (Right), `X`/`↑` (Rotate), `Y`/`↓` (Soft Drop)
  - **Builds:** Portrait hardware rotation (`7 × 17`), 7-bag randomizer, piece rotation & wall kicks, DAS/soft-drop hold handling, row-clear compaction.

- [ ] **11. Torchlight Micro-Rogue (Scrolling Dungeon)**
  - **Gameplay:** Explore a larger procedural dungeon (e.g., `32 × 32`) viewed through a scrolling `17 × 7` camera centered on your hero, with warm torchlight brightness falloff, keys, doors, and bump-to-attack monsters.
  - **Controls:** `A` (Up), `B` (Down), `X` (Left), `Y` (Right)
  - **Builds:** Camera viewport over a larger world map, procedural room/corridor generation, radial lighting/fog-of-war.

- [ ] **12. Destructible Tank Duel** *(1P vs. AI or 2P)*
  - **Gameplay:** Two tanks sit on opposite ends of a `17 × 7` procedural hill landscape. Adjust aim angle and hold-to-charge shot power to lob arcing shells that carve real craters out of the pixel terrain, with a wind indicator on the top row.
  - **Controls:** `A`/`B` (Aim angle), Hold `X` (Charge & fire), `Y` (Move 1px)
  - **Builds:** Ballistic projectile arcs, destructible terrain bitmap, button hold-duration charging, turn-based loop.
