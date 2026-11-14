# Bluetooth Speaker Setup (Raspberry Pi Zero 2 W)

Neither the **Raspberry Pi Zero 2 W** nor the **Pimoroni Unicorn HAT Mini** includes a 3.5 mm audio jack or built-in speaker, and the HAT occupies the 40-pin GPIO header. Pairing an external Bluetooth speaker is the simplest hardware-free way to get game sound effects out of the Pi.

---

## 1. One-Time Audio & Headless SSH Setup (Bookworm / Trixie)

### Install PipeWire Bluetooth & ALSA Packages
On **Raspberry Pi OS Desktop**, these are usually pre-installed. On **Raspberry Pi OS Lite**, install them first:

```bash
sudo apt update
sudo apt install -y pipewire-audio libspa-0.2-bluetooth pipewire-alsa alsa-utils
```

### Allow Bluetooth Audio Over SSH (`seat-monitoring` Fix)
By default on Raspberry Pi OS (Trixie / WirePlumber 0.5+), WirePlumber only exposes Bluetooth audio profiles when a user is logged into a physical monitor/desktop session (`seat0`). When running headless over SSH, `bluetoothctl connect` will fail with:

```text
Failed to connect: org.bluez.Error.Failed br-connection-profile-unavailable
```

Create a WirePlumber drop-in config to disable the physical-seat check, enable user session lingering (so audio stays active without an open desktop session), and restart the services:

```bash
mkdir -p ~/.config/wireplumber/wireplumber.conf.d
cat << 'EOF' > ~/.config/wireplumber/wireplumber.conf.d/51-disable-seat.conf
wireplumber.profiles = {
  main = {
    monitor.bluez.seat-monitoring = disabled
  }
}
EOF

sudo loginctl enable-linger $USER
sudo systemctl restart bluetooth
systemctl --user restart pipewire wireplumber
```

---

## 2. Pair and Connect a Bluetooth Speaker

1. Put your Bluetooth speaker into **pairing mode** (and disconnect it from phones/laptops nearby so they don't grab it first).
2. Ensure Bluetooth isn't soft-blocked and start `bluetoothctl`:
   ```bash
   sudo rfkill unblock bluetooth
   bluetoothctl
   ```
3. Inside the `[bluetoothctl]>` prompt, scan for your speaker:
   ```text
   power on
   agent on
   default-agent
   scan on
   ```
4. Wait until your speaker appears (e.g., `[NEW] Device AA:BB:CC:DD:EE:FF My Speaker`), then stop scanning, pair, trust (for auto-reconnect), and connect using its MAC address:
   ```text
   scan off
   pair AA:BB:CC:DD:EE:FF
   trust AA:BB:CC:DD:EE:FF
   connect AA:BB:CC:DD:EE:FF
   exit
   ```

### Reconnecting Later
Once paired and trusted, the speaker should reconnect automatically when powered on. You can also trigger a connection directly from bash at any time:

```bash
bluetoothctl connect AA:BB:CC:DD:EE:FF
```

---

## 3. Verify Audio Output & Volume

Check that PipeWire sees your speaker under `Audio -> Sinks`:

```bash
wpctl status
```

Look for an asterisk (`*`) next to your speaker under `Sinks:`:

```text
 ├─ Sinks:
 │  *   74. My Speaker                          [vol: 0.75]
```

If another device has the `*` instead, set your speaker's ID as the default sink:

```bash
wpctl set-default 74
```

### Volume & Test Commands

```bash
# Set volume to 50% (or adjust relatively with 5%+ / 5%-)
wpctl set-volume @DEFAULT_AUDIO_SINK@ 50%

# Mute / unmute toggle
wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle

# Play a built-in stereo/mono test WAV via PipeWire
pw-play /usr/share/sounds/alsa/Front_Center.wav
```

---

## 4. Tips for Game Sound Effects on Pi Zero 2 W

- **Keep audio in stereo A2DP mode:** Many portable speakers include a built-in microphone (`bluez_input...` in `wpctl status`). Avoid opening audio *input/recording* streams in game code, as activating the mic switches the speaker from high-quality **A2DP** output to low-bitrate **HFP/HSP** call quality.
- **Use `games.common.SoundBank` for game SFX ([games/common/sound.py](games/common/sound.py)):** One-shot CLI calls (`pw-play clip.wav`) let WirePlumber and Bluetooth speaker amplifiers enter standby between presses, clipping `35–95 ms` retro chirps. `SoundBank` keeps a single persistent `48 kHz` stereo PipeWire/ALSA stream open with an inaudible `±1` LSB (`-90 dBFS`) keep-alive dither and mixes overlapping voices in memory (~10.7 ms slices).
- **2.4 GHz Wi-Fi / Bluetooth coexistence:** The Pi Zero 2 W shares a single 2.4 GHz radio and antenna between Wi-Fi and Bluetooth. Store `.wav` sound effects locally in the repo rather than streaming audio over Wi-Fi during gameplay to avoid dropouts.
- **Inspecting logs if connection fails:**
  ```bash
  journalctl --user -u wireplumber -n 30 --no-pager
  ```
