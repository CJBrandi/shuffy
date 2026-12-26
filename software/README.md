# shuffy software

Software for the shuffy pocket music player (Raspberry Pi Zero 2 W).

**Nothing here has been run on real hardware.** It was only tested on a computer
with fake parts and a simple model of the board. Expect to fix some things.

**Do steps 1 to 3 while the Pi is still a loose board**, before you solder it to
the shuffy board. Later its own power port must never be used again, and without
this software shuffy switches off as soon as you let go of the knob.

**Want to write an app or a game?** You do not need a shuffy: [docs/apps/README.md](../docs/apps/README.md).

## 1. Prepare the SD card

Two ways, both in [docs/install.md](../docs/install.md): a finished card, or one command on Raspberry Pi OS Lite.
While the Pi is a loose board, plug a USB charger into the Pi's own **power** port (micro-USB).

## 2. Install from this folder instead

If you have changed something here, copy the folder to a Pi with Raspberry Pi OS Lite (64-bit), Trixie, and install that.
Replace `pi` with your user name. Run this on your computer, from the folder that contains `software`:

```
scp -r software pi@shuffy.local:shuffy-software
```

```
ssh -t pi@shuffy.local sudo sh shuffy-software/install.sh
```

## 3. Check it

Shuffy starts when the Pi starts the next time. On a loose Pi, `sudo reboot` is fine. Log in again after a minute.
GPIO24 should be an output and high (`op`, `hi`); this only reads it:

```
pinctrl get 24
```

Now is a good time to add music, see [docs/install.md](../docs/install.md). Then switch the Pi off, unplug it, and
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

Then hold the knob for 10 seconds. It should say "Powering off", shut down, and the
power should go off completely. If it does not, unplug the battery and check the shutdown messages
and your soldering. Do not leave it unattended until this works.

**Already soldered in, but no software yet?** Do not use the Pi's own port. Put
the SD card in your computer, open `config.txt` on it, and add these two lines at
the end. Then the knob can switch shuffy on and it stays on, so you can do steps
2 and 3 with shuffy on its USB-C charger:

```
[all]
gpio=24=op,dh
```

## Sound level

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
Performance Options, Overlay File System. Turn it off again to add music, apps or settings: with it, nothing is kept.

```
sudo raspi-config
```

## Settings

### Display type: SH1106 or SSD1306

If the picture is shifted by a couple of pixels, has noise at one edge, or stays
blank, try the other type. On the Pi:

```
sudo nano /opt/shuffy/current/shuffy/config.py
```

Change `OLED_DRIVER = "sh1106"` to `"ssd1306"`. Upside down? Change
`OLED_ROTATE = 2` to `0`. Then:

```
sudo systemctl restart shuffy
```

An update brings back the values from the release.

### Knob turns the wrong way

In the shuffy block at the end of `config.txt`, swap the numbers so that the line has `pin_a=27,pin_b=17`. Then `sudo poweroff`, and start it again:

```
sudo nano /boot/firmware/config.txt
```

## Troubleshooting

**`sudo reboot` switched it off.** That is normal, also on the charger. Hold the
knob to start it again, or keep holding it while it reboots.

**It does not start.** Hold the knob longer. Charge the battery. Check the joints
of the boost board, and that the stripes of D2 and D3 are at the square pads.

**It switches off when you let go of the knob.** Hold it longer. If that does not
help, the software is not installed: see the end of step 4.

**No screen.** Check the two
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

**No songs.** Open Music once, then look what it has found:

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
