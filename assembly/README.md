# Real-part assembly: collision check and pictures

    CQ_PY=/path/to/python ./check.sh -v      # place all models on the board, test everything against everything, list the gaps
    $CQ_PY test_fit.py                       # plants 10 mistakes and expects each one to be found
    CQ_PY=/path/to/python ./render/all.sh    # the pictures in outputs/pictures/render_*.png (Blender)

**Two models are not in this repository**, because their makers give no license to pass them on. Download them from the links below and save them as `models/pi_zero_2w.step` and `models/oled_1.3in.step` before the first run.

The python needs `cadquery trimesh manifold3d python-fcl scipy networkx pillow`. The first run converts the models (about a minute and a half), after that a check takes seconds.

## Where the models come from
| Part | Model | From |
|---|---|---|
| DAC, charger, boost board | the maker's own | [Adafruit_CAD_Parts](https://github.com/adafruit/Adafruit_CAD_Parts) (MIT): 6250, 4410, 4654. Copper and printing from Adafruit's board files |
| Raspberry Pi Zero 2 W | detailed, but made by a hobbyist: there is no official one. Outline, holes and sockets agree with the [official drawing](https://pip.raspberrypi.com/categories/584-raspberry-pi-zero-2-w) | [AndrewK0val/CAD-Models](https://github.com/AndrewK0val/CAD-Models) |
| Display | Pololu's own model of a 7-pin 1.3 inch SH1106 board, 35.4 x 33.5 mm. A shop gives 35.5 x 33.5 for the Inland KS0056. **The back of yours may look different** | [Pololu 3760](https://www.pololu.com/product/3760/resources) |
| Encoder | hobbyist model of the Bourns PEC11R; shaft and thread redrawn from the [datasheet](https://www.bourns.com/docs/product-datasheets/pec11r.pdf) | [Daxxn/KiCAD-Component-Library](https://github.com/Daxxn/KiCAD-Component-Library) |
| Headphone jack, amplifier chip, capacitors, diodes, resistors, pin strips | KiCad's library | KiCad 10 |
| Battery | drawn here as a box of the biggest size [a shop gives](https://www.tinytronics.nl/en/power/batteries/li-po/pkcell-li-po-battery-3.7v-2000mah-jst-ph-lp803860), 63 x 39 x 8.3 | PKCELL LP803860 |

Eight solids are left open in the makers' files (USB shells mostly). The check uses their shrink-wrapped shape, which can only be bigger.
Not checked with real models: the battery wires, plugs and the SD card's path (simple shapes in `case/checks`), and how much solder you use.
