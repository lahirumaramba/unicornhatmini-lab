# Micro Tetris (`7 × 17` Portrait) — Live Simulator Captures

Captured directly from [`games/10_tetris.py`](../games/10_tetris.py) running inside the desktop Pygame simulator ([`simulator/_unicorn_sim/renderer.py`](../simulator/_unicorn_sim/renderer.py)) at `set_rotation(90)` (`480 × 940` handheld portrait mode).

| 1. Mid-Game Stacking & Ghost Preview | 2. 4-Line "Tetris" Clear Sweep | 3. Game Over (`24` Lines Cleared) |
| :---: | :---: | :---: |
| ![Active Gameplay — Falling T-piece with subtle ghost landing preview over a multi-color stack](tetris_gameplay.png) | ![4-Line Tetris Rainbow Clear — Vertical I-bar clearing four rows simultaneously](tetris_quad_clear.png) | ![Game Over Readout — 24 lines cleared rendered in 3x5 pixel digits with rainbow celebration borders](tetris_game_over.png) |
| Active amethyst `T` piece rotating (`X / Up`) with its neutral single-tone landing shadow resting above dimmed cyan `I` and gold `O` blocks. | Dropping a vertical `I` bar (`Y / Dn`) into column 6 triggers the 4-row rainbow flash animation before compacting downward. | Two `3×5` pixel digits fit across the 7-column well (`3 + 1 + 3 = 7`), framed by rainbow celebration bars on a new personal best. |

---

## Controls & Running

```bash
uv run python games/10_tetris.py
```

| Button (Portrait `90°`) | Keyboard | Action |
| :--- | :--- | :--- |
| **A** (Bottom-Left) | `←` / `A` / `W` | Move Left *(tap 1 col, hold for smooth auto-shift)* |
| **B** (Bottom-Right) | `→` / `B` / `S` | Move Right *(tap 1 col, hold for smooth auto-shift)* |
| **X** (Top-Left) | `↑` / `X` | Rotate Clockwise *(with `±1` / `±2` / floor wall kicks)* |
| **Y** (Top-Right) | `↓` / `Y` | Soft Drop *(tap to step 1 row or lock when grounded; hold to zip down)* |
