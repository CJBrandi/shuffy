"""Does the collision check notice mistakes? Plants one at a time and expects an overlap between exactly those parts."""
import os, pickle, subprocess, sys, copy
from concurrent.futures import ThreadPoolExecutor
H = os.path.dirname(os.path.abspath(__file__)); W = H + '/work/'; S = pickle.load(open(W + 'solids.pkl', 'rb'))
def moved(part, d): 
    o = copy.deepcopy(S)
    for s in o:
        if s['part'] == part: s['mesh'].apply_translation(d)
    return o
import trimesh
fat = copy.deepcopy(S); [s.update(mesh=trimesh.creation.box(bounds=s['mesh'].bounds + [[0, 0, 0], [0, 0, 1.1]])) for s in fat if s['part'] == 'BT1']
F = {'battery 1.1 too thick': (fat, 'BT1 / battery_plate'), 'display 0.6 too low': (moved('DS1', (0, 0, -.8)), 'DS1 / display_rest'), 'charger 1.6 mm too far left': (moved('U2', (-1.6, 0, 0)), 'U2 / U2 pins'), 'boost board 2 mm too far up': (moved('U3', (0, 2, 0)), 'U3 / U3 pins'), 'capacitor 11 mm tall instead of 7': (moved('C3', (0, 0, 4)), 'C3 / front'),
     'headphone jack 1 mm too high': (moved('J2', (0, 0, 1)), 'J2 / front'), 'Pi 0.5 mm sideways': (moved('Pi', (.5, 0, 0)), 'Pi / Pi header'), 'encoder 1 mm to the right': (moved('SW1', (1, 0, 0)), 'SW1 / board'), 'DAC module 0.7 too high': (moved('U1', (0, 0, 1.2)), 'U1 / front')}
def run(i):
    n, (o, want) = i; t = '_f' + str(abs(hash(n)) % 10 ** 8); pickle.dump(o, open(W + 'solids%s.pkl' % t, 'wb')); r = subprocess.run([sys.executable, H + '/check_fit.py'], env=dict(os.environ, TAG=t), capture_output=True, text=True); os.remove(W + 'solids%s.pkl' % t)
    return n, any(l.startswith('OVERLAP ') and want in l for l in r.stdout.splitlines()), r.stdout[-300:]
def other(**e):
    subprocess.run([sys.executable, H + '/place.py'], env=dict(os.environ, TAG='_old', **e), capture_output=True); r = subprocess.run([sys.executable, H + '/check_fit.py'], env=dict(os.environ, TAG='_old'), capture_output=True, text=True); os.remove(W + 'solids_old.pkl'); return r
r = other(ENC_L='20'); subprocess.run([sys.executable, H + '/place.py'], capture_output=True)
R = [('20 mm shaft instead of 15', 'SW1 / knob' in r.stdout, r.stdout[-300:])] + list(ThreadPoolExecutor(4).map(run, F.items()))
for n, ok, o in R: print('caught' if ok else 'MISSED', n); print(o) if not ok else None
print('%d of %d planted mistakes caught' % (sum(r[1] for r in R), len(R))); sys.exit(not all(r[1] for r in R))
