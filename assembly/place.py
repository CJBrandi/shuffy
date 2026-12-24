"""Puts the real part models in the case's world frame (docs/DESIGN.md). Result: work/solids.pkl (every solid, for the collision check) and work/place.json (4x4 matrices, for the render).
Every part is placed by matching ITS pins to the holes of the finished board, so a wrong footprint shows up as a misfit."""
import os, sys, json, pickle, re, math, numpy as np, trimesh
H = os.path.dirname(os.path.abspath(__file__)); R = os.path.dirname(H); W = H + '/work/'; sys.path.insert(0, R + '/hardware/gen'); import design as D
src = open(R + '/case/shuffy_case.scad').read() + open(R + '/case/parts.scad').read()
def val(n): return float(re.search(r'\b%s\s*=\s*(?:fault[^:;]*:\s*)?(-?[\d.]+)' % n, src).group(1))
BT, BB = 5.5, 3.9; PL = 2.54                          # board top / underside, header plastic
DISP = val('disp_pcb_z0'); DY = float(os.environ.get('DISP_DY', 0))                             # underside of the display's own board
pads = json.load(open(W + 'pads.json')); PAD = {}
for p in pads: PAD.setdefault(p['ref'], {}).setdefault(p['num'], (p['x'], p['y']))
SOL, PLACE = [], {}

def step(n): return [trimesh.Trimesh(v, f, process=False) for v, f in pickle.load(open(W + 'cache/' + n + '.pkl', 'rb'))]
def fit2(a, b, back=False):
    """rigid 2D fit a -> b (mirrored when the part sits on the back); returns 2x2, shift; stops when a pin misses its hole"""
    a, b = np.array(a, float), np.array(b, float); ca, cb = a.mean(0), b.mean(0); U, _, Vt = np.linalg.svd((a - ca).T @ (b - cb)); want = -1 if back else 1
    Q = Vt.T @ np.diag([1, want * np.sign(np.linalg.det(Vt.T @ U.T))]) @ U.T; t = cb - Q @ ca; e = np.abs((Q @ a.T).T + t - b).max(); return Q, t, e
def mat(Q, t, z, up=1): M = np.eye(4); M[:2, :2] = Q; M[:2, 3] = t; M[2, 2] = up; M[2, 3] = z; return M
def add(part, meshes, M, src=None, tag=''):
    for i, m in enumerate(meshes):
        m = m.copy(); m.apply_transform(M); m.invert() if m.volume < 0 else None; SOL.append(dict(part=part, name='%s%s#%d' % (part, tag, i), mesh=m))
    if src: PLACE.setdefault(part, []).append(dict(src=src, M=np.array(M).tolist()))
def pinfit(ref, k, back=False):
    pins = {str(i + 1): (n[1], n[2]) for i, n in enumerate(D.MOD[k]['pins'])}; q, t, e = fit2(list(pins.values()), [PAD[ref][n] for n in pins], back); print('%-4s pins off by at most %.3f mm' % (ref, e)); assert e < .1, ref; return q, t

# modules on their header strips
pin_m = step('pin')
def headers(ref, z, flip, lo, hi, part=None, nums=None):
    """one pin + plastic per hole. z = where the plastic starts; flip = short end up; pins cut to lo..hi"""
    box = trimesh.creation.box(bounds=[[-99, -99, lo], [199, 199, hi]])
    for n, (x, y) in PAD[ref].items():
        if not n or (nums and n not in nums): continue
        M = np.eye(4)
        if flip: M = np.diag([1, -1, -1, 1.]); M[2, 3] = z + PL
        else: M[2, 3] = z
        M[:2, 3] = x, y; out = []
        for m in pin_m: m = m.copy(); m.apply_transform(M); out.append(trimesh.boolean.intersection([m, box], engine='manifold'))
        add((part or ref) + ' pins', out, np.eye(4), tag=n)
# .14: the maker's model draws the bottom copper and printing as solids
q, t = pinfit('U1', 'DAC'); add('U1', step('dac6250'), mat(q, t, BT + PL + .14), 'dac6250'); headers('U1', BT, True, BB - 1.7, 99)
for r, k, f in (('U2', 'CHG', 'charger'), ('U3', 'BST', 'boost')): q, t = pinfit(r, k, True); add(r, step(f), mat(q, t, BB - PL, -1), f); headers(r, BB - PL, False, -99, BT + 1.7)
# Pi: model lies in its XZ plane, parts towards +Y, USB edge towards +Z
PF = BB - PL            # the Pi's front face: header plastic fills the gap to the board
Mp = np.array([[-1, 0, 0, 62.5], [0, 0, 1, 40.], [0, 1, 0, PF - .8], [0, 0, 0, 1.]]); add('Pi', step('pi_zero_2w'), Mp, 'pi_zero_2w')
q, t, e = fit2([((int(n) - 1) // 2 * 0, 0) for n in ('1',)] + [(2.54, 0), (0, -48.26)], [PAD['J1']['1'], PAD['J1']['2'], PAD['J1']['39']]); assert e < .1, e
add('Pi header', step('pin2x20'), mat(q, t, PF), 'pin2x20')
card = trimesh.creation.box(bounds=[[82, 32.6, 1.75], [97, 43.6, 2.45]]); add('microSD card', [card], np.eye(4))
# KiCad's own models: origin = pad 1, Y up
def ki(ref, f, a, z=BT, shape=None): q, t, e = fit2(list(a.values()), [PAD[ref][n] for n in a]); assert e < .12, (ref, e); print('%-4s pins off by at most %.3f mm' % (ref, e)); add(ref, shape or step(f), mat(q, t, z), f)
ki('J2', 'jack', {'S': (0, 0), 'R': (-5, 5), 'T': (5, 5)})
for r in ('D2', 'D3'): ki(r, 'd_do35', {'1': (0, 0), '2': (7.62, 0)})
for r in ['R%d' % i for i in range(1, 12)]: ki(r, 'r', {'1': (0, 0), '2': (7.62, 0)})
ki('U4', 'dip8', {str(i + 1): (0, -2.54 * i) for i in range(4)} | {str(8 - i): (7.62, -2.54 * i) for i in range(4)}, BT + .5)
for r in ('C3', 'C4', 'C5', 'C6'): ki(r, 'cap220', {'1': (0, 0), '2': (2.5, 0)})
for r in ('C1', 'C2'): ki(r, 'cap1u', {'1': (0, 0), '2': (5, 0)}, BT + 2.5)      # 2.5 up: the real part has kinked legs and is 5.5 tall
c = trimesh.creation.box(bounds=[[23.8, 26.2, BT + .1], [29.4, 30.8, BT + 2.7]]); add('C7', [c], np.eye(4))      # bent flat, drawn as a box
# encoder Bourns PEC11R-4215F-S0024: same body as the 30 mm model, bushing 5, shaft 15 with a 7 mm flat (datasheet rev 04/26). ENC_L=20 shows the old choice
L = os.environ.get('ENC_L', '15')
q, t, e = fit2([(-2.5, -7.5), (2.5, -7.5), (2.5, 7), (-2.5, 7)], [PAD['SW1'][n] for n in ('A', 'B', 'S1', 'S2')]); print('SW1  pins off by at most %.3f mm' % e); add('SW1', step('encoder' + L), mat(q, t, BT), 'encoder' + L)
# display: Pololu's model of a 7-pin 1.3 inch SH1106 board, 35.4 x 33.5 like the Inland KS0056. Row is 2.0 from the top edge
q, t, e = fit2([(10.08 + 2.54 * i, 31.5) for i in range(7)], [PAD['DS1'][str(i + 1)] for i in range(7)]); print('DS1  pins off by at most %.3f mm' % e); assert e < .05; t = t + [0, DY]; add('DS1', step('oled'), mat(q, t, DISP), 'oled')     # DISP_DY: copies whose pin row is nearer to the edge
headers('DS1', DISP - PL, True, -99, DISP + 2.6)
# battery: LP803860, biggest finished size 63 x 39 x 8.3 (tinytronics.nl, from the maker's sheet)
c = (val('bat_x0') + val('bat_x1')) / 2, (val('bat_y0') + val('bat_y1')) / 2; zf = val('z_floor'); bat = trimesh.creation.box(bounds=[[c[0] - 31.5, c[1] - 19.5, zf], [c[0] + 31.5, c[1] + 19.5, zf + 8.3]]); add('BT1', [bat], np.eye(4))
# bare board with its real drilled holes
bm = step('board'); add('board', [max(bm, key=lambda m: m.volume)], np.array([[1, 0, 0, -60], [0, 1, 0, 140], [0, 0, 1, BB], [0, 0, 0, 1.]]))
# solder: one cone per joint, on the side where the iron goes
FRONT_JOINT = ('U2', 'U3', 'J1')
for p in pads:
    if not p['num'] or p['ref'] in ('JP1', 'JP2', 'J3'): continue
    r = min(p['sx'], p['sy']) / 2; m = trimesh.creation.cone(r * 1.0, 1.9, sections=20); m = trimesh.boolean.intersection([m, trimesh.creation.box(bounds=[[-9, -9, 0], [9, 9, 1.25]])], engine='manifold'); f = p['ref'] in FRONT_JOINT
    M = np.eye(4); M[2, 2] = M[1, 1] = 1 if f else -1; M[:3, 3] = p['x'], p['y'], BT if f else BB; m.apply_transform(M); SOL.append(dict(part='solder ' + p['ref'], name='solder %s.%s' % (p['ref'], p['num']), mesh=m))
bad = [s for s in SOL if not s['mesh'].is_volume]
for s in bad: s['mesh'] = s['mesh'].convex_hull                    # open in the maker's file: use the shrink-wrapped shape, which can only be bigger
print(len(SOL), 'solids; shrink-wrapped because the file leaves them open:', [s['name'] for s in bad])
pickle.dump(SOL, open(W + 'solids%s.pkl' % os.environ.get('TAG', ''), 'wb')); json.dump(PLACE, open(W + 'place.json', 'w'))
