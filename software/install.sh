#!/bin/sh
# shuffy installer. Run ONCE with sudo on the Pi (Raspberry Pi OS Lite 64-bit, Trixie or Bookworm).
# Safe to run again: packages, copies, config.txt block and units are replaced in place.
# It does not reboot. Reboot yourself after it finishes.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "run as root: sudo sh install.sh" >&2
    exit 1
fi

SRC="$(cd "$(dirname "$0")" && pwd)"
INSTALL=/opt/shuffy
CONFIG=/boot/firmware/config.txt
USER_NAME="${SUDO_USER:-pi}"
HOME_DIR="$(getent passwd "$USER_NAME" | cut -d: -f6)"
MUSIC=/srv/music
if [ -z "$HOME_DIR" ]; then
    echo "user $USER_NAME not found: run as your normal user with: sudo sh install.sh" >&2
    exit 1
fi

echo "== packages"
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    python3-venv python3-pil python3-spidev python3-lgpio \
    python3-evdev mpd mpc alsa-utils raspi-utils
if ! command -v pinctrl >/dev/null 2>&1; then
    echo "WARNING: pinctrl not found. The shutdown hook falls back to raspi-gpio. Install raspi-utils if neither exists." >&2
fi

echo "== python code and display driver"
python3 -m venv --system-site-packages "$INSTALL/venv"
"$INSTALL/venv/bin/pip" install --quiet --upgrade luma.oled
rm -rf "$INSTALL/shuffy"
cp -a "$SRC/shuffy" "$INSTALL/shuffy"
find "$INSTALL/shuffy" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true

echo "== config.txt (block between markers, backup kept)"
if [ ! -e "$CONFIG.shuffy-orig" ]; then
    cp -a "$CONFIG" "$CONFIG.shuffy-orig"
fi
PYTHONPATH="$INSTALL" python3 -m shuffy.bootconfig "$CONFIG"

echo "== audio (dmix, one format)"
if [ -e /etc/asound.conf ] && [ ! -e /etc/asound.conf.shuffy-orig ]; then
    cp -a /etc/asound.conf /etc/asound.conf.shuffy-orig
fi
install -m 0644 "$SRC/etc/asound.conf" /etc/asound.conf

echo "== systemd: watchdog, shutdown hook, service"
install -d /etc/systemd/system.conf.d
install -m 0644 "$SRC/etc/systemd/system.conf.d/90-shuffy-watchdog.conf" /etc/systemd/system.conf.d/
install -d /usr/lib/systemd/system-shutdown
install -m 0755 "$SRC/etc/shuffy-latch" /usr/lib/systemd/system-shutdown/shuffy-latch
install -m 0644 "$SRC/etc/systemd/system/shuffy.service" /etc/systemd/system/shuffy.service

echo "== music: $MUSIC (mode 0755, owned by $USER_NAME), MPD runs as user mpd"
install -d -m 0755 "$MUSIC"
chown "$USER_NAME" "$MUSIC"
chmod 0755 "$MUSIC"
if [ -e "$HOME_DIR/Music" ] || [ -L "$HOME_DIR/Music" ]; then
    echo "$HOME_DIR/Music already exists: left as it is"
else
    ln -s "$MUSIC" "$HOME_DIR/Music"
    chown -h "$USER_NAME" "$HOME_DIR/Music"
    echo "linked $HOME_DIR/Music -> $MUSIC"
fi
if [ -e /etc/mpd.conf ] && [ ! -e /etc/mpd.conf.shuffy-orig ]; then
    cp -a /etc/mpd.conf /etc/mpd.conf.shuffy-orig
fi
install -m 0644 "$SRC/etc/mpd.conf.shuffy" /etc/mpd.conf

echo "== enable services (they start after the reboot, with the overlays)"
systemctl daemon-reload
systemctl enable mpd.service
# Debian's mpd.socket would open port 6600 to the whole network and override
# bind_to_address in mpd.conf. Enabling mpd.service pulls it in, so disable it.
systemctl disable mpd.socket
systemctl enable shuffy.service

echo "== checks"
if [ -x /usr/bin/pinctrl ] || command -v pinctrl >/dev/null 2>&1; then echo "pinctrl: ok"; fi
bash -n "$SRC/etc/shuffy-latch" && echo "hook syntax: ok"
aplay -l 2>/dev/null | grep -q sndrpihifiberry && echo "DAC sound card present" || echo "no sound card yet: expected until the reboot"
echo "done. Reboot now: sudo reboot"
