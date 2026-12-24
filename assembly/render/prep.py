"""Everything for the pictures as plain meshes in the case's world frame (mm), sorted by part and material: work/render/<group>@<part>@<material>.ply"""
import os, sys, json, pickle, glob, numpy as np, trimesh, collections
H = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); W = H + '/work/'; O = W + 'render/'; sys.path.insert(0, H); from place_util import printed
[os.remove(f) for f in glob.glob(O + '*.ply')]
PL = json.load(open(W + 'place.json')); SOL = pickle.load(open(W + 'solids.pkl', 'rb')); G = collections.defaultdict(list)
def put(group, part, mat, m): G['%s@%s@%s' % (group, part, mat)].append(m)
def name(rgba, metalness=None):
    r, g, b = [int(x) for x in rgba[:3]]; return 'c%02x%02x%02x' % (r, g, b)
def load(f, M, skip=(), rename=None):
    s = trimesh.load(f, process=False); out = []
    for n in s.graph.nodes_geometry:
        T, gn = s.graph[n]
        if gn.split('_')[0] in skip: continue
        g = s.geometry[gn].copy(); g.apply_transform(T); v = g.vertices * 1000; g.vertices = np.c_[v[:, 0], -v[:, 2], v[:, 1]]; g.apply_transform(M)
        if np.linalg.det(np.array(M)[:3, :3]) < 0: g.invert()
        c = g.visual.material.baseColorFactor; k = g.visual.material.name; out.append((rename.get(k) if rename else name(c if c is not None else (200, 200, 200)), g))
    return out
KI = {'mat_0': 'copper', 'mat_1': 'tin', 'mat_2': 'silk', 'mat_3': 'silk', 'mat_4': 'mask', 'mat_5': 'mask', 'mat_6': 'fr4'}
GRP = {'Pi': 'pi', 'Pi header': 'pi', 'DS1': 'display'}
for part, L in PL.items():
    for e in L:
        M = np.array(e['M']); src = e['src']; grp = GRP.get(part, 'board')
        if src in ('dac6250', 'charger', 'boost'):
            for m, g in load(W + 'glb/%s.glb' % src, M, skip=('Board:1', 'Model:1', '1-copper:1', '16-copper:1', '1-soldermask:1', '16-soldermask:1')): put(grp, part, m, g)      # parts from the maker's model, copper and printing from their board file
            for m, g in load(W + 'glb/pcb_%s.glb' % src, M @ np.diag([1, 1, 1.57 / 1.51, 1]), rename=KI): put(grp, part, m + '_ada', g)
        elif src.startswith('encoder') or src == 'oled': pass
        else:
            for m, g in load(W + 'glb/%s.glb' % src, M): put(grp, part, m, g)
MB = np.eye(4); MB[:3, 3] = -60, 140, 3.9
for m, g in load(W + 'glb/pcb_main.glb', MB @ np.diag([1, 1, 1.6 / 1.51, 1]), rename=KI): put('board', 'main', m, g)
ENC = PL['SW1'][0]['src']; ps = [s for s in SOL if s['part'] == 'SW1']
for s in ps:
    m = s['mesh']; b = m.bounds
    if b[1][2] - b[0][2] > 11 and b[1][0] - b[0][0] > 11:
        for lo, hi, k in ((5.5, 9.3, 'black_plastic'), (9.3, 40, 'steel')): put('board', 'SW1', k, trimesh.boolean.intersection([m, trimesh.creation.box(bounds=[[0, 0, lo], [99, 99, hi]])], engine='manifold'))
    else: put('board', 'SW1', 'steel', m)
dz = np.array(PL['DS1'][0]['M'])[2, 3]; dM = np.linalg.inv(np.array(PL['DS1'][0]['M'])); o = [s for s in SOL if s['part'] == 'DS1'][0]['mesh']; c = trimesh.transform_points(o.triangles_center, dM); zmax = trimesh.transform_points(o.vertices, dM)[:, 2][o.faces]
film = (c[:, 1] < 5.3) & (np.abs(c[:, 0] - 17.7) < 8.6) & ((c[:, 2] > 1.21) | (c[:, 2] < -.01) | (c[:, 1] < 4.6) & (np.abs(c[:, 0] - 17.7) < 6.6)); glass = (c[:, 2] > 1.2 + 1e-3) & ~film; back = (c[:, 2] < -1e-3) & ~film
for k, sel in (('film', film), ('oled_glass', glass), ('cap', back), ('oled_pcb', ~(film | glass | back))): put('display', 'DS1', k, o.submesh([np.where(sel)[0]], append=True))
for s in SOL:
    p = s['part']; grp = 'display' if 'DS1' in p else 'pi' if p in ('solder J1', 'microSD card') else 'battery' if 'BT1' in p else 'board'
    if p.endswith(' pins'): b = np.ptp(s['mesh'].bounds, axis=0); put(grp, p, 'black_plastic' if min(b[0], b[1]) > 2 else 'solder' if 'leg' in s['name'] else 'gold', s['mesh'])
    elif p.startswith('solder'): put(grp, p.replace(' ', '-'), 'solder', s['mesh'])
    elif p == 'C7': put(grp, p, 'cer', s['mesh'])
    elif p == 'microSD card': put(grp, p, 'black_plastic', s['mesh'])
for n, m in printed().items(): n = n.split(' ')[0]; put(n, n, 'print', m)
for k, L in G.items(): m = trimesh.util.concatenate([trimesh.Trimesh(x.vertices, x.faces, process=False) for x in L]); m.merge_vertices(); m.export(O + k + '.ply')
print(len(G), 'groups,', sum(len(x.faces) for L in G.values() for x in L), 'triangles'); print(sorted({k.split('@')[2] for k in G}))
