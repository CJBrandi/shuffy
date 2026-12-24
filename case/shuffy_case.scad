// shuffy_case.scad: 3D-printed case, sideways handheld. Units mm. World frame as in docs/DESIGN.md:
// seen from the front, X right, Y up, Z towards you, Z 0 = Pi underside. Electronics: parts.scad.
//
//   openscad --backend=manifold -D 'part="back"' -o back.stl shuffy_case.scad
// part: back | front | knob | display_spacer | display_rest | battery_plate | bezel | charger_seat   (print positions)
//       asm | exploded                                                               (world frame)

include <parts.scad>
fault = "";                          // only for the self-test in checks/run_checks.py

// ---------------- sizes ----------------
in_x0 = -0.5;  in_x1 = 95.5;         // cavity: board + 0.5
in_y0 = -0.5;  in_y1 = 55.5;
wall  = 2.0;
out_x0 = in_x0 - wall;  out_x1 = in_x1 + wall + (fault == "long_case" ? 0.4 : 0);     // 100.0
out_y0 = in_y0 - wall;  out_y1 = in_y1 + wall;                                       // 60.0
r_out = 6;  r_in = 2.3;              // vertical corners
z_back   = -13.5;                    // outer back face
z_floor  = -12.0;                     // inside of the floor, battery lies on it
z_split  = 8.0;                      // parting line = jack centre
z_ceil   = fault == "lid_low" ? 14.5 : 15.5;     // inside of the front plate
z_front  = 17.3;                     // outer front face           total thickness 30.8
ch_back  = 1.2;  ch_front = 1.0;     // edge chamfers
// lip on the front, in a rebate in the back wall
lip_in = -0.1; lip_out = 0.7; reb_out = 0.8; lip_z0 = 6.2; reb_z0 = 6.0;
// openings
jack_y = 48; jack_z = 8.0; jack_hole = 6.6; jack_recess = 11; jack_floor_x = -1.7;
usbc_x = 19.425 + (fault == "usb_shift" ? 2.5 : 0); usbc_z = -1.8; usbc_w = 13; usbc_h = 7.5;
usb_x = [41.0, 53.6]; usb_w = 11.4; usb_z0 = -1.0;      // the Pi's own sockets, both closed
led = [26.6, 36.9, 39.6];             // charger lights (red = charging, green = full): one slot in the back over both
hdmi_x = 82.6; hdmi_w = 14.5; hdmi_z0 = -1.2; pocket_d = 0.75;
card_y = 38.1; card_w = 15; card_z0 = 0.0; card_top = 4.5;
// no screws: the Pi sits between posts, a pin goes into each of its two free corner holes
pi_pts = [[33.5, 51.5], [91.5, 51.5]];
pi_pin_d = fault == "thick_pin" ? 2.7 : 2.3;
// six snap catches: [side, place along it]. Sides: 0 left, 1 right, 2 top, 3 bottom
hooks = [[0, 8], [0, 37.5], [1, 8.4], [2, 31.2], [2, 63.6], [3, 64]]; hook_w = 8;
hook_y = [8, 37.5];
// display window: picture 3.3..32.7 x 8.8..23.5 plus 0.5
win = [2.8, 8.3, 33.2, 24.0];
bez = [0.3, 4.3, 35.7, 28.1];  bez_d = 0.6;
// board supports [x, y, d]
back_posts  = [[3.2, 38.5, 4.5], [5.5, 28.05, 4.0], [5.5, 11.0, 4.5], [7, 50.5, 3.4], [24.5, 8.3, 3.5], [42, 5.6, 3.5], [71.5, 5, 3.5], [91.8, 3.0, 4.5]];
front_posts = [[3.5, 38.5, 4.0], [67, 2.6, 3.0], [92.5, 28, 3.5], [91.8, 3.0, 4.0]];
// battery pocket
pk = [30.6, 8.2, 94.1, 47.8];        // biggest cell + 0.25 in X, + 0.3 in Y
pk_wall = 1.4;
plate_z0 = fault == "plate_high" ? -2.15 : -2.75;
plate_t = 0.8;

// ---------------- helpers ----------------
module rbox2(x0, y0, x1, y1, r) translate([x0 + r, y0 + r]) offset(r = r) square([x1 - x0 - 2 * r, y1 - y0 - 2 * r]);
module rbox(x0, y0, z0, x1, y1, z1, r = 1) translate([0, 0, z0]) linear_extrude(z1 - z0) rbox2(x0, y0, x1, y1, r);
module box(x0, y0, z0, x1, y1, z1) translate([x0, y0, z0]) cube([x1 - x0, y1 - y0, z1 - z0]);
module outer2() rbox2(out_x0, out_y0, out_x1, out_y1, r_out);
module inner2() rbox2(in_x0, in_y0, in_x1, in_y1, r_in);
module slab(z0, z1, cb, ct) hull() {
    translate([0, 0, z0]) linear_extrude(0.01) offset(delta = -cb - 0.001) outer2();
    translate([0, 0, z0 + cb]) linear_extrude(0.01) outer2();
    translate([0, 0, z1 - ct - 0.01]) linear_extrude(0.01) outer2();
    translate([0, 0, z1 - 0.01]) linear_extrude(0.01) offset(delta = -ct - 0.001) outer2();
}
// rounded opening through a wall that faces X (profile in Y, Z) or Y (profile in X, Z)
module hole_x(x0, x1, y0, y1, z0, z1, r = 1.5)
    translate([x0, 0, 0]) rotate([90, 0, 90]) linear_extrude(x1 - x0) rbox2(y0, z0, y1, z1, r);
module hole_y(y0, y1, x0, x1, z0, z1, r = 1.5)
    translate([0, y1, 0]) rotate([90, 0, 0]) linear_extrude(y1 - y0) rbox2(x0, z0, x1, z1, r);
// straight parts of a ring (no rebate and no lip in the corners: the wall would get too thin there)
module sides_only() {
    box(in_x0 + 4, in_y0 - 3, -20, in_x1 - 4, in_y1 + 3, 30);
    box(in_x0 - 3, in_y0 + 4, -20, in_x1 + 3, in_y1 - 4, 30);
}

// puts something drawn at the left wall (X = depth, Y = place along it) onto the wall of hook h
module at_hook(h) {
    a = h[1];
    if (h[0] == 0) translate([0, a, 0]) children();
    if (h[0] == 1) translate([95, a, 0]) mirror([1, 0, 0]) children();
    if (h[0] == 2) multmatrix([[0, 1, 0, a], [-1, 0, 0, 55], [0, 0, 1, 0]]) children();
    if (h[0] == 3) multmatrix([[0, 1, 0, a], [1, 0, 0, 0], [0, 0, 1, 0]]) children();
}
// cuts shared by both halves
module port_cuts() {
    // headphone jack: hole and outside recess, half in each part
    xcyl(out_x0 - 1, in_x0 + 0.2, jack_y, jack_z, jack_hole);
    xcyl(out_x0 - 1, jack_floor_x, jack_y, jack_z, jack_recess);
    // microSD: finger scoop round the slot
    hole_x(out_x1 - 1.2, out_x1 + 1, card_y - 8.5, card_y + 8.5, -2.5, 6.5, 3);
}

// ---------------- BACK: floor + walls ----------------
module back_world() {
    if (fault == "no_jack_slot") box(out_x0, jack_y - 4, 6.8, in_x0, jack_y + 4, z_split);   // bridge over the slot
    difference() {
        union() {
            difference() {
                slab(z_back, z_split, ch_back, 0);
                translate([0, 0, z_floor]) linear_extrude(30) inner2();
                if (fault == "thin_wall") box(20, in_y0 - 1.0, -4, 60, in_y0 + 0.1, 30);
                // rebate for the lip
                intersection() {
                    translate([0, 0, reb_z0]) linear_extrude(5) difference() {
                        offset(delta = reb_out) inner2();
                        offset(delta = -1) inner2();
                    }
                    sides_only();
                }
            }
            back_inside();
        }
        port_cuts();
        // jack nose slot is the lower half of the hole (open upwards)
        // the Pi's sockets are all closed; each gets a pocket on the inside, because they reach past the inner wall face
        for (x = usb_x) hole_y(in_y1 - 0.2, in_y1 + pocket_d, x - 4.5, x + 4.5, usb_z0, z_split + 2, 0.4);
        hole_y(in_y1 - 0.2, in_y1 + pocket_d, hdmi_x - hdmi_w / 2, hdmi_x + hdmi_w / 2, hdmi_z0, z_split + 2, 0.4);
        // microSD slot
        hole_x(in_x1 - 0.2, out_x1 + 1, card_y - card_w / 2, card_y + card_w / 2, card_z0, z_split + 2, 1);
        // USB-C for charging, the only opening on the top edge, with a shallow outside counterbore for fat plugs
        hole_y(in_y1 - 0.2, out_y1 + 1, usbc_x - usbc_w / 2, usbc_x + usbc_w / 2, usbc_z - usbc_h / 2, usbc_z + usbc_h / 2, 1);
        hull() for (y = [led[1], led[2]]) translate([led[0], y, z_back - 0.01]) cylinder(d1 = 2.2, d2 = 4.0, h = z_floor - z_back + 0.02);
        hole_y(out_y1 - 0.8, out_y1 + 1, usbc_x - usbc_w / 2 - 1.2, usbc_x + usbc_w / 2 + 1.2,
               usbc_z - usbc_h / 2 - 1.0, usbc_z + usbc_h / 2 + 1.0, 3);
        // snap catches: a slot for each tongue and a window for its barb
        for (h = hooks) at_hook(h) {
            box(-1.5, -hook_w / 2 - 0.3, 5.6, in_x0 + 0.1, hook_w / 2 + 0.3, z_split + 1);
            box(out_x0 - 1, -hook_w / 2 - 0.3, 5.6, -1.49, hook_w / 2 + 0.3, 7.0);
        }
    }
}
module back_inside() {
    // the Pi stands on these, a pin in its corner hole
    for (p = pi_pts) translate([p[0], p[1], z_floor - 0.1]) {
        cylinder(d = 6.4, h = -0.3 - z_floor + 0.1);
        cylinder(d = pi_pin_d, h = 1.3 - z_floor + 0.1);
    }
    // charger: a shelf behind its two free corners and a stop below its edge, against the push of the USB plug
    for (x = [[10.1, 13.9], [24.9, 28.7]]) {
        box(x[0], 28.4, z_floor - 0.1, x[1], 33.0, -0.4);
        box(x[0], 28.4, z_floor - 0.1, x[1], 31.0, 1.0);
    }
    // board supports, kept out of the battery pocket
    difference() {
        for (i = [0 : len(back_posts) - 1]) let(p = back_posts[i])
            translate([p[0], p[1], z_floor - 0.1]) {
                cylinder(d = p[2], h = board_z0 - z_floor + 0.1 + (fault == "boss_tall" && i == 4 ? 0.4 : 0));
                cylinder(d1 = p[2] + 2, d2 = p[2], h = 1.7);
            }
        box(pk[0], pk[1], z_floor, pk[2], pk[3], -2.75);
    }
    battery_walls();
}
// low walls round the cell; the battery plate rests on the inner step
module battery_walls() {
    difference() {
        box(pk[0] - pk_wall, pk[1] - pk_wall, z_floor - 0.1, pk[2] + pk_wall, pk[3] + pk_wall, -2.0);
        box(pk[0], pk[1], z_floor - 1, pk[2], pk[3], 0);
        box(pk[0] - 0.7, pk[1] - 0.7, -2.75, pk[2] + 0.7, pk[3] + 0.7, 0);        // step for the plate
        box(pk[0] - 3, pk[1] - 3, z_floor, pk[0] + 0.1, pk[1] + 9.1, 0);                  // battery wires leave here
        box(45, pk[1] - 3, z_floor, 78, pk[1] + 0.1, 0);                          // saves plastic, finger access
        box(45, pk[3] - 0.1, z_floor, 78, pk[3] + 3, 0);
    }
}

// ---------------- FRONT: lid ----------------
module front_world(barbs = true, flex = 0) {
    difference() {
        union() {
            difference() {
                slab(z_split, z_front, 0, ch_front);
                translate([0, 0, 0]) linear_extrude(z_ceil) inner2();
            }
            // alignment lip
            intersection() {
                translate([0, 0, lip_z0]) linear_extrude(z_split - lip_z0 + 0.01) difference() {
                    offset(delta = lip_out) inner2();
                    offset(delta = lip_in) inner2();
                }
                sides_only();
            }
            // piece that closes the top of the microSD slot
            box(in_x1, card_y - card_w / 2 + 0.2, card_top, out_x1, card_y + card_w / 2 - 0.2, z_split + 0.01);
            // posts on the Pi, hollow at the end for the pins
            for (p = pi_pts) translate([p[0], p[1], 1.6]) cylinder(d = 5.6, h = z_ceil - 1.6 + 0.01);
            // board hold-downs
            for (p = front_posts) translate([p[0], p[1], board_z1]) {
                cylinder(d = p[2], h = z_ceil - board_z1 + 0.01);
                translate([0, 0, z_ceil - board_z1 - 1.5]) cylinder(d1 = p[2], d2 = p[2] + 1.6, h = 1.51);
            }
            // ring round the encoder neck, down to its body
            translate([enc[0], enc[1], enc_body_top + 0.1]) cylinder(d = 11, h = z_ceil - enc_body_top - 0.09);
        }
        port_cuts();
        // gaps in the lip for the ports
        box(usb_x[0] - usb_w / 2 - 0.2, in_y1 - 1, 0, usb_x[1] + usb_w / 2 + 0.2, out_y1 - 1.0, z_split);
        box(hdmi_x - hdmi_w / 2 - 0.2, in_y1 - 1, 0, in_x1 - 3.5, out_y1 - 1.0, z_split);      // no stub of lip left over
        box(in_x1 - 1, card_y - card_w / 2 - 0.2, 0, out_x1 - 0.5, card_y + card_w / 2 + 0.2, card_top);
        box(-3, hook_y[1] + hook_w / 2, 0, in_x0 + 1, in_y1 - 3.5, z_split);                  // no stubs beside the jack
        // free the snap tongues from the wall
        for (h = hooks) at_hook(h) box(-1.7, -hook_w / 2 - 0.6, 0, -0.3, hook_w / 2 + 0.6, z_ceil);
        // display window and bezel recess
        window_cut();
        rbox(bez[0], bez[1], z_front - bez_d, bez[2], bez[3], z_front + 1, 2);
        // encoder neck
        translate([enc[0], enc[1], 0]) cylinder(d = 7.6, h = 40);
        for (p = pi_pts) translate([p[0], p[1], 0]) cylinder(d = pi_pin_d + 0.6, h = 3);
        // vents in the top edge, over the Pi
        for (i = [0 : 3]) hole_y(in_y1 - 0.5, out_y1 + 1, 70.4 + 2.8 * i, 71.8 + 2.8 * i, 9.6, 13.6, 0.6);
        // name
        translate([enc[0], 43, z_front - 0.5]) linear_extrude(1)
            text("shuffy", size = 6.4, font = "Liberation Sans:style=Bold", halign = "center", valign = "center");
    }
    for (h = hooks) at_hook(h) translate([flex, 0, 0]) tongue(0, barbs && fault != "no_barb");
}
// display window; its sides slope outwards so that the picture is not hidden when you look at an angle
win_slope = 1.0;
module window_cut() {
    box(win[0], win[1], 0, win[2], win[3], z_ceil + 0.01);
    hull() {
        box(win[0], win[1], z_ceil, win[2], win[3], z_ceil + 0.01);
        box(win[0] - win_slope, win[1] - win_slope, z_front - bez_d + 0.4, win[2] + win_slope, win[3] + win_slope, z_front + 1);
    }
}
module tongue(y, barb) {
    box(-1.4, y - hook_w / 2, 5.8, -0.35, y + hook_w / 2, z_ceil + 0.05);
    if (barb) hull() {       // flat on top (holds), sloped below (lets it in)
        box(-1.41, y - hook_w / 2, 5.8, -1.3, y + hook_w / 2, 6.9);
        box(-2.0, y - hook_w / 2, 6.45, -1.3, y + hook_w / 2, 6.9);
    }
}

// ---------------- small parts ----------------
module battery_plate_world() {
    difference() {
        box(pk[0] - 0.55, pk[1] - 0.55, plate_z0, pk[2] + 0.55, pk[3] + 0.55, plate_z0 + plate_t);
        for (p = pi_pts) translate([p[0], p[1], plate_z0 - 1]) cylinder(d = 7.2, h = 3);      // room for the Pi posts
    }
    for (p = [[36, 35], [88, 35], [36, 44], [88, 44], [62, 40]])     // rest against the bare underside of the Pi
        translate([p[0], p[1], plate_z0 + plate_t - 0.01]) cylinder(d1 = 4, d2 = 2.5, h = -0.45 - plate_z0 - plate_t + 0.01);
}
module display_spacer_world() {
    difference() {
        box(9.1, 2.05, board_z1, 26.9, 4.55, disp_pcb_z0 - 2.6);
        for (x = disp_pins) translate([x, disp_pin_y, 0]) cylinder(d = 1.4, h = 20);
    }
}
module display_rest_world() {
    for (x = [[1.0, 5.0], [21.5, 25.0]]) box(x[0], 33.4, board_z1, x[1], 35.2, disp_pcb_z0);
    box(4.9, 33.4, 8.2, 21.6, 35.2, disp_pcb_z0);      // bridge
}
module bezel_world() {
    difference() {
        rbox(bez[0] + 0.15, bez[1] + 0.15, z_front - bez_d, bez[2] - 0.15, bez[3] - 0.15, z_front - bez_d + 0.4, 1.85);
        window_cut();
    }
}

// fills the gap between board and charger at two of the charger's corner holes; a peg goes into the board and one into the charger.
// One side is cut flat, so that it prints lying down
module charger_seat_one() intersection() {
    union() {
        translate([0, 0, 1.4]) cylinder(d = 4.4, h = board_z0 - 1.4);
        translate([0, 0, 0]) cylinder(d = 2.2, h = 5.3);
    }
    box(-5, -0.9, -5, 5, 5, 10);
}
module charger_seat_world() for (p = peg_pts) translate([p[0], p[1], 0]) charger_seat_one();

// ---------------- knob ----------------
knob_d = 26; knob_z0 = 18.1; knob_top = 28.9;
module knob_world() {
    difference() {
        union() {
            translate([enc[0], enc[1], knob_z0]) hull() {
                cylinder(d = knob_d - 1.2, h = 0.6);
                translate([0, 0, 0.6]) cylinder(d = knob_d, h = knob_top - knob_z0 - 1.8);
                translate([0, 0, knob_top - knob_z0 - 0.1]) cylinder(d = knob_d - 2.4, h = 0.1);
            }
        }
        translate([enc[0], enc[1], 0]) {
            for (i = [0 : 35]) rotate([0, 0, i * 10]) translate([knob_d / 2 + 0.35, 0, knob_z0 - 1]) cylinder(d = 1.8, h = 20, $fn = 16);
            translate([0, 0, knob_z0 - 1]) cylinder(d = 14.5, h = 20.6 - knob_z0 + 1);    // room round the neck
            translate([0, 0, 20]) intersection() {                                         // D bore
                cylinder(r = 3.13, h = enc_shaft_top + 0.3 - 20);
                translate([-6, -6, 0]) cube([6 + shaft_flat + 0.13, 12, 12]);
            }
            translate([8.5, 0, knob_top - 0.8]) cylinder(d = 3, h = 2);                    // pointer dimple
        }
    }
}

// ---------------- print positions and assembly ----------------
module flip(z) rotate([180, 0, 0]) translate([0, 0, -z]) children();    // face at z goes onto the bed
if (part == "back") translate([0, 0, -z_back]) back_world();
if (part == "front") flip(z_front) front_world();
if (part == "knob") flip(knob_top) knob_world();
if (part == "display_spacer") translate([0, 0, -board_z1]) display_spacer_world();
if (part == "display_rest") flip(disp_pcb_z0) display_rest_world();
if (part == "battery_plate") translate([0, 0, -plate_z0]) battery_plate_world();
if (part == "charger_seat") for (i = [0 : 1]) translate([8 * i, 0, 0.9]) rotate([90, 0, 0]) charger_seat_one();
if (part == "bezel") translate([0, 0, -(z_front - bez_d)]) bezel_world();
if (part == "asm") {
    back_world(); front_world(); knob_world(); display_spacer_world(); display_rest_world();
    battery_plate_world(); bezel_world(); charger_seat_world();
}
