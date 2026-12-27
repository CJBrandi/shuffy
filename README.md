# shuffy

![shuffy: a white box with a small screen on the left and an orange knob on the right (render)](website/assets/share.jpg)

A pocket computer that starts out as a music player: Raspberry Pi Zero 2 W, headphone DAC, small screen, one knob, battery.
Held sideways: screen left, knob right, USB-C power port on the top edge, headphones on the left side. 100 x 60 x 30.8 mm, plus the knob.

**Nothing here has been built yet.** It passed computer checks only. The board files (rev 0.6) are ready to order, but build and test one before making more.

1. **Buy the parts:** [outputs/SHOPPING.md](outputs/SHOPPING.md)
2. **Order the board:** upload [outputs/shuffy_gerbers.zip](outputs/shuffy_gerbers.zip) (2 layers, 1.6 mm). Order the parts first and hold them against the pictures if you want to be safe.
3. **Print the case:** [case/README.md](case/README.md). Measure the display, encoder and battery first.
4. **Put the software on the SD card first**, before soldering the Pi in: [docs/install.md](docs/install.md)
5. **Solder it:** [outputs/BUILD.md](outputs/BUILD.md)

**Shuffy OS:** Raspberry Pi OS without a desktop, with one service that shows the menu and runs apps. Music, Settings, a game, Drop (files from your phone) and Nearby (the Wi-Fi around you) are included, and [everybody can write more](docs/apps/README.md). The microSD card slides out on the right side. Eight spare holes (J3) bring out 3.3 V, ground, I2C and GPIO 5, 6, 12, 13. (I2C is off; turn it on with `raspi-config`.)

**Try the software without the hardware:** [emulator/README.md](emulator/README.md) runs it on a pretend shuffy. [Download it](https://github.com/CJBrandi/shuffy/releases/latest) for Windows, Mac or Linux.

Realistic pictures from many sides: `outputs/pictures/render_*.png` (the board alone: `render_board*.png`). How they and the collision check are made: [assembly/README.md](assembly/README.md).

How it works and why: [docs/DESIGN.md](docs/DESIGN.md). Circuit: [outputs/shuffy_schematic.pdf](outputs/shuffy_schematic.pdf).

The website is in [website/](website/).

## License

MIT, see [LICENSE](LICENSE): build it, change it, sell it. The 3D part models in `assembly/models/` belong to others, see [THIRD_PARTY.md](THIRD_PARTY.md).

Built one, or found a mistake? Please [open an issue](https://github.com/CJBrandi/shuffy/issues).
