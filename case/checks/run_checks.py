#!/usr/bin/env python3
"""Checks for the shuffy case. Usage: run_checks.py CASE_DIR SCRATCH_DIR OPENSCAD
Writes stl/*.stl, runs every check on the geometry, then plants faults one at a time and requires that the
named checks FAIL (self-test). At most 4 OpenSCAD jobs at once. Exit code 1 on any failure."""
import collections, os, re, struct, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import expected

CASE, SCR, OPENSCAD = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3])
os.makedirs(SCR, exist_ok=True)
os.makedirs(os.path.join(CASE, 'stl'), exist_ok=True)
T0 = time.time()
TOL_VOL = 0.01      # mm^3
PARTS = ['back', 'front', 'knob', 'display_spacer', 'display_rest', 'battery_plate', 'bezel', 'charger_seat']
pool = ThreadPoolExecutor(4)


def read_stl(path):
    data = open(path, 'rb').read()
    if data[:5] == b'solid' and b'facet' in data[:300]:
        v = [tuple(map(float, t)) for t in re.findall(rb'vertex\s+(\S+)\s+(\S+)\s+(\S+)', data)]
        return [v[i:i + 3] for i in range(0, len(v) - 2, 3)]
    out = []
    for i in range(struct.unpack('<I', data[80:84])[0]):
        f = struct.unpack('<12f', data[84 + 50 * i:132 + 50 * i])
        out.append([f[3:6], f[6:9], f[9:12]])
    return out


def volume(tris):
    return sum(a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
               + a[2] * (b[0] * c[1] - b[1] * c[0]) for a, b, c in tris) / 6.0


def bbox(tris):
    pts = [p for t in tris for p in t]
    return ([min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)])


def closed_bodies(tris):
    key = lambda p: tuple(round(x, 4) for x in p)
    edges, parent = collections.Counter(), {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b, c in tris:
        k = key(a), key(b), key(c)
        for e in ((k[0], k[1]), (k[1], k[2]), (k[2], k[0])):
            edges[tuple(sorted(e))] += 1
        parent[find(k[0])] = find(k[1])
        parent[find(k[1])] = find(k[2])
    return sum(1 for n in edges.values() if n != 2), len({find(k) for k in list(parent)})


def openscad(scad, out, defs=()):
    if os.path.exists(out):
        os.remove(out)
    cmd = [OPENSCAD, '--backend=manifold']
    for d in defs:
        cmd += ['-D', d]
    r = subprocess.run(cmd + ['-o', out, scad], capture_output=True, text=True, timeout=300)
    text = r.stdout + r.stderr
    if 'WARNING' in text or 'ERROR' in text:
        raise RuntimeError('openscad: %s\n%s' % (scad, text[-800:]))
    if not os.path.exists(out) and 'empty' not in text.lower():
        raise RuntimeError('openscad failed: %s\n%s' % (scad, text[-800:]))
    return text


# ---- helper solids used by the checks. All numbers typed here, not taken from the case.
MODS = r"""
module bx(x0,y0,z0,x1,y1,z1) translate([x0,y0,z0]) cube([x1-x0,y1-y0,z1-z0]);
module stack(card=true) { electronics(0, 0, card); display_spacer_world(); display_rest_world(); charger_seat_world(); }
module stack_grown() { electronics(0.2, 0); }
module sweep(from, to, step=0.5) for (dz = [from : step : to]) translate([0,0,dz]) children();
// battery wires, 1.8 thick: out of the left end of the cell, to the two pads, up to the board
module wires() for (x = [30.0, 36.0]) {
    hull() { translate([29.4, 15.5, -5.6]) sphere(d=1.8, $fn=16); translate([28.6, 6.6, -5.6]) sphere(d=1.8, $fn=16); }
    hull() { translate([28.6, 6.6, -5.6]) sphere(d=1.8, $fn=16); translate([x, 3.5, -5.6]) sphere(d=1.8, $fn=16); }
    translate([x, 3.5, -5.6]) cylinder(d=1.8, h=9.4, $fn=16);
}
// plug and card envelopes
module plug_usbc()  translate([0,80,0]) rotate([90,0,0]) linear_extrude(80-55.25) translate([14.125,-4.4]) offset(r=1) square([10.6,5.2]);
module plug_jack()  { translate([-25,48,8]) rotate([0,90,0]) cylinder(d=6.3, h=23.2);      // barrel
                      translate([-25,48,8]) rotate([0,90,0]) cylinder(d=10.6, h=23.2); }   // fat plug body, to the recess floor
module card_path()  bx(95.6, 32.6, 1.4, 125, 43.6, 2.6);
"""

CHECKS = []     # (name, [scad bodies], judge(results, bbox) -> (ok, info))


def empty(name, body):
    CHECKS.append((name, [body], lambda r, bb: (abs(volume(r[0])) < TOL_VOL, 'overlap %.3f mm3' % abs(volume(r[0])))))


def overlap(name, body, least=0.5):
    CHECKS.append((name, [body], lambda r, bb: (abs(volume(r[0])) > least, 'overlap %.2f mm3 (must be > %g)' % (abs(volume(r[0])), least))))


def measured(name, bodies, fn):
    CHECKS.append((name, bodies, fn))


PRINTED = ['back_world', 'front_world', 'knob_world', 'display_spacer_world', 'display_rest_world',
           'battery_plate_world', 'bezel_world']      # the charger seats: their own check below

# ---- A. every printed part against every electronics solid grown 0.2
for p in PRINTED:
    if p == 'knob_world':
        empty('knob vs electronics (+0.1; its own bore on the shaft)', 'intersection(){ knob_world(); electronics(0.1); }')
    else:
        # XY growth 0.2; faces that rest on a support (Pi PCB, board, display board, encoder) at contact
        empty('%s vs electronics (+0.2)' % p, 'intersection(){ %s(); stack_grown(); }' % p)
for a, b in [('back_world', 'front_world'), ('back_world', 'battery_plate_world'), ('back_world', 'display_spacer_world'),
             ('back_world', 'display_rest_world'), ('front_world', 'display_spacer_world'), ('front_world', 'display_rest_world'),
             ('front_world', 'battery_plate_world'), ('front_world', 'knob_world'), ('front_world', 'bezel_world'),
             ('display_spacer_world', 'display_rest_world'), ('back_world', 'knob_world'), ('back_world', 'charger_seat_world'), ('front_world', 'charger_seat_world'), ('display_rest_world', 'charger_seat_world')]:
    empty('%s vs %s' % (a, b), 'intersection(){ %s(); %s(); }' % (a, b))
empty('supports vs leads and solder (+0.2)', 'intersection(){ union(){ back_world(); front_world(); display_spacer_world(); display_rest_world(); } leads(0.2); }')
empty('charger seats fit between board and charger, clear of all leads (+0.2)', 'intersection(){ charger_seat_world(); union(){ board(); leads(0.2); jack(0.2); translate([0,0,0]) gbox([9.9,31.23,-0.2],[25.1,54.09,1.4]); } }')
empty('charger seat pegs are thinner than their holes (2.6 board, 2.5 charger)', 'difference(){ intersection(){ charger_seat_world(); union(){ bx(20,30,3.95,30,60,6); bx(20,30,-1,30,60,1.35); } } for (p = [[26.41,51.55],[26.41,33.77]]) translate([p[0],p[1],-2]) cylinder(d=2.35,h=9); }')
overlap('charger cannot be pushed in (moved 0.5 down = hits the stops)', 'intersection(){ back_world(); translate([0,-0.5,0]) gbox([9.9,31.23,-0.2],[28.95,54.09,1.4]); }', 0.5)
overlap('charger cannot be bent back (moved 0.4 back = rests on the shelves)', 'intersection(){ back_world(); translate([0,0,-0.4]) gbox([9.9,31.23,-0.2],[28.95,54.09,1.4]); }', 0.5)
empty('knob pressed 0.75 vs front and bezel', 'intersection(){ translate([0,0,-0.75]) knob_world(); union(){ front_world(); bezel_world(); } }')
empty('knob pressed 0.75 vs encoder neck', 'intersection(){ translate([0,0,-0.75]) knob_world(); intersection(){ encoder(0.1); bx(60,0,0,100,40,17.0); } }')

# ---- B. battery
empty('battery (+0.8 swelling) vs back, front and plate', 'intersection(){ battery(-12.0, 0, 0.8); union(){ back_world(); front_world(); battery_plate_world(); } }')
empty('battery (+0.8) vs electronics, pin ends included', 'intersection(){ battery(-12.0, 0, 0.8); electronics(0.2); }')
empty('battery wires (d1.8) have a way to the pads', 'intersection(){ wires(); union(){ back_world(); battery_plate_world(); battery(-12.0, -0.05); power_board(0.2); pi_zero(0.2); } }')
measured('battery plate between cell and header pin ends', ['battery_plate_world();', 'header_tails();'],
         lambda r, bb: (lambda p, t: (p[1][2] <= -0.2 and bb(r[0])[0][2] >= -12.0 + 8.3 + 0.8 - 1e-6,
                        'plate from Z %.2f: %.2f over the cell; pin ends at Z %.2f' % (p[0][2], p[0][2] + 3.7, t[0][2])))(bb(r[0]), bb(r[1])))
empty('battery plate keeps the pin ends off the cell (no hole under them)',
      'difference(){ bx(38,27,-2.6,87.5,30,-2.1); battery_plate_world(); }')
empty('battery plate (top slab) below the pin ends by 0.2', 'intersection(){ battery_plate_world(); bx(36,26,-1.8,89,31,-0.1); }')
overlap('battery cannot slide: walls on 4 sides', 'intersection(){ back_world(); union(){ bx(29.6,30,-6,30.3,34,-4); bx(94.4,30,-6,95.0,34,-4); bx(42,7.1,-6,44,7.8,-4); bx(40,48.1,-6,42,48.8,-4); } }', 10)

# ---- C. the Pi between its posts, no screws
for i, x in enumerate((33.5, 91.5)):
    overlap('Pi pin %d reaches into the corner hole, d2.3 in 2.75' % (i + 1), 'intersection(){ back_world(); translate([%g,51.5,0]) cylinder(d=2.75,h=1.4); }' % x, 4)
    empty('Pi pin %d keeps 0.15 to the hole' % (i + 1), 'intersection(){ back_world(); translate([%g,51.5,0]) difference(){ cylinder(d=6,h=1.4); translate([0,0,-1]) cylinder(d=2.45,h=4); } }' % x)
    overlap('Pi corner %d cannot lift (0.4 up = hits the front post)' % (i + 1), 'intersection(){ front_world(); translate([%g,51.5,0.4]) difference(){ cylinder(d=6,h=1.4); translate([0,0,-1]) cylinder(d=2.75,h=4); } }' % x, 0.5)
empty('board held: lifted 0 clears, posts at contact', 'intersection(){ union(){ front_world(); back_world(); } board(0.0); }')
overlap('board cannot lift 0.3', 'intersection(){ front_world(); translate([0,0,0.3]) board(); }', 5)
overlap('board cannot sink 0.3', 'intersection(){ back_world(); translate([0,0,-0.3]) board(); }', 5)

# ---- D. openings reach the ports: the plug or card envelope passes through
BOTH = 'union(){ back_world(); front_world(); battery_plate_world(); bezel_world(); }'
for nm, plug in [('USB-C on the top edge (12.6 x 7.2) to the socket face', 'plug_usbc();'),
                 ('headphone plug: d6.3 barrel and d10.6 body to the recess floor', 'difference(){ plug_jack(); bx(-1.7,30,-9,5,60,20); }'),
                 ('microSD card can be drawn out to the right', 'card_path();')]:
    empty('opening: ' + nm, 'intersection(){ %s %s }' % (BOTH, plug))
empty('nail room at both sides of the card, 1.8 wide, down to the inner wall face',
      'intersection(){ %s union(){ bx(95.55,30.7,0.6,99,32.5,3.8); bx(95.55,43.7,0.6,99,45.5,3.8); } }' % BOTH)
measured('jack nose within 0.3 of the recess floor', ['intersection(){ %s translate([-3,43,8]) cube([3,0.4,0.4]); }' % BOTH, 'jack();'],
         lambda r, bb: (lambda floor_probe, nose: (nose <= floor_probe[0][0] + 0.3, 'recess floor probe from X %.2f, nose end X %.2f' % (floor_probe[0][0], nose)))
         (bb(r[0]), bb(r[1])[0][0]))
empty('window: nothing above the picture area', 'intersection(){ %s bx(3.3,8.8,12.8,32.7,23.5,40); }' % BOTH)
overlap('window: bezel covers the glass edge region', 'intersection(){ front_world(); bx(1.0,15,14.4,2.0,20,17); }', 4)

# ---- E. assembly, straight down, positions every 0.5 mm
empty('assembly 1: battery into the back', 'intersection(){ back_world(); sweep(0,30) battery(-12.0, 0, 0.8); }')
empty('assembly 2: plate onto the battery', 'intersection(){ union(){ back_world(); translate([0,0,0]) battery(); } sweep(0,30) battery_plate_world(); }')
empty('assembly 3: soldered stack (board, Pi with card, modules, display) into the back',
      'intersection(){ union(){ back_world(); battery(); battery_plate_world(); } sweep(0,30) stack(); }')
empty('assembly 4: front down over the stack (tongues pushed in 0.5)',
      'intersection(){ union(){ back_world(); stack(); battery_plate_world(); } sweep(0,30) front_world(false, 0.5); }')
empty('assembly 4b: front down over the stack (tongues at rest, barbs off)',
      'intersection(){ union(){ back_world(); stack(); battery_plate_world(); } sweep(0,30) front_world(false, 0); }')
empty('assembly 5: knob onto the shaft', 'intersection(){ front_world(); sweep(0.1,16) knob_world(); }')
HOOKS = [('left', 8), ('left', 37.5), ('right', 8.4), ('top', 31.2), ('top', 63.6), ('bottom', 64)]      # typed here, not read from the case
ON = {'left': 'translate([0,%g,0])', 'right': 'translate([95,%g,0]) mirror([1,0,0])', 'top': 'multmatrix([[0,1,0,%g],[-1,0,0,55],[0,0,1,0]])', 'bottom': 'multmatrix([[0,1,0,%g],[1,0,0,0],[0,0,1,0]])'}
for side, a in HOOKS:
    on = ON[side] % a
    empty('snap tongue %s %g can bend 0.5 at the barb (cantilever shape, +0.1 to electronics)' % (side, a), 'intersection(){ %s hull() { bx(-0.9,-4,5.8, 0.15,4,6.5); bx(-1.4,-4,15.4, -0.35,4,15.5); } electronics(0.1, 0); }' % on)
    overlap('snap catch %s %g holds (lifted 0.4)' % (side, a), 'intersection(){ back_world(); translate([0,0,0.4]) front_world(); %s bx(-3,-5,0,0,5,12); }' % on, 0.5)
overlap('snap catches hold the front down (lifted 0.4 = catches)', 'intersection(){ back_world(); translate([0,0,0.4]) front_world(); }', 4)
overlap('alignment lip locates the front on all four sides',
        'intersection(){ back_world(); union(){ translate([0.3,0,0]) front_world(false); } bx(94,16,6,98,28,7.9); }', 0.5)
for nm, shift, probe in [('left', '-0.3,0,0', 'bx(-3,18,6,1,30,7.9)'), ('top', '0,0.3,0', 'bx(68.5,54,6,74.5,58,7.9)'), ('bottom', '0,-0.3,0', 'bx(40,-3,6,60,1,7.9)')]:
    overlap('alignment lip, %s side' % nm, 'intersection(){ back_world(); translate([%s]) front_world(false); %s; }' % (shift, probe), 0.5)


# ---- F. outer size and walls
def size(r, bb):
    lo, hi = bb(r[0])
    d = [hi[i] - lo[i] for i in range(3)]
    return (d[0] <= 100.0 + 1e-4 and d[1] <= 60.1 and d[2] <= 31.0,
            '%.2f x %.2f x %.2f (limits 100.0 x 60.1 x 31.0); X %.2f..%.2f' % (d[0], d[1], d[2], lo[0], hi[0]))


measured('outer size of the closed case', ['union(){ back_world(); front_world(); bezel_world(); }'], size)


def wall(name, probe, t=1.2):      # the probe block (>= t thick) must be completely solid
    empty('wall >= %g: %s' % (t, name), 'difference(){ %s; union(){ back_world(); front_world(); } }' % probe)


wall('back floor', 'bx(8,8,-13.45,24,44,-12.25)')
for y in (36.94, 39.61):
    empty('charger light at Y %g can be seen from behind' % y, 'intersection(){ back_world(); translate([26.6,%g,-20]) cylinder(d=2,h=18.9); }' % y)
wall('back floor right', 'bx(40,50,-13.45,80,53,-12.25)')
wall('back floor under the battery', 'bx(32,10,-13.45,93,46,-12.25)')
wall('top edge closed over the Pi power port', 'bx(35.6,56.27,-6,46.5,57.47,5.5)')
wall('top edge closed over the data USB', 'bx(48.5,56.27,-6,59,57.47,5.5)')
wall('top edge closed over the HDMI', 'bx(74,56.27,-6,91,57.47,5.9)')
wall('back bottom wall', 'bx(10,-2.45,-6,85,-1.25,5.5)')
wall('back top wall', 'bx(27.2,56.25,-6,34,57.45,5.5)')
wall('back top wall beside the jack', 'bx(4,56.25,-6,11.5,57.45,5.9)')
wall('back right wall', 'bx(96.25,6,-6,97.45,28,5.5)')
wall('back left wall', 'bx(-2.45,4,-6,-1.25,41,5.5)')
wall('back wall outside the lip rebate', 'bx(10,-2.495,6,59,-1.305,7.95)')
wall('front plate', 'bx(40,8,15.55,70,48,16.75)')
wall('front plate under the bezel recess', 'bx(1,4.6,15.5,35,7.4,16.7)')
wall('front bottom wall', 'union(){ bx(10,-2.45,8.05,59.2,-1.25,14.9); bx(68.8,-2.45,8.05,85,-1.25,14.9); }')
wall('front top wall', 'union(){ bx(6,56.25,8.05,26.4,57.45,14.9); bx(36,56.25,8.05,58.8,57.45,14.9); }')
wall('front right wall', 'bx(96.25,13.2,12,97.45,28,14.9)')
# behind each catch the front wall is thinner on purpose, so that the tongue can bend; 9.2 wide, held on three sides
wall('front wall behind the catches', 'union(){ bx(-2.49,4,8.05,-1.74,12,14.9); bx(-2.49,33.5,8.05,-1.74,38,14.9); bx(96.74,4.4,12,97.49,12.4,14.9); bx(27.2,56.74,8.05,35.2,57.49,14.9); bx(59.6,56.74,8.05,67.6,57.49,14.9); bx(60,-2.49,8.05,68,-1.74,14.9); }', 0.75)
wall('case corner (lower left)', 'intersection(){ bx(-2.5,-2.5,-6,1.6,1.6,14); difference(){ translate([3.5,3.5,-6]) cylinder(r=5.95,h=20); translate([3.5,3.5,-7]) cylinder(r=4.75,h=23); } }')

# ---- G. independent numbers
CHECKS.extend(expected.check(CASE))


# ---------------- run ----------------
def run_body(job):
    tag, body, fault = job
    scad = os.path.join(SCR, tag + '.scad')
    out = os.path.join(SCR, tag + '.stl')
    with open(scad, 'w') as f:
        f.write('part = "";\ninclude <%s/shuffy_case.scad>\n%s\n%s\n' % (CASE, MODS, body))
    openscad(scad, out, ['fault="%s"' % fault] if fault else [])
    return read_stl(out) if os.path.exists(out) else []


def run_checks(names=None, fault=''):
    todo = [c for c in CHECKS if names is None or c[0] in names]
    jobs = [('%s%d_%d' % (fault or 'c', i, k), b, fault) for i, c in enumerate(todo) for k, b in enumerate(c[1])]
    res = dict(zip([j[0] for j in jobs], pool.map(run_body, jobs)))
    out = []
    for i, (name, bodies, judge) in enumerate(todo):
        ok, info = judge([res['%s%d_%d' % (fault or 'c', i, k)] for k in range(len(bodies))], bbox)
        out.append((name, ok, info))
    return out


rows = []
assert len({c[0] for c in CHECKS}) == len(CHECKS), 'duplicate check names'


# printed parts
def build(part):
    out = os.path.join(CASE, 'stl', part + '.stl')
    log = openscad(os.path.join(CASE, 'shuffy_case.scad'), out, ['part="%s"' % part])
    return part, out, log


trimesh_py = os.environ.get('TRIMESH_PY', '')
for part, out, log in list(pool.map(build, PARTS)):
    tris = read_stl(out)
    bad, bodies = closed_bodies(tris)
    lo, hi = bbox(tris)
    want = 2 if part == 'charger_seat' else 1      # two small seats in one file
    rows.append(('STL %s: closed, %s, on the bed' % (part, 'two bodies' if want == 2 else 'one body'),
                 'NoError' in log and bad == 0 and bodies == want and volume(tris) > 0 and abs(lo[2]) < 0.01,
                 'open edges %d, bodies %d, %.1f cm3, %.1f x %.1f x %.1f' % (bad, bodies, volume(tris) / 1000, *[hi[i] - lo[i] for i in range(3)])))
if trimesh_py and os.path.exists(trimesh_py):
    code = ('import sys,trimesh,numpy\nfor f in sys.argv[1:]:\n m=trimesh.load(f); n=trimesh.graph.connected_components(m.face_adjacency, nodes=numpy.arange(len(m.faces)), min_len=1)\n'
            ' print(int(m.is_watertight), int(m.is_winding_consistent), len(n))\n')
    r = subprocess.run([trimesh_py, '-I', '-c', code] + [os.path.join(CASE, 'stl', p + '.stl') for p in PARTS], capture_output=True, text=True)
    lines = r.stdout.split('\n')[:len(PARTS)]
    rows.append(('STLs watertight, right number of bodies according to trimesh', lines == ['1 1 %d' % (2 if p == 'charger_seat' else 1) for p in PARTS], '; '.join(lines) + r.stderr[-200:]))
else:
    rows.append(('trimesh second opinion', True, 'SKIPPED (set TRIMESH_PY to a python with trimesh)'))

rows.extend(run_checks())
ok, info = expected.check_leads(CASE)
rows.append(('design: lead list matches the drilled pads of shuffy.kicad_pcb', ok, info))

w = max(len(r[0]) for r in rows)
for name, ok, info in rows:
    print('%-*s  %s  %s' % (w, name, 'PASS' if ok else 'FAIL', info))
nfail = sum(not r[1] for r in rows)
print('%d checks, %d failing' % (len(rows), nfail))

# ---- self-test: each planted fault must make the named checks fail
FAULTS = [
    ('boss_tall', 'a back support 0.4 too tall (into the board)', ['back_world vs electronics (+0.2)']),
    ('no_jack_slot', 'jack slot closed at the parting line', ['assembly 3: soldered stack (board, Pi with card, modules, display) into the back']),
    ('thick_pin', 'Pi pins 2.7 instead of 2.3', ['Pi pin 1 keeps 0.15 to the hole']),
    ('usb_shift', 'USB-C opening 2.5 off', ['opening: USB-C on the top edge (12.6 x 7.2) to the socket face']),
    ('plate_high', 'battery plate 0.6 too high', ['battery plate (top slab) below the pin ends by 0.2']),
    ('lid_low', 'front inside 0.5 too low', ['front_world vs electronics (+0.2)', 'design: front inside clears the DAC jack']),
    ('long_case', 'case 0.4 too long', ['outer size of the closed case']),
    ('thin_wall', 'bottom wall 1.0 thin', ['wall >= 1.2: back bottom wall']),
    ('no_barb', 'snap barbs missing', ['snap catches hold the front down (lifted 0.4 = catches)']),
]
print('---- self-test: planted faults')
missed = 0
known = {c[0] for c in CHECKS}
for fault, what, names in FAULTS:
    assert set(names) <= known, names
    res = run_checks(set(names), fault)
    baseline = all(r[1] for r in rows if r[0] in names)       # must pass without the fault
    caught = baseline and all(not ok for _, ok, _ in res)
    missed += not caught
    print('%-13s %-40s %s  %s' % (fault, what, 'caught' if caught else 'MISSED', '; '.join('%s -> %s' % (n, i) for n, _, i in res)[:120]))
print('%d planted faults, %d missed; %.0f s' % (len(FAULTS), missed, time.time() - T0))
print('RESULT: %s' % ('PASS' if not nfail and not missed else 'FAIL'))
sys.exit(1 if nfail or missed else 0)
