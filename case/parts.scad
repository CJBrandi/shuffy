// parts.scad: the electronics as simple solids in the WORLD frame (mm).
// Seen from the front: X right, Y up, Z towards the front, Z 0 = Pi underside. See docs/DESIGN.md.
// Positions: docs/DESIGN.md "Geometry"; lead positions: hardware/shuffy.kicad_pcb (X = px - 60, Y = 140 - py).
// g  = growth in mm (clearance checks use 0.2).
// gz = growth in Z of the faces that sit on a support by design (bare Pi PCB, board, display board).
//      The checks pass gz = 0 so that touching is not counted as a collision.

$fn = 48;

pi_holes   = [[33.5, 51.5], [91.5, 51.5], [33.5, 28.5], [91.5, 28.5]];
peg_pts    = [[26.41, 51.55], [26.41, 33.77]];      // charger seats
enc        = [80.5, 18.5];
disp_pins  = [for (i = [0 : 6]) 25.62 - 2.54 * i];
disp_pin_y = 3.3;       // the display sits upside down, pins at the bottom: the charger covers the other end from behind
// cell LP803860 (2000 mAh): 60 x 38 x 8.0; modelled at the biggest finished size, 63 x 39 x 8.3
bat_x0 = 30.85; bat_x1 = 93.85; bat_y0 = 8.5; bat_y1 = 47.5; bat_t = 8.3;

board_z0 = 3.9;
board_z1 = 5.5;
disp_pcb_z0 = 12.1;     // 5.5 + 4.0 spacer + 2.54 pin strip; leaves room for the parts on the back of the display
glass_top = 14.8;
enc_body_top = 12.5;
enc_neck_top = 17.0;    // Bourns PEC11R-4215F-S0024: body 6.5 (copies up to 7), then shaft 15 counted FROM THE TOP OF THE BODY, 5 of it thread
enc_shaft_top = 27.0;
enc_flat_z = 20.0;      // the flat starts here
shaft_flat = 1.5;

module gbox(a, b, g = 0) {
    translate([a[0] - g, a[1] - g, a[2] - g])
        cube([b[0] - a[0] + 2 * g, b[1] - a[1] + 2 * g, b[2] - a[2] + 2 * g]);
}
// box grown by g in XY and gz in Z
module sbox(a, b, g, gz) {
    translate([a[0] - g, a[1] - g, a[2] - gz])
        cube([b[0] - a[0] + 2 * g, b[1] - a[1] + 2 * g, b[2] - a[2] + 2 * gz]);
}
module xcyl(x0, x1, y, z, d) translate([x0, y, z]) rotate([0, 90, 0]) cylinder(d = d, h = x1 - x0);

// ---------------- Raspberry Pi Zero 2 W (component side to the front, USB edge up) ----------------
module pi_zero(g = 0, gz = undef, card = true) {
    z = is_undef(gz) ? g : gz;
    difference() {
        translate([0, 0, -z]) linear_extrude(1.4 + 2 * z) offset(r = 3 + g) translate([33, 28]) square([59, 24]);   // corners r 3 (Pi drawing)
        for (h = pi_holes) translate([h[0], h[1], -2]) cylinder(d = 2.75 + 2 * g, h = 6);
    }
    gbox([37.1, 25.9, 1.4], [87.9, 31.1, 3.9], g);              // 2x20 header plastic
    for (x = [41.0, 53.6]) gbox([x - 4, 50, 1.4], [x + 4, 56, 4.6], g);   // micro-USB power, data
    gbox([77.0, 47.5, 1.4], [88.2, 55.5, 4.7], g);              // mini HDMI
    gbox([83.0, 32.1, 1.4], [95.0, 44.1, 2.9], g);              // microSD socket
    if (card) gbox([94.0, 32.6, 1.4], [97.0, 43.6, 2.6], g);    // card, sticks out to X 97
}

module header_pins(g = 0) {
    for (n = [0 : 19]) for (y = [27.23, 29.77]) {
        x = 86.63 - 2.54 * n;
        translate([x, y, 1.4]) cylinder(d = 0.64 + 2 * g, h = 9.9 - 1.4 + g);
        translate([x, y, board_z1]) cylinder(h = 1.5, d1 = 1.6 + 2 * g, d2 = 0.6 + g);
    }
    header_tails(g);
}
// the short ends stick out BEHIND the Pi, sharp, to Z -1.6
module header_tails(g = 0) {
    for (n = [0 : 19]) for (y = [27.23, 29.77])
        translate([86.63 - 2.54 * n, y, -1.6 - g]) cylinder(h = 1.6 + g, d1 = 0.64 + 2 * g, d2 = 1.6 + 2 * g);
}

// ---------------- shuffy board ----------------
module board_2d() {
    difference() {
        union() {   // L shape, outer corners r 2, inner corner r 1.5
            translate([2, 2]) offset(r = 2) square([91, 28.1]);
            translate([2, 2]) offset(r = 2) square([25, 51]);
            translate([27, 30.1]) square([3.5, 2]);
            difference() {
                translate([29, 32.1]) square([1.5, 1.5]);
                translate([30.5, 33.6]) circle(r = 1.5);
            }
        }
        translate([-1, 45.5]) square([2.2, 5]);     // notch for the jack nose
        for (p = peg_pts) translate(p) circle(d = 2.6);
    }
}
module board(g = 0, gz = undef) {
    z = is_undef(gz) ? g : gz;
    translate([0, 0, board_z0 - z]) linear_extrude(board_z1 - board_z0 + 2 * z) offset(r = g) board_2d();
}

// ---------------- leads and solder, [x, y, radius] ----------------
// soldered on the BACK (parts fitted from the front): 1.7 deep, Z 2.2..3.9
back_pads = [
    for (i = [0 : 6]) [10.38 + 2.54 * i, 3.3, 1.5],                                          // DS1
    [75.19, 9.2, 1.5], [82.81, 9.2, 1.5], [75.19, 5.7, 1.5], [82.81, 5.7, 1.5],              // D2, D3
    [75.19, 2.2, 1.5], [82.81, 2.2, 1.5],                                                    // R1
    [90.9, 14.19, 1.5], [90.9, 21.81, 1.5], [93.5, 14.19, 1.5], [93.5, 21.81, 1.5],          // R2, R3
    [4.5, 53, 1.5], [2, 53, 1.5], [9.5, 48, 1.5], [4.5, 43, 1.5], [2, 43, 1.5],              // J2 pegs
    [9.5, 53, 1.5], [4.5, 48, 1.5], [9.5, 43, 1.5],                                          // J2 pins
    [73, 21, 1.5], [73, 16, 1.5], [73, 18.5, 1.5], [87.5, 16, 1.5], [87.5, 21, 1.5],         // SW1
    [80.5, 24.4, 2.45], [80.5, 12.6, 2.45],                                                    // SW1 lugs
    for (i = [0 : 7]) [65.33 - 2.54 * i, 22.98, 1.5],                                        // U1 upper row
    for (i = [0 : 5]) [62.79 - 2.54 * i, 7.74, 1.5],                                         // U1 lower row
    for (i = [0 : 3]) [11.79 + 2.54 * i, 24.69, 1.5], for (i = [0 : 3]) [11.79 + 2.54 * i, 32.31, 1.5],      // U4
    [1.69, 29.4, 1.5], [9.31, 29.4, 1.5], [1.69, 26.7, 1.5], [9.31, 26.7, 1.5], [1.69, 24.0, 1.5], [9.31, 24.0, 1.5],      // R9 R8 R10
    [1.69, 21.3, 1.5], [9.31, 21.3, 1.5], [1.69, 18.6, 1.5], [9.31, 18.6, 1.5], [1.69, 15.9, 1.5], [9.31, 15.9, 1.5],      // R11 R6 R7
    [31.5, 15.19, 1.5], [31.5, 22.81, 1.5], [34.1, 15.19, 1.5], [34.1, 22.81, 1.5],          // R4 R5
    [37.3, 9.0, 1.5], [37.3, 14.0, 1.5], [37.3, 17.0, 1.5], [37.3, 22.0, 1.5], [22.3, 26.0, 1.5], [22.3, 31.0, 1.5],      // C1 C2 C7
    [15.75, 39.5, 1.5], [18.25, 39.5, 1.5], [15.75, 46.6, 1.5], [18.25, 46.6, 1.5],          // C3 C4
    [22.75, 39.5, 1.5], [25.25, 39.5, 1.5], [22.75, 46.6, 1.5], [25.25, 46.6, 1.5]];         // C5 C6
// soldered on the FRONT (U2 charger, U3 boost): Z 5.5..7.2
front_pads = [
    [12.44, 37.58, 1.5], [12.44, 40.12, 1.5],
    [26.16, 13.975, 1.5], [26.16, 16.515, 1.5], [26.16, 19.055, 1.5], [26.16, 21.595, 1.5]];
// battery wires, soldered on both sides: [x, y, half width, half height]
batt_pads = [[30.0, 3.5, 2.3, 3.0], [36.0, 3.5, 2.3, 3.0]];

module leads(g = 0) {
    for (p = back_pads) translate([p[0], p[1], board_z0 - 1.7 - g]) cylinder(r = p[2] + g, h = 1.7 + g);
    for (p = front_pads) translate([p[0], p[1], board_z1]) cylinder(r = p[2] + g, h = 1.7 + g);
    for (p = batt_pads, z = [board_z0 - 1.7 - g, board_z1])
        translate([p[0] - p[2] - g, p[1] - p[3] - g, z]) cube([2 * (p[2] + g), 2 * (p[3] + g), 1.7 + g]);
}

// ---------------- modules in front of the board (2.5 header plastic, PCB Z 8.0..9.6) ----------------
module jack(g = 0) {          // J2, nose to the left
    gbox([0, 42, board_z1], [12.2, 54, 10.5], g);
    xcyl(-1.8 - g, 1.2 + g, 48, 8.0, 6 + 2 * g);
}
module dac(g = 0) {           // U1, its unused jack points left
    gbox([41.2, 5.2, board_z1], [71.68, 25.52, 9.6], g);
    gbox([39.0, 12.0, 9.6], [41.2, 18.7, 14.8], g);
    gbox([41.2, 11.6, 9.6], [54.0, 19.2, 14.8], g);
    gbox([44.0, 7.0, 9.6], [71.0, 24.0, 11.4], g);
}
module small_parts(g = 0) {
    gbox([29.8, 26.3, board_z1], [34.6, 31.5, 6.2], g);    // JP1, JP2
    gbox([74, 1, board_z1], [84, 10.3, 7.9], g);           // D2 D3 R1
    gbox([89.6, 13.2, board_z1], [94.8, 22.8, 7.9], g);    // R2 R3
    gbox([0.9, 14.6, board_z1], [10.1, 30.7, 7.9], g);     // R6..R11
    gbox([30.2, 14.4, board_z1], [35.4, 23.6, 7.9], g);    // R4 R5
    gbox([10.7, 24.2, board_z1], [20.5, 32.8, 10.3], g);   // U4 amplifier
    gbox([21.0, 25.0, board_z1], [29.5, 32.0, 8.7], g);    // C7, bent flat to the right
    for (y = [11.5, 19.5]) gbox([36.05, y - 3.2, board_z1], [38.55, y + 3.2, 14.5], g);           // C1 C2 upright
    for (x = [17, 24], y = [39.5, 46.6]) translate([x, y, board_z1]) cylinder(d = 6.3 + 2 * g, h = 7.5 + g);      // C3..C6
}
// ---------------- BEHIND the board, component side backwards ----------------
module charger(g = 0) {       // U2, Adafruit 4410, USB-C up
    gbox([11.17, 36.31, 1.4], [13.71, 41.39, board_z0], g);     // header plastic, two pins only
    gbox([9.9, 31.23, -0.2], [28.95, 54.09, 1.4], g);          // PCB
    gbox([14.95, 47.3, -3.4], [23.9, 55.2, -0.2], g);          // USB-C receptacle
    gbox([15.0, 29.9, -6.0], [23.9, 47.3, -0.2], g);            // battery socket (unused), chips, conservative
}
module boost(g = 0) {         // U3, Adafruit 4654
    gbox([24.89, 12.7, 1.4], [27.43, 22.87, board_z0], g);      // header plastic
    gbox([10.92, 12.07, -0.2], [28.7, 23.5, 1.4], g);           // PCB
    gbox([14.0, 12.3, -4.8], [25.0, 23.3, -0.2], g);            // coil and chips
}
module power_board(g = 0) { charger(g); boost(g); }

// ---------------- DS1 OLED: pin strip on a 4.0 printed spacer ----------------
module display(g = 0, gz = undef) {
    z = is_undef(gz) ? g : gz;
    sbox([0.3, 1.8, disp_pcb_z0], [35.7, 35.3, disp_pcb_z0 + 1.2], g, z);
    gbox([0.7, 6.8, disp_pcb_z0 + 1.2], [35.3, 29.8, glass_top], g);
    sbox([9.1, 2.05, disp_pcb_z0 - 2.6], [26.9, 4.55, disp_pcb_z0], g, z);
    for (x = disp_pins) {
        translate([x, disp_pin_y, board_z0 - 1.4]) cylinder(d = 0.64 + 2 * g, h = disp_pcb_z0 - board_z0 + 1.4);
        translate([x, disp_pin_y, disp_pcb_z0 + 1.2]) cylinder(d1 = 1.8 + 2 * g, d2 = 0.6, h = 1.3);   // solder on its face
    }
}

// ---------------- SW1 encoder ----------------
module encoder(g = 0, gz = undef) {
    z = is_undef(gz) ? g : gz;
    sbox([73, 11.7, board_z1], [88.5, 25.3, enc_body_top], g, z);
    translate([enc[0], enc[1], enc_body_top]) cylinder(d = 7 + 2 * g, h = enc_neck_top - enc_body_top);
    translate([enc[0], enc[1], enc_neck_top]) difference() {
        cylinder(r = 3 + g, h = enc_shaft_top - enc_neck_top);
        translate([shaft_flat + g, -5, -1]) cube([5, 10, 12]);
    }
}

// ---------------- battery; gtop = swelling room ----------------
module battery(z0 = -12.0, g = 0, gtop = 0) {
    translate([bat_x0 - g, bat_y0 - g, z0]) cube([bat_x1 - bat_x0 + 2 * g, bat_y1 - bat_y0 + 2 * g, bat_t + gtop]);
}

// everything on and around the board (not the battery)
module electronics(g = 0, gz = undef, card = true) {
    z = is_undef(gz) ? g : gz;
    pi_zero(g, z, card);
    header_pins(g);
    board(g, z);
    leads(g);
    jack(g);
    dac(g);
    small_parts(g);
    power_board(g);
    display(g, z);
    encoder(g, z);
}
