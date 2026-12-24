"""CAD file -> triangle meshes, once per file. Files that have not changed are skipped; the very detailed Pi is shared out over four workers."""
import os, sys, pickle, time
from concurrent.futures import ProcessPoolExecutor
H = os.path.dirname(os.path.abspath(__file__)); C = H + '/work/cache/'
def solids(f):
    from OCP.STEPControl import STEPControl_Reader
    import cadquery as cq
    r = STEPControl_Reader(); r.ReadFile(f); r.TransferRoots(); return cq.Shape.cast(r.OneShape()).Solids()
def tess(x, tol=.06, ang=.5):
    import trimesh
    v, t = x.tessellate(tol, ang); m = trimesh.Trimesh([(p.x, p.y, p.z) for p in v], t, process=True); m.merge_vertices(); return m.vertices, m.faces
def one(a):
    f, k, n = a; t = time.time(); s = solids(f); return f, [(i, tess(s[i])) for i in range(k, len(s), n)], time.time() - t
def derived():
    """15 mm encoder shaft; display without loose bits"""
    import cadquery as cq
    M = H + '/models/'; W = H + '/work/'
    for L, LB, F in ((15, 5, 7), (20, 7, 10)):               # Bourns PEC11R datasheet rev 04/26; the 20 mm one is the old choice, kept to show the check catches it
        body = 6.5; keep = []
        for s in solids(M + 'encoder_pec11r_30mm.step'):
            b = s.BoundingBox()
            if b.zmax > 30: continue
            if b.zmax > 12: s = cq.Workplane(s).intersect(cq.Workplane('XY').box(40, 40, body + LB, centered=(True, True, False))).solids().vals()[0]
            keep.append(s)
        shaft = cq.Workplane('XY').workplane(offset=body + LB).circle(3).extrude(L - LB).faces('>Z').chamfer(.5).cut(cq.Workplane('XY').box(10, 10, F, centered=(True, False, False)).translate((0, 1.5, body + L - F)))
        keep += shaft.solids().vals(); cq.exporters.export(cq.Workplane(obj=cq.Compound.makeCompound(keep)), W + 'encoder%d.step' % L); pickle.dump([tess(s) for s in keep], open(C + 'encoder%d.pkl' % L, 'wb'))
    o = cq.Workplane(obj=solids(M + 'oled_1.3in.step')[0])   # Pololu's 7-pin board, first solid only
    cq.exporters.export(o, W + 'oled.step'); pickle.dump([tess(s) for s in o.solids().vals()], open(C + 'oled.pkl', 'wb')); return 'encoder and display made'
if __name__ == '__main__':
    os.makedirs(C, exist_ok=True); src = [H + '/models/' + f for f in sorted(os.listdir(H + '/models')) if f.endswith('.step')] + [H + '/work/board.step']
    out = lambda f: C + os.path.basename(f)[:-5] + '.pkl'
    todo = [f for f in src if not os.path.exists(out(f)) or os.path.getmtime(out(f)) < os.path.getmtime(f)]; got = {}
    with ProcessPoolExecutor(4) as ex:
        need = [__file__, H + '/models/oled_1.3in.step', H + '/models/encoder_pec11r_30mm.step']      # made again when a model or this file changes
        d = None if all(os.path.exists(C + k) and os.path.getmtime(C + k) > max(map(os.path.getmtime, need)) for k in ('oled.pkl', 'encoder15.pkl', 'encoder20.pkl')) else ex.submit(derived)
        for f, r, t in ex.map(one, [(f, k, n) for f in todo for n in [4 if os.path.getsize(f) > 5e6 else 1] for k in range(n)]): got.setdefault(f, []).extend(r); print('%-26s %3d solids %5.1f s' % (os.path.basename(f), len(r), t), flush=True)
        if d: print(d.result())
    for f, r in got.items(): pickle.dump([m for _, m in sorted(r, key=lambda x: x[0])], open(out(f), 'wb'))
