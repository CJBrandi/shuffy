# shuffy case

A sideways handheld: screen left, knob right, one USB-C port on the top edge, headphone jack on the left.
Closed case **100.0 x 60.0 x 30.8 mm**; the knob stands another 11.6 mm above the front.

**Nothing here has been printed or fitted.** Everything below is checked only by computer, against simple
box models of the electronics built from `docs/DESIGN.md`. See "Not tested".

## What to print

| File in `stl/` | What it is | How it lies on the bed (as exported) |
|---|---|---|
| `back.stl` | floor and lower walls, battery pocket, board supports | back face down |
| `front.stl` | lid with window and six snap catches | front face down |
| `knob.stl` | knob for a 6 mm D shaft | top face down |
| `battery_plate.stl` | shield between the battery and the sharp Pi header ends | flat side down |
| `display_spacer.stl` | 4 mm block under the display's 7 pins | flat |
| `display_rest.stl` | small bridge that carries the display's upper end | top down, legs up |
| `charger_seat.stl` | two small pegged feet that keep the charger level and at the right height | lying down |
| `bezel.stl` | optional: thin black frame for the display recess | flat |

**Settings (suggested, untried):** PETG (PLA works but the catches are more likely to snap, and it softens
in a hot car). 0.4 nozzle, 0.2 layers, 3 perimeters, 30 % infill, no supports. Print `bezel` in black
(2 layers). Without it, colour the recess with a black marker.
The display recess and the lettering print on the bed face, so the first layers bridge them; expect that
surface to look a little rough.

## Also needed

No screws. The two halves click together.

- Thin double-sided tape for `display_rest` and the bezel.
- Battery: a protected LP803860 cell, 2000 mAh (at most 63 x 39 x 8.3 mm).
- Encoder with a **15 mm** shaft. With a 20 mm shaft the knob stands about 5 mm too high.

## Assembly

Solder the electronics first (`outputs/BUILD.md`). Trim the leads to 1.7 mm or less.

The two `charger_seat` feet go between the board and the charger **before the charger is soldered**.

1. Put `display_spacer` over the seven display pins and `display_rest` on the board near the upper end
   (a bit of tape under its two legs). Solder the display on top of them. Both pieces must be in place
   before soldering.
2. Solder the battery wires to the board (red to `+`), one wire at a time, so the two can never touch.
3. Lay the battery into the pocket of `back`, holding the board beside it. The wires leave at the left end
   of the pocket. They go on to the two big pads side by side on the bottom edge of the board.
4. Lay `battery_plate` on top of the battery, bumps up. It sits on the step inside the pocket walls.
5. Lower the whole board straight down into `back`. Two pins in the back go into the Pi's two upper corner holes. The jack nose drops into its U slot, the USB and HDMI
   sockets into their notches (all three stay closed to the outside; the only opening on the top edge is the charger's USB-C), the microSD card (it may be fitted) into the right wall slot.
6. Lower `front` straight down over it, encoder shaft through its hole. Press all round the edge until all
   six catches click: two on the left, one on the right, two on the top, one on the bottom.
7. Push the knob on. The encoder's nut and washer are not used: its thread ends inside the front.
8. Stick `bezel` into the recess round the window.

**To open:** pull the knob off. Push the catches in through their small slots with a small flat screwdriver,
one side at a time, and lift the front. Printed catches wear: open it as rarely as you can.

**microSD card:** the slot is on the right side. It is wide enough to leave about 1.5 mm of each side edge
of the card free: grip it there with your nails and pull.

## How it is held together

Six catches on the front, 8 mm wide, reach down inside the wall and hook under a ledge in the back (0.5 mm
overlap). The lip round the edge stops the halves sliding. The Pi and the board are clamped between posts in
both halves. The wall behind each catch is 0.8 mm thick, everywhere else at least 1.2 mm.

## Rebuilding and checking

    ./build.sh                                   # STLs, checks, planted faults, previews; one to ten minutes, depending on how busy the computer is
    TRIMESH_PY=/path/python ./build.sh           # adds a second watertightness test with trimesh

`parts.scad` is the model of the electronics, `shuffy_case.scad` the case, `checks/expected.py` numbers
typed separately from DESIGN.md and compared with both and with the KiCad board's pads.
Last run: 144 checks pass, all 9 planted faults are caught. Pictures are in `preview/`.

## Not tested

- No part has been printed. Fit, clearances (mostly 0.2 to 0.5 mm) and printability are unproven.
- The electronics are boxes here, not real models (`assembly/` repeats the check with real ones). Measure before printing: encoder shaft (D flat 1.5 from the
  axis, neck M7), display board size and height, jack nose, the charger's USB-C, and the height of the four round capacitors (at most 7.5 mm).
- **Whether six printed catches hold it well enough**, and for how long. Knob fit on the shaft, and the knob's push
  travel.
- Whether real cable plugs fit: checked only with plain shapes (USB-C 12.6 x 7.2, 3.5 mm body 10.6).
- Heat. The only vents are four slits in the top edge. The back has none, because the battery is there.
- The display is held by its solder joints, the rest and the spacer; nothing presses on the glass.
