# unicornhatmini-lab

Drop-in Pygame desktop simulator for [`pimoroni/unicornhatmini-python`](https://github.com/pimoroni/unicornhatmini-python) + `gpiozero.Button`, alongside a collection of 17×7 RGB pixel games and experiments that run unmodified on Raspberry Pi hardware.

![Unicorn HAT Mini Simulator Preview](docs/simulator_preview.png)

## Project Structure

```text
├── GAMES.md                       # 12-game progression roadmap
├── pyproject.toml                 # Mac dev environment (simulator + pytest)
├── simulator/                     # Mac-only drop-in shims (do NOT install on Pi)
│   ├── _unicorn_sim/              # Pygame board renderer, state & CLI runner
│   ├── unicornhatmini/            # Drop-in UnicornHATMini shim
│   └── gpiozero/                  # Drop-in Button shim
├── games/                         # Pure Raspberry Pi-compatible games
│   └── common/                    # Shared pure-Python helpers
├── examples/
│   └── demo_setup.py              # Hardware / simulator verification script
└── tests/
    └── test_simulator.py
```

## Mac Setup & Usage

Install the simulator environment:

```bash
uv sync
```

Run the test demo or any game in `games/`:

```bash
uv run python examples/demo_setup.py
```

*(Optional)* For scripts that sleep for long periods or block waiting on button callbacks, use the macOS main-thread runner:

```bash
uv run unicorn-sim examples/demo_setup.py
```

## Controls

| HAT Button | BCM Pin | Board Position | Keyboard Shortcuts | Mouse |
| :--- | :---: | :--- | :--- | :--- |
| **Button A** | `5` | Top-Left | `A` or `W` | Click / Hold **A** |
| **Button B** | `6` | Bottom-Left | `B` or `S` | Click / Hold **B** |
| **Button X** | `16` | Top-Right | `X` or `↑` (Up Arrow) | Click / Hold **X** |
| **Button Y** | `24` | Bottom-Right | `Y` or `↓` (Down Arrow) | Click / Hold **Y** |
| *Quit* | — | — | `Esc` or Window Close | — |

## Running on a Real Raspberry Pi

Everything inside `games/` and `examples/` uses standard hardware imports (`unicornhatmini` and `gpiozero`) with zero simulator dependencies:

1. Copy `games/` (or clone the repo) onto your Raspberry Pi—**do not** run `uv sync` / `pip install .` on the Pi so you don't overwrite the real hardware libraries.
2. Ensure Pimoroni's library is installed (`pip install unicornhatmini gpiozero`).
3. Run any game directly:
   ```bash
   python3 games/01_reflex_tug.py
   ```

## Running Tests

```bash
uv run pytest
```
