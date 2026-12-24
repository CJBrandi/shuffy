#!/usr/bin/env python3
"""PNG previews into CASE/preview/. Usage: render.py CASE_DIR SCRATCH_DIR OPENSCAD
Every item has its own colour; cut-aways are cut item by item so the cut faces keep that colour."""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

CASE, SCR, OPENSCAD = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
PREV = os.path.join(CASE, 'preview')
os.makedirs(PREV, exist_ok=True)
os.makedirs(SCR, exist_ok=True)

SHELL = '[0.86,0.52,0.20]'
# name: (colour, geometry, lift in the exploded view)
ITEMS = {
    'back':    (SHELL, 'back_world();', 0),
    'battery': ('"SlateGray"', 'battery();', 26),
    'plate':   ('[0.95,0.8,0.55]', 'battery_plate_world();', 36),
    'pi':      ('"ForestGreen"', 'pi_zero();', 56),
    'header':  ('"Goldenrod"', 'header_pins();', 56),
    'charger': ('"RoyalBlue"', 'power_board();', 64),
    'board':   ('"Purple"', 'board();', 70),
    'leads':   ('"Silver"', 'leads();', 70),
    'mods':    ('"DarkCyan"', 'dac();', 70),
    'small':   ('"Peru"', 'small_parts();', 70),
    'jack':    ('[0.15,0.15,0.15]', 'jack();', 70),
    'encoder': ('"LightSteelBlue"', 'encoder();', 70),
    'holders': ('"DeepPink"', 'display_spacer_world(); display_rest_world(); charger_seat_world();', 82),
    'display': ('"Teal"', 'display();', 94),
    'glass':   ('[0.05,0.1,0.25]', 'translate([3.3,8.8,14.8]) cube([29.4,14.7,0.05]);', 94),
    'front':   (SHELL, 'front_world();', 122),
    'bezel':   ('[0.08,0.08,0.08]', 'bezel_world();', 134),
    'knob':    ('[0.12,0.12,0.12]', 'knob_world();', 152),
}
ALL = list(ITEMS)
CLOSED = ALL
NOSCREW = ALL


def scene(names, lift=False, cut=None):
    out = []
    for n in names:
        col, geo, dz = ITEMS[n]
        if cut and n == 'front':
            col = '[0.97,0.78,0.45]'        # a lighter lid, to tell the halves apart in a cut
        body = 'union(){ %s }' % geo
        if cut:
            body = 'difference(){ %s %s }' % (body, cut)
        out.append('translate([0,0,%d]) color(%s) %s' % (dz if lift else 0, col, body))
    return '\n'.join(out)


def cut(x0=-50, y0=-50, z0=-50, x1=200, y1=100, z1=200):
    return 'translate([%g,%g,%g]) cube([%g,%g,%g]);' % (x0, y0, z0, x1 - x0, y1 - y0, z1 - z0)


# name: (scene, camera rotation, centre, distance, image size)
C = '47.5,27.5,4'
views = {
    '1_front':          (scene(CLOSED), '0,0,0', C, 250, '1500,960'),
    '2_front_angle':    (scene(CLOSED), '40,0,-22', C, 280, '1500,1050'),
    '3_top_edge':       (scene(NOSCREW), '90,0,180', C, 190, '1600,640'),
    '4_left_side':      (scene(NOSCREW), '90,0,270', C, 135, '1200,720'),
    '5_right_side':     (scene(NOSCREW), '90,0,90', C, 135, '1200,720'),
    '6_back':           (scene(CLOSED), '0,180,0', C, 250, '1500,960'),
    '7_exploded':       (scene(ALL, lift=True), '72,0,-32', '47.5,27.5,72', 620, '1200,1500'),
    '8_back_inside':    (scene(['back']), '32,0,-25', C, 270, '1500,1050'),
    '9_back_with_battery': (scene(['back', 'battery']), '0,0,0', C, 250, '1500,960'),
    '10_stack_in_back': (scene(['back', 'battery', 'plate', 'pi', 'header', 'charger', 'board', 'leads', 'mods', 'small', 'jack',
                                'encoder', 'holders', 'display', 'glass']), '0,0,0', C, 250, '1500,960'),
    '11_front_inside':  (scene(['front']), '215,0,20', C, 270, '1500,1050'),
    '12_cut_pi_posts_Y515': (scene(ALL, cut=cut(y1=51.5)), '90,0,0', C, 250, '1600,620'),
    '13_cut_left_end_Y375': (scene(NOSCREW, cut=cut(y1=37.5)), '90,0,0', '12,27,4', 100, '1200,900'),
    '14_cut_jack_Y48':  (scene(NOSCREW, cut=cut(y1=48)), '90,0,0', '14,27,6', 110, '1200,900'),
    '15_cut_knob_Y185': (scene(ALL, cut=cut(y1=18.5)), '90,0,0', C, 250, '1600,620'),
}


def render(item):
    name, (body, rot, centre, dist, size) = item
    scad = os.path.join(SCR, 'view_' + name + '.scad')
    png = os.path.join(PREV, name + '.png')
    if os.path.exists(png):
        os.remove(png)
    with open(scad, 'w') as f:
        f.write('part = "";\ninclude <%s/shuffy_case.scad>\n%s\n' % (CASE, body))
    r = subprocess.run([OPENSCAD, '--backend=manifold', '--render', '--camera=%s,%s,%d' % (centre, rot, dist),
                        '--projection=ortho', '--imgsize=' + size, '--colorscheme=Tomorrow', '-o', png, scad],
                       capture_output=True, text=True, timeout=100)
    return name, os.path.exists(png) and os.path.getsize(png) > 0, r.stderr


rc = 0
for name, ok, err in ThreadPoolExecutor(4).map(render, views.items()):
    print('%-24s %s' % (name, 'OK' if ok else 'FAIL'))
    if not ok:
        print(err[-600:])
        rc = 1
sys.exit(rc)
