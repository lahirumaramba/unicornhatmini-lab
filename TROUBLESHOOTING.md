# Troubleshooting

Common setup and hardware issues on Raspberry Pi and desktop platforms.

---

## 1. `FileNotFoundError` (`spidev.SpiDev(0, 0)`) or `lgpio.error: 'GPIO busy'` on Raspberry Pi

If SPI is not enabled yet:
```text
File ".../unicornhatmini/__init__.py", line 45, in __init__
    self.left_matrix = (spidev.SpiDev(0, 0), 8, 0)
FileNotFoundError: [Errno 2] No such file or directory
```

Or if SPI is enabled without remapping chip-selects:
```text
File ".../unicornhatmini/__init__.py", line 57, in __init__
    GPIO.setup(pin, GPIO.OUT, initial=GPIO.HIGH)
lgpio.error: 'GPIO busy'
```

### Why it happens
1. **`FileNotFoundError`:** SPI is disabled by default on Raspberry Pi OS, so `/dev/spidev0.0` and `/dev/spidev0.1` do not exist until `dtparam=spi=on` is enabled and the Pi reboots.
2. **`GPIO busy`:** Pimoroni's `unicornhatmini` library opens `/dev/spidev0.*` for SPI data/clock (`GPIO 10/11`), **and** manually claims `GPIO 8` (`CE0`) and `GPIO 7` (`CE1`) as regular GPIO outputs. On Raspberry Pi OS Bookworm / Trixie (and all Pi 5 boards), `rpi-lgpio` uses the Linux GPIO character device, where the kernel `spi0` driver strictly locks `GPIO 8` and `GPIO 7`.

### Fix (One-Time Pi Setup)
1. Enable hardware SPI **and** remap the kernel's SPI chip-selects onto **GPIO 26 & 27** (which are unconnected on the Unicorn HAT Mini PCB), then reboot once:
   ```bash
   sudo raspi-config nonint do_spi 0
   grep -qxF "dtoverlay=spi0-2cs,cs0_pin=26,cs1_pin=27" /boot/firmware/config.txt \
     || echo "dtoverlay=spi0-2cs,cs0_pin=26,cs1_pin=27" | sudo tee -a /boot/firmware/config.txt
   sudo reboot
   ```
   *(On older Raspberry Pi OS releases where `/boot/firmware/config.txt` does not exist, use `/boot/config.txt` instead.)*
2. After rebooting, verify the SPI devices exist:
   ```bash
   ls /dev/spidev0.*
   # Expected: /dev/spidev0.0  /dev/spidev0.1
   ```
3. If you ever see `GPIO busy` later, make sure another Python script isn't already holding the pins in the background:
   ```bash
   pkill -f python
   ```

---

## 2. `spidev` or `lgpio` Fails to Build During `uv sync` on Pi

On newer Python versions (such as Python 3.13 on Raspberry Pi OS Trixie) where prebuilt `lgpio` or `spidev` wheels may not exist yet, `uv sync` compiles them from source. Install the C headers and SWIG once, then re-run `uv sync`:

```bash
sudo apt update
sudo apt install -y python3-dev swig liblgpio-dev
uv sync
```

---

## 3. Running on Raspberry Pi Without `uv` (System `python3`)

If you prefer Raspberry Pi OS's system Python instead of `uv`:

```bash
sudo apt update
sudo apt install -y python3-spidev python3-gpiozero python3-rpi-lgpio python3-pil
pip install --break-system-packages unicornhatmini
```

Then run any script directly:

```bash
python3 games/01_auto_race.py
```

*(Note: If you previously created a `.venv` folder in the repo and want to clean it up, remove it with `rm -rf .venv`.)*

---

## 4. Simulator Window Freezes on Scripts That Only `sleep()` or `pause()`

Normally, the desktop simulator pumps window and input events automatically each time your script calls `uhm.show()`. If you run a script that sleeps for several seconds between frames or blocks inside `signal.pause()` waiting for button callbacks, launch it with the dedicated runner so the window stays responsive at 60 FPS on macOS:

```bash
uv run unicorn-sim examples/demo_setup.py
```

---

## 5. Bluetooth Speaker Won't Connect Over SSH or Clips Short Beeps

- **`br-connection-profile-unavailable` when connecting over SSH:** WirePlumber disables Bluetooth audio profiles when no desktop monitor session is active.
- **Short retro chirps (`35–95 ms`) sound cut off:** Portable Bluetooth speakers enter standby during silence unless kept awake.

See [BLUETOOTH_AUDIO.md](BLUETOOTH_AUDIO.md) for the one-time WirePlumber headless SSH config and details on `games.common.SoundBank`.
