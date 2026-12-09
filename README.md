# unicornhatmini-lab

Welcome! This repo brings together two projects for the [Pimoroni Unicorn HAT Mini](https://shop.pimoroni.com/products/unicorn-hat-mini) (`17×7` RGB LEDs + 4 tactile buttons):

1. **Unicorn HAT Mini Simulator** — Develop on your Mac or PC using standard hardware imports, then run the **exact same Python file** on a Raspberry Pi with zero code changes.
2. **Tiny Pixel Games** — A growing arcade of retro games crafted for `119` RGB pixels and `4` buttons.

[![Full build video on YouTube](docs/youtube_thumbnail.jpg)](https://www.youtube.com/watch?v=MZLYxt64Hm0)

▶ [**Full build video on YouTube**](https://www.youtube.com/watch?v=MZLYxt64Hm0)

---

## 1. The Simulator

![Unicorn HAT Mini Simulator Preview](docs/simulator_preview.png)

Your scripts import `unicornhatmini` and `gpiozero` just like they would on a Raspberry Pi:

```python
from unicornhatmini import UnicornHATMini
from gpiozero import Button
```

Under the hood, `pyproject.toml` installs our Pygame simulator ([`simulator/`](simulator/)) on macOS/Windows and automatically swaps in Pimoroni's real hardware drivers on Linux. Even official [Pimoroni examples](examples/colour-cycle.py) run out of the box!

### Try the Simulator on Mac / Windows

```bash
uv sync

uv run python examples/one_pixel.py           # Minimal 25-line random pixel demo
uv run python examples/button_pixel_demo.py   # Launch pixels + arcade SFX with A/B/X/Y
uv run python examples/scroll_demo.py         # Scrolling 5x7 pixel marquee
```

### Controls & Handheld Rotation

When a script calls `set_rotation(90)` or `set_rotation(270)`, the simulator automatically flips into a **vertical `7×17` handheld** layout.

| Button | Landscape | Portrait (`90°`) | Keyboard | Mouse |
| :--- | :--- | :--- | :--- | :--- |
| **A** | Top-Left | Bottom-Left | `A`, `W`, or `←` | Click / Hold **A** |
| **B** | Bottom-Left | Bottom-Right | `B`, `S`, or `→` | Click / Hold **B** |
| **X** | Top-Right | Top-Left | `X` or `↑` | Click / Hold **X** |
| **Y** | Bottom-Right | Top-Right | `Y` or `↓` | Click / Hold **Y** |
| **Quit** | — | — | `Esc` or Close Window | — |

---

## 2. Games for Unicorn HAT Mini

Every game in [`games/`](games/) is pure hardware-compatible Python — playable in the desktop simulator or on a real Unicorn HAT Mini. See [GAMES.md](GAMES.md) for the full 12-game roadmap.

| # | Game | Layout | Description | Run |
| :---: | :--- | :---: | :--- | :--- |
| **01** | **Mattel Auto Race (1976)** | `7×17` Portrait | Shift through 4 gears, dodge 3 lanes of traffic, and beat the timer across 4 laps. | `uv run python games/01_auto_race.py` |
| **02** | **Simon Says** | `17×7` Landscape | Repeat expanding 4-corner color & musical patterns using the matching corner buttons (`A`/`B`/`X`/`Y`). | `uv run python games/02_simon_says.py` |
| **03** | **Falling Catcher** | `17×7` Landscape | Slide a 3-pixel shield paddle to catch emerald sparks & cyan stars while dodging red meteors. | `uv run python games/03_falling_catcher.py` |
| **04** | **Flappy Pixel** | `17×7` Landscape | Tap any button to flap a glowing pixel through scrolling pipe gaps with arcade SFX. | `uv run python games/04_flappy_pixel.py` |
| **06** | **Gradient Snake** | `17×7` Landscape | Grow across all 119 cells with a head-to-tail HSV gradient, cardinal or `--relative` steering, and retro SFX. | `uv run python games/06_snake.py` |
| **10** | [**Micro Tetris**](docs/micro_tetris.md) | `7×17` Portrait | Stack 7-bag tetrominoes with wall kicks, ghost preview, line-clear flashes, and retro SFX. | `uv run python games/10_tetris.py` |

Games and demos also share a lightweight retro synthesizer ([`games/common/sound.py`](games/common/sound.py)) that plays through `pygame.mixer` on desktop or a Bluetooth speaker on Raspberry Pi.

---

## Running on a Raspberry Pi

Clone the repo onto your Pi (with SPI enabled) and run the exact same commands:

```bash
uv sync
uv run python games/01_auto_race.py
```

- **First-Time Pi Setup & Troubleshooting:** Hit `FileNotFoundError` (`SpiDev`), `GPIO busy`, build issues, or prefer system `python3`? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
- **Bluetooth Audio:** Pair a speaker to a headless Pi Zero 2 W with [BLUETOOTH_AUDIO.md](BLUETOOTH_AUDIO.md).
- **3D-Printable Enclosure:** Build a pocketable diffused handheld case for Pi Zero 2 W + Unicorn HAT Mini with [enclosure/README.md](enclosure/README.md).
- **Tests:** Run the test suite anytime with `uv run pytest`.
