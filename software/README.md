# shuffy software

Software for the shuffy pocket music player (Raspberry Pi Zero 2 W).

**Nothing here has been run on real hardware.** It was only tested on a computer
with fake parts and a simple model of the board. Expect to fix some things.

**Do steps 1 to 3 while the Pi is still a loose board**, before you solder it to
the shuffy board. Later its own power port must never be used again, and without
this software shuffy switches off as soon as you let go of the knob.

**Want to write an app or a game?** You do not need a shuffy: [docs/apps/README.md](../docs/apps/README.md). The steps below
still install the music player. The new core has a start program for the real screen, knob and button, `python -m shuffy.core`,
but no service starts it yet, and it was only run in the emulator, never on a board. To try it on an installed shuffy:

```
sudo systemctl stop shuffy
cd /opt/shuffy && sudo venv/bin/python -m shuffy.core --apps ~/software/apps
```

Apps then run as root, without a sandbox: only start apps you trust. `sudo systemctl start shuffy` brings the player back.

## 1. Prepare the SD card

Use Raspberry Pi Imager on your computer.

- Device: Raspberry Pi Zero 2 W.
- System: **Raspberry Pi OS Lite (64-bit)**, Trixie or Bookworm.
- In the settings: hostname `shuffy`, a user name and password, your Wi-Fi,
  and turn SSH on.

Put the card in the loose Pi. Plug a USB charger into the Pi's own **power** port
(micro-USB) and wait a few minutes for the first boot.

## 2. Copy this folder to the Pi

In the examples, replace `pi` with your user name. Run this on your computer,
from the folder that contains `software`:

```
scp -r software pi@shuffy.local:shuffy-software
```

## 3. Install

```
ssh pi@shuffy.local
```

```
cd shuffy-software
```

```
sudo sh install.sh
```

It needs internet. It does not reboot by itself. When it says "done":

```
sudo reboot
```

Log in again after a minute. GPIO24 should be an output and high
(`op`, `hi`); this only reads it:

```
pinctrl get 24
```

Now is a good time to add music (below). Then switch the Pi off, unplug it, and
build shuffy with `outputs/BUILD.md`:

```
sudo poweroff
```

## 4. First start of the finished shuffy

Hold the knob for about 5 seconds, let go, and wait for the screen. Log in with
`ssh`. The sound card list should contain `sndrpihifiberry`. (That is only the name
of the driver. This kind of DAC cannot answer, so the name also shows up when the
DAC is missing.)

```
aplay -l
```

Look at the program's messages:

```
journalctl -u shuffy -b
```

Then hold the knob for 2 seconds. It should shut down and the power should go off
completely. If it does not, unplug the battery and check the shutdown messages
and your soldering. Do not leave it unattended until this works.

**Already soldered in, but no software yet?** Do not use the Pi's own port. Put
the SD card in your computer, open `config.txt` on it, and add these two lines at
the end. Then the knob can switch shuffy on and it stays on, so you can do steps
2 and 3 with shuffy on its USB-C charger:

```
[all]
gpio=24=op,dh
```

## Controls

| What you do | What happens |
|---|---|
| Off: hold the knob about 5 seconds | Starts. Then the Pi needs a while to boot before you see or hear anything |
| Turn the knob | Volume (player screen only) |
| Click | Play or pause |
| Double click | Next song |
| Hold 2 seconds | Power off, also on the charger |

It plays all songs in random order. At power-on the volume is 30 %.
**Try it with the headphones off your ears first.** 100 % on the screen is 9 dB below
the loudest the board can do. Too quiet for your headphones? Raise `VOLUME_LIMIT` in
`shuffy/config.py` in small steps.

## Charging and the battery

Charge through the USB-C port. It works with shuffy on or off, and shuffy can play
while it charges. The software has no part in it and does not see the charger. Two
lights show through the slot in the back: red while it charges, green when it is full.

**There is no battery percentage and no warning.** When the battery is empty the
power just goes. That can now and then damage files on the SD card. Once your music
is on it you can make the card read-only: run the command below, then
Performance Options, Overlay File System. Turn it off again to add music.

```
sudo raspi-config
```

## Adding music

Music lives in `/srv/music` on the Pi (also reachable as `~/Music`, unless you
already had a `Music` folder). Copy from your computer:

```
scp -r "My Album" pi@shuffy.local:/srv/music/
```

On the Pi, make sure the music program can read the files:

```
chmod -R a+rX /srv/music
```

```
mpc update
```

New songs are included the next time the player starts.

## Settings

### Display type: SH1106 or SSD1306

If the picture is shifted by a couple of pixels, has noise at one edge, or stays
blank, try the other type. On the Pi:

```
sudo nano /opt/shuffy/shuffy/config.py
```

Change `OLED_DRIVER = "sh1106"` to `"ssd1306"`. Upside down? Change
`OLED_ROTATE = 2` to `0`. Then:

```
sudo systemctl restart shuffy
```

Running `install.sh` again puts back the values from your copied folder, so
change them there too.

### Knob turns the wrong way

In the copied folder, edit `shuffy/bootconfig.py` and swap the numbers so the
line reads `pin_a=27,pin_b=17`:

```
nano ~/shuffy-software/shuffy/bootconfig.py
```

```
sudo sh ~/shuffy-software/install.sh
```

```
sudo reboot
```

## Troubleshooting

**`sudo reboot` switched it off.** That is normal, also on the charger. Hold the
knob to start it again, or keep holding it while it reboots.

**It does not start.** Hold the knob longer. Charge the battery. Check the joints
of the boost board, and that the stripes of D2 and D3 are at the square pads.

**It switches off when you let go of the knob.** Hold it longer. If that does not
help, the software is not installed: see the end of step 4.

**No screen.** The player still works without it. Check the two
solder blobs, the seven display joints and the display type. The display must be set
to 4-wire SPI, see `outputs/BUILD.md`. This should list `spidev0.0`:

```
ls /dev/spidev*
```

**No sound.** Check that `aplay -l` shows `sndrpihifiberry`, and the joints of the DAC, the
amplifier chip and C3, C4. Then look at the logs:

```
journalctl -u shuffy -u mpd -b
```

**"(nothing playing)".** Check that there are songs, then click the knob:

```
mpc listall
```

**Knob does nothing when turned.** Look for a "rotary" device:

```
cat /proc/bus/input/devices
```

**Do not** use `gpiozero` or other tools to set GPIO24. It keeps the power on.
Changing it can cut the power at once.

## Running the tests

On your computer, in this folder:

```
python3 -m venv .venv
```

```
.venv/bin/pip install -e ".[dev]"
```

```
.venv/bin/python -m pytest -n 6
```
