# unicornhatmini-lab

Drop-in Pygame desktop simulator for [`pimoroni/unicornhatmini-python`](https://github.com/pimoroni/unicornhatmini-python) + `gpiozero.Button`, alongside a collection of 17×7 RGB pixel games and experiments that run unmodified on Raspberry Pi hardware.

![Unicorn HAT Mini Simulator Preview](docs/simulator_preview.png)

## Project Structure

```text
├── GAMES.md                       # 12-game progression roadmap
├── BLUETOOTH_AUDIO.md             # Headless Pi Zero 2 W Bluetooth speaker setup for game SFX
├── pyproject.toml                 # Platform-aware dependencies (Mac sim vs. Linux Pi hardware)
├── simulator/                     # Desktop simulator sub-package (`unicornhatmini-sim`)
│   ├── pyproject.toml             # Installed automatically on macOS/Windows only
│   ├── _unicorn_sim/              # Pygame board renderer, state & CLI runner
│   ├── unicornhatmini/            # Drop-in UnicornHATMini shim
│   └── gpiozero/                  # Drop-in Button shim
├── games/                         # Pure hardware-compatible games
│   ├── common/                    # Shared pure-Python helpers
│   └── 01_auto_race.py            # Game 01: Mattel Auto Race (1976) 7x17 handheld
├── examples/
│   ├── demo_setup.py              # Hardware / simulator verification script
│   ├── button_pixel_demo.py       # Minimal A/B/X/Y pixel launcher demo
│   ├── scroll_demo.py             # Portable 5x7 marquee text demo (Mac & Pi)
│   └── intro_animation.py         # 1080p60 YouTube build-up animation generator
└── tests/
    ├── test_simulator.py
    └── test_auto_race.py
```

## Mac / Windows Desktop Setup

Install the simulator environment:

```bash
uv sync
```

Run any demo or game:

```bash
uv run python games/01_auto_race.py
uv run python examples/scroll_demo.py
```

*(Optional)* For scripts that sleep for long periods or block waiting on button callbacks, use the macOS main-thread runner:

```bash
uv run unicorn-sim examples/demo_setup.py
```

## Simulator Controls

When a game sets `set_rotation(90)` or `set_rotation(270)` (like `01_auto_race.py`), the simulator window automatically switches into a **vertical `7×17` handheld** layout!

| HAT Button | BCM Pin | Landscape Position | Portrait (`90°`) Position | Keyboard Shortcuts | Mouse |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **Button A** | `5` | Top-Left | Bottom-Left | `A`, `W`, or `←` | Click / Hold **A** |
| **Button B** | `6` | Bottom-Left | Bottom-Right | `B`, `S`, or `→` | Click / Hold **B** |
| **Button X** | `16` | Top-Right | Top-Left | `X` or `↑` | Click / Hold **X** |
| **Button Y** | `24` | Bottom-Right | Top-Right | `Y` or `↓` | Click / Hold **Y** |
| *Quit* | — | — | — | `Esc` or Window Close | — |

## Running on a Real Raspberry Pi

### 1. Enable SPI & Free CS Pins (One-Time Setup on Bookworm / Trixie)
Pimoroni's `unicornhatmini` driver opens `/dev/spidev0.*` for SPI data/clock (`GPIO 10/11`), **and** manually claims `GPIO 8` (`CE0`) and `GPIO 7` (`CE1`) as regular GPIO outputs. On modern Raspberry Pi OS (Bookworm / Trixie, `rpi-lgpio`), the kernel SPI driver strictly locks `GPIO 8` and `GPIO 7`, causing `lgpio.error: 'GPIO busy'`.

Enable SPI and remap the kernel's hardware CS lines onto unused pins (`GPIO 26` and `GPIO 27` — unconnected on Unicorn HAT Mini), then reboot once:

```bash
sudo raspi-config nonint do_spi 0
echo "dtoverlay=spi0-2cs,cs0_pin=26,cs1_pin=27" | sudo tee -a /boot/firmware/config.txt
sudo reboot
```

### 2. Run Games & Examples
You can run the repo on your Raspberry Pi using **either** `uv` or Raspberry Pi OS's system Python:

### Option 1: Using `uv` (`uv sync` / `uv run`)
`pyproject.toml` uses platform markers (`sys_platform == 'linux'`), so running `uv` on the Raspberry Pi skips `simulator/` completely and installs Pimoroni's real `unicornhatmini`, `gpiozero`, `spidev`, and `rpi-lgpio` drivers into `.venv`:

```bash
# If your Pi uses Python 3.13+, ensure build headers for spidev/lgpio are present once:
sudo apt install -y python3-dev swig liblgpio-dev

uv sync
uv run python games/01_auto_race.py
```

### Option 2: Using System Python (`python3`, no `uv` needed)
If you already installed the hardware packages globally on Raspberry Pi OS (via Pimoroni's installer or `apt` + `pip`), run scripts directly with `python3`:

```bash
# One-time setup on Raspberry Pi OS (Bookworm+):
sudo apt install -y python3-spidev python3-gpiozero python3-rpi-lgpio python3-pil
pip install --break-system-packages unicornhatmini

# Run any game or example directly (if a stale .venv exists from earlier, remove it with `rm -rf .venv`):
python3 games/01_auto_race.py
```

### 3. Optional: Bluetooth Speaker for Game Sound Effects
Since neither the Raspberry Pi Zero 2 W nor the Unicorn HAT Mini has an onboard speaker or audio jack, see [BLUETOOTH_AUDIO.md](BLUETOOTH_AUDIO.md) for headless SSH Bluetooth pairing and PipeWire/WirePlumber setup.

## Running Tests

```bash
uv run pytest
```
