"""Collision check with the real part models: every solid against every solid of every other part, the board and the printed case.
Reports overlaps (mm3) and the smallest gaps. TAG picks another solids file; STL another case folder (used by the planted faults)."""
import os, sys, re, pickle, itertools, numpy as np, trimesh, fcl
from place_util import printed
H = os.path.dirname(os.path.abspath(__file__)); W = H + '/work/'
SOL = pickle.load(open(W + 'solids%s.pkl' % os.environ.get('TAG', ''), 'rb'))
for n, m in printed(os.environ.get('STL')).items(): SOL.append(dict(part=n, name=n, mesh=m))
PRN = ('back', 'front', 'battery_plate', 'display_spacer', 'display_rest', 'knob', 'bezel')
def fam(p): return re.sub(r'^solder | pins$| header$', '', p)
def allowed(a, b):
    """things that touch or bite on purpose"""
    s = {a, b}
    if any(x.startswith('solder') for x in s):
        o = [x for x in s if not x.startswith('solder')]
        if not o: return 'solder'
        q = [x for x in s if x.startswith('solder')][0][7:]
        if o[0] == 'board' or fam(o[0]) == q or (q == 'J1' and o[0] == 'Pi header'): return 'solder on its own joint'
    if s == {'Pi', 'microSD card'}: return 'card in its socket'
    if s == {'knob', 'SW1'}: return None
B = np.array([s['mesh'].bounds for s in SOL]); n = len(SOL); hits, near = {}, {}; cat = {}
objs = [None] * n
def obj(i):
    if objs[i] is None:
        m = SOL[i]['mesh']; b = fcl.BVHModel(); b.beginModel(len(m.vertices), len(m.faces)); b.addSubModel(np.asarray(m.vertices, float), np.asarray(m.faces, np.int32)); b.endModel(); objs[i] = fcl.CollisionObject(b)
    return objs[i]
G = 1.0; cnt = 0
for i in range(n):
    c = np.where((B[i + 1:, 0] < B[i, 1] + G).all(1) & (B[i + 1:, 1] > B[i, 0] - G).all(1))[0] + i + 1
    for j in c:
        a, b = SOL[i], SOL[j]
        if a['part'] == b['part']: continue
        why = allowed(a['part'], b['part'])
        if why: continue
        cnt += 1; k = tuple(sorted((a['part'], b['part'])))
        d = fcl.distance(obj(i), obj(j), fcl.DistanceRequest(), fcl.DistanceResult())
        inside = d <= 0 or (B[j, 0] > B[i, 0]).all() and (B[j, 1] < B[i, 1]).all() or (B[i, 0] > B[j, 0]).all() and (B[i, 1] < B[j, 1]).all()
        v = 0
        if inside:
            x = trimesh.boolean.intersection([a['mesh'], b['mesh']], engine='manifold'); v = abs(x.volume) if len(x.faces) else 0
            if v > .01: h = hits.setdefault(k, []); h.append((v, a['name'], b['name'], x.bounds.round(2).tolist()))
        if v <= .01 and (k not in near or d < near[k][0]): near[k] = (max(d, 0), a['name'], b['name'])
print('%d solids, %d close pairs tested' % (n, cnt))
for k, h in sorted(hits.items(), key=lambda x: -sum(y[0] for y in x[1])):
    lo = np.min([y[3][0] for y in h], 0); hi = np.max([y[3][1] for y in h], 0); print('OVERLAP %-34s %7.2f mm3 in %d places, X %.1f..%.1f Y %.1f..%.1f Z %.2f..%.2f' % (' / '.join(k), sum(y[0] for y in h), len(h), lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]))
if '-v' in sys.argv:
    for k, d in sorted(near.items(), key=lambda x: x[1][0]):
        if k not in hits and d[0] < .6: print('gap %.2f  %s' % (d[0], ' / '.join(k)))
print('OVERLAPS:', len(hits)); sys.exit(bool(hits))
