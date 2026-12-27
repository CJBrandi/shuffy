# Putting Shuffy OS on a shuffy

**Nobody has done this on a real shuffy yet.** It was tested with Raspberry Pi's own system in a virtual machine. The points that only the real thing can show are in [hardware-test.md](hardware-test.md).

There are two ways. Both end with the same system: Raspberry Pi OS Lite, without a desktop, and shuffy as the only program that is always running. It starts by itself whenever the shuffy is switched on.

## A finished SD card
You need a microSD card with 8 GB or more, a card reader, and [Raspberry Pi Imager](https://www.raspberrypi.com/software/) 2 or newer, for Windows, Mac or Linux.

1. Download [shuffy-os.rpi-imager-manifest](https://github.com/CJBrandi/shuffy/releases/latest/download/shuffy-os.rpi-imager-manifest) and double-click it. Imager asks whether to open it: **Open**.
2. Choose **shuffy**, then **Shuffy OS**, then your card. **Everything on that card will be deleted.**
3. Set the name, Wi-Fi, your user and SSH when Imager asks. If it offers interfaces (SPI, I2C, serial), leave them as they are: they make the Pi restart once, and a restart switches a shuffy off. Shuffy sets what it needs itself.
4. Write the card, put it in, and hold the knob until the screen lights up. The first start takes longer, because the system fills the card.

If the double-click does nothing, open Imager, then **App options**, **Content repository**, and choose the file there.

Any other program that writes `.img.xz` files works too, with the image from the [newest release](https://github.com/CJBrandi/shuffy/releases/latest). Then there is no user and no SSH: set Wi-Fi in **Settings**, which asks for your country first. Music then comes from a phone, with **Drop** (below).

## One command
For a Pi that runs Raspberry Pi OS Lite, 64-bit, Trixie already, with internet and 1 GB of free space:

```
curl -fsSL https://raw.githubusercontent.com/CJBrandi/shuffy/main/install.sh | sudo sh
```

It takes some minutes, and says when it is done. Then `sudo poweroff`, and hold the knob until the screen lights up. The Pi never restarts by itself for this. If the connection breaks or the power goes, run it again: it continues.

The script checks that the download arrived whole. That is no protection from somebody who has taken over the GitHub account.

## Music
**From a phone or computer on the same Wi-Fi:** open **Drop** on the shuffy, open the address it shows in a browser, enter the code and choose your songs. [What Drop does and how safe it is](apps/drop.md).

**Over SSH:** copy it to the folder `Music` of your user, which is the same as `/srv/music`:

```
scp -r "My Album" you@shuffy.local:Music/
```

It is `shuffy.local` unless you gave it another name. The Music app finds new songs by itself.

Apps that may save files can do so in `Music` itself, but may be refused in a folder you copied there yourself.

## Updating
| | |
|---|---|
| `sudo shuffy update --shuffy` | The newest Shuffy OS. The version before stays on the card |
| `sudo shuffy update --system` | Raspberry Pi OS itself. Nothing updates by itself in the background, so do this now and then |
| `sudo shuffy update` | The apps you installed |

**Settings**, **About**, **Check for updates** says whether there is a newer Shuffy OS.

## Going back
`sudo shuffy uninstall` removes Shuffy OS and puts back every system file it had changed. If you have changed one of them yourself since, yours stays, and it says so. Music, installed apps and Debian's packages stay. With `--delete-data`, the apps and what they saved go too.

**On a shuffy, the power is only held on by this program.** Without it, a shuffy goes off as soon as you let go of the knob.

## What it changes
Everything is in [system_setup.py](../software/shuffy/system_setup.py): the display, sound card and knob in `config.txt`, MPD only for this device and only when music is needed, and the services a shuffy has no use for are off. Bluetooth is only for headphones and speakers. From the network, shuffy only answers to its name (`shuffy.local`), and to SSH if you switched it on.
