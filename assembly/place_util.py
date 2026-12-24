import re, os, numpy as np, trimesh
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def printed(d=None):
    """the printed files, moved from print position to their place in the case"""
    s = open(R + '/case/shuffy_case.scad').read() + open(R + '/case/parts.scad').read(); d = d or R + '/case/stl'
    def val(n): return float(re.search(r'\b%s\s*=\s*(?:fault[^:;]*:\s*)?(-?[\d.]+)' % n, s).group(1))
    T = {'back': (0, val('z_back')), 'front': (1, val('z_front')), 'knob': (1, val('knob_top')), 'display_rest': (1, val('disp_pcb_z0')), 'battery_plate': (0, val('plate_z0')), 'display_spacer': (0, 5.5), 'bezel': (0, val('z_front') - val('bez_d'))}; o = {}
    # the two charger seats are printed lying down, 8 mm apart; stand them up at their holes
    m = trimesh.load('%s/charger_seat.stl' % d); M = np.array([[1, 0, 0, 0], [0, 0, 1, -.9], [0, -1, 0, 0], [0, 0, 0, 1.]])
    for i, (x, y) in enumerate(((26.41, 51.55), (26.41, 33.77))): b = [c for c in m.split() if abs(c.bounds.mean(0)[0] - 8 * i) < 1][0]; b.apply_transform(M); b.apply_translation([x - 8 * i, y, 0]); o['charger_seat %d' % (i + 1)] = b
    for n, (f, z) in T.items():
        m = trimesh.load('%s/%s.stl' % (d, n)); m.apply_transform(np.diag([1, -1, -1, 1.]) if f else np.eye(4)); m.apply_translation([0, 0, z]); o[n] = m
    return o
