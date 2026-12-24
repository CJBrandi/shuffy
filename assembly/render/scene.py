"""Blender (Cycles). Usage: blender -b --factory-startup -P render/scene.py -- VIEW OUT.png [width] [samples]"""
import bpy, os, sys, glob, math, re
from mathutils import Vector
A = sys.argv[sys.argv.index('--') + 1:]; VIEW, OUT = A[0], A[1]; WID = int(A[2]) if len(A) > 2 else 1600; SPP = int(A[3]) if len(A) > 3 else 64
H = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); W = H + '/work/'; U = .01       # 1 unit = 100 mm
SHELL, KNOB, DARK = (.80, .79, .75), (.86, .17, .025), (.012, .012, .013)
CLOSED = ['back', 'front', 'knob', 'bezel', 'display', 'board', 'pi', 'charger_seat']; INNER = ['back', 'battery_plate', 'battery', 'board', 'pi', 'display', 'display_spacer', 'display_rest', 'knob', 'charger_seat']
C = (47.5, 27.5, 4)
# view: groups, lifts, camera (target, azimuth from the front edge, elevation, distance), height/width, extras
V = {'hero': (CLOSED, {}, ((46, 28, 2), -20, 50, 330), .66, ['plug']),
     'front': (CLOSED, {}, (C, 0, 89.9, 370), .66, []),
     'ports': (CLOSED, {}, ((42, 30, 2), 214, 30, 330), .62, []),
     'back': (CLOSED, {}, (C, 20, 38, 340), .66, ['flip']),
     'left': (CLOSED, {}, (C, -78, 14, 330), .62, ['plug']),
     'right': (CLOSED, {}, (C, 72, 16, 330), .62, []),
     'top_edge': (CLOSED, {}, (C, 180, 8, 330), .50, []),
     'low': (CLOSED, {}, ((47, 27, 4), 38, 24, 330), .60, []),
     'inside': (INNER, {}, ((48, 26, 0), -20, 52, 330), .70, []),
     'board': (['board', 'pi', 'display'], {}, ((48, 27, 2), -26, 46, 300), .68, ['float']),
     'board_nodisplay': (['board', 'pi'], {}, ((48, 27, 2), -20, 58, 300), .68, ['float']),
     'board_back': (['board', 'pi', 'display'], {}, ((48, 27, 2), 20, 46, 300), .68, ['flip', 'float']),
     'board_left': (['board', 'pi', 'display'], {}, ((47.5, 27.5, 4), -62, 24, 300), .62, ['float']),
     'board_right': (['board', 'pi', 'display'], {}, ((47.5, 27.5, 4), 58, 26, 300), .62, ['float']),
     'board_top_edge': (['board', 'pi', 'display'], {}, ((47.5, 27.5, 3), 180, 14, 300), .50, ['float']),
     'board_flat': (['board', 'pi'], {}, ((47.5, 27.5, 2), 0, 89.9, 330), .66, ['float']),
     'board_back_flat': (['board', 'pi'], {}, ((47.5, 27.5, 2), 0, 89.9, 330), .66, ['flip', 'float']),
     'exploded': (['back', 'battery', 'battery_plate', 'pi', 'board', 'charger_seat', 'display_spacer', 'display_rest', 'display', 'front', 'bezel', 'knob'],
                  dict(back=0, battery=30, battery_plate=52, pi=72, board=96, charger_seat=96, display_spacer=113, display_rest=113, display=126, front=152, bezel=172, knob=184), ((47.5, 27.5, 82), -32, 17, 720), 1.32, [])}
ORDER = [['main', 'D2', 'D3', 'U4'] + ['R%d' % i for i in range(1, 12)] + ['C%d' % i for i in range(1, 8)], ['U1', 'J2', 'SW1'], ['U2', 'U3'], ['Pi', 'J1', 'microSD card'], ['DS1']]       # the steps of BUILD.md
F_, B_ = ((47.5, 27.5, 2), -12, 62, 300), ((47.5, 27.5, 2), 12, 62, 300)
for i, (n, c) in enumerate((('small_parts', F_), ('front_modules', F_), ('charger_and_boost_on_back', B_), ('pi_from_behind', B_), ('display', F_))): V['step%d_%s' % (i + 1, n)] = (['board', 'pi', 'display'], {}, c, .68, ['float'] + ['flip'] * (c is B_))
ONLY = sum(ORDER[:int(VIEW[4])], []) if VIEW.startswith('step') else None
def wanted(part): return ONLY is None or part.replace('solder-', '').replace(' pins', '').replace(' header', '') in ONLY
groups, lift, (tgt, az, el, dist), ratio, extra = V[VIEW]
bpy.ops.wm.read_factory_settings(use_empty=True); sc = bpy.context.scene; root = bpy.data.objects.new('root', None); sc.collection.objects.link(root)
def mat(name, col, rough=.5, metal=0., coat=0., alpha=1., layers=False, emit=None):
    m = bpy.data.materials.get(name)
    if m: return m
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; b = nt.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*col[:3], 1); b.inputs['Roughness'].default_value = rough; b.inputs['Metallic'].default_value = metal; b.inputs['Coat Weight'].default_value = coat; b.inputs['Coat Roughness'].default_value = .08; b.inputs['Alpha'].default_value = alpha
    if layers:                                                         # printed plastic: 0.2 mm layers and softened edges
        g = nt.nodes.new('ShaderNodeNewGeometry'); x = nt.nodes.new('ShaderNodeSeparateXYZ'); k = nt.nodes.new('ShaderNodeMath'); k.operation = 'MULTIPLY'; k.inputs[1].default_value = 2 * math.pi / (.2 * U); s = nt.nodes.new('ShaderNodeMath'); s.operation = 'SINE'
        n = nt.nodes.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = 900; ad = nt.nodes.new('ShaderNodeMath'); ad.operation = 'MULTIPLY_ADD'; ad.inputs[1].default_value = .5
        bu = nt.nodes.new('ShaderNodeBump'); bu.inputs['Strength'].default_value = .16; bu.inputs['Distance'].default_value = .02 * U; bv = nt.nodes.new('ShaderNodeBevel'); bv.samples = 4; bv.inputs['Radius'].default_value = .22 * U
        L = nt.links.new; L(g.outputs['Position'], x.inputs[0]); L(x.outputs['Z'], k.inputs[0]); L(k.outputs[0], s.inputs[0]); L(n.outputs[0], ad.inputs[0]); L(s.outputs[0], ad.inputs[2]); L(ad.outputs[0], bu.inputs['Height']); L(bv.outputs[0], bu.inputs['Normal']); L(bu.outputs[0], b.inputs['Normal'])
    return m
NAMED = {'black_plastic': dict(col=(.012, .012, .012), rough=.45), 'steel': dict(col=(.62, .62, .63), rough=.28, metal=1.), 'gold': dict(col=(.83, .60, .24), rough=.25, metal=1.), 'solder': dict(col=(.70, .70, .71), rough=.22, metal=1.),
         'film': dict(col=(.22, .10, .02), rough=.35, coat=.4), 'cap': dict(col=(.30, .22, .14), rough=.5), 'oled_glass': dict(col=(.004, .004, .006), rough=.05, coat=1.), 'oled_pcb': dict(col=(.008, .035, .16), rough=.35, coat=.5)}
MASK = {'': (.008, .075, .028), '_ada': (.007, .007, .009), '_blue': (.006, .03, .17)}
def material(k, part):
    if k in NAMED: return mat(k, **NAMED[k])
    base, _, var = k.partition('_'); var = '_' + var if var else ''
    if base == 'mask': return mat(k, MASK[var], .33, coat=.35, alpha=.87)
    if base == 'copper': return mat(k, (.80, .56, .20), .3, 1.)
    if base == 'tin': return mat(k, (.66, .66, .67), .3, 1.)
    if base == 'silk': return mat(k, (.82, .82, .80), .55)
    if base == 'fr4': return mat(k, MASK[var] if var else (.05, .09, .03), .6)
    if k == 'print':
        c = KNOB if part == 'knob' else DARK if part == 'bezel' else SHELL if part in ('back', 'front') else (.16, .17, .18); return mat('print_' + part, c, .5, layers=True)
    if part == 'Pi' and k in ('c008600', 'c003600'): return mat(k, (.012, .115, .040), .34, coat=.4)
    if part in ('C1', 'C2', 'C7'): return mat('cer', (.62, .20, .02), .42, coat=.3) if (part == 'C7' or 'c9e2705' in k) else mat('lead', (.66, .66, .67), .3, 1.)
    if part == 'J2': return mat('jack' + k, (.014,) * 3, .4) if k != 'cdbbc7e' else mat(k, (.8, .72, .45), .3, 1.)
    r, g, b = [int(k[i:i + 2], 16) / 255 for i in (1, 3, 5)]; hi, lo = max(r, g, b), min(r, g, b)
    if hi - lo < .08 and hi > .28 and part not in ('U1', 'U2', 'U3') or part in ('U1', 'U2', 'U3') and hi - lo < .08 and .35 < hi < .9: return mat(k, (max(r, .55),) * 3, .3, 1.)
    if r > .6 and g > .4 and b < .5: return mat(k, (r, g * .85, b * .6), .3, .9)
    if hi < .25 and hi - lo < .1: return mat(k, (max(r * .5, .012),) * 3, .42)
    return mat(k, (r, g, b), .42, coat=.15)
par = {}
def holder(g):
    if g not in par: o = bpy.data.objects.new('g_' + g, None); sc.collection.objects.link(o); o.parent = root; o.location.z = lift.get(g, 0) * U; par[g] = o
    return par[g]
def finish(o, m, g, ang=32): o.data.materials.clear(); o.data.materials.append(m); o.data.polygons.foreach_set('use_smooth', [True] * len(o.data.polygons)); o.data.set_sharp_from_angle(angle=math.radians(ang)); o.parent = holder(g)
for f in sorted(glob.glob(W + 'render/*.ply')):
    g, part, k = os.path.basename(f)[:-4].split('@')
    if g not in groups or not wanted(part): continue
    bpy.ops.wm.ply_import(filepath=f); o = bpy.context.object; o.name = '%s %s' % (part, k); o.data.transform(__import__('mathutils').Matrix.Scale(U, 4)); finish(o, material(k, part), g)
def tube(g, pts, r, m, res=24):
    c = bpy.data.curves.new('wire', 'CURVE'); c.dimensions = '3D'; c.bevel_depth = r * U; c.bevel_resolution = 6; c.use_fill_caps = True; c.resolution_u = res; s = c.splines.new('NURBS'); s.points.add(len(pts) - 1)
    for p, q in zip(s.points, pts): p.co = (*[v * U for v in q], 1)
    s.use_endpoint_u = True; s.order_u = 4; o = bpy.data.objects.new('wire', c); o.data.materials.append(m); sc.collection.objects.link(o); o.parent = holder(g); return o
def cyl(g, x0, x1, y, z, r, m):
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=r * U, depth=(x1 - x0) * U, location=((x0 + x1) / 2 * U, y * U, z * U), rotation=(0, math.pi / 2, 0)); finish(bpy.context.object, m, g)
def block(g, a, b, m, bev=.8):
    bpy.ops.mesh.primitive_cube_add(size=1, location=[(p + q) / 2 * U for p, q in zip(a, b)]); o = bpy.context.object; o.scale = [(q - p) * U for p, q in zip(a, b)]; bpy.ops.object.transform_apply(location=False, rotation=False, scale=True); d = o.modifiers.new('b', 'BEVEL'); d.width = bev * U; d.segments = 4; finish(o, m, g)
if 'display' in groups and wanted('DS1'):                                                # what the real software draws, on the picture area
    import json; M = json.load(open(W + 'place.json'))['DS1'][0]['M']; up = M[0][0] > 0; x0, y1, z = (M[0][3] + 2.99, M[1][3] + 26.15, M[2][3] + 2.72) if up else (M[0][3] - 2.99 - 29.42, M[1][3] - 26.15 + 14.7, M[2][3] + 2.72)
    me = bpy.data.meshes.new('screen'); me.from_pydata([[v * U for v in p] for p in ((x0, y1 - 14.7, z), (x0 + 29.42, y1 - 14.7, z), (x0 + 29.42, y1, z), (x0, y1, z))], [], [(0, 1, 2, 3)]); uv = me.uv_layers.new(); [setattr(uv.data[i], 'uv', c) for i, c in enumerate(((0, 0), (1, 0), (1, 1), (0, 1)))]
    m = mat('screen', (.002, .002, .003), .06, coat=1.); t = m.node_tree.nodes.new('ShaderNodeTexImage'); t.image = bpy.data.images.load(W + 'screen_old.png'); t.interpolation = 'Closest'; b = m.node_tree.nodes['Principled BSDF']; mx = m.node_tree.nodes.new('ShaderNodeVectorMath'); mx.operation = 'MULTIPLY'; mx.inputs[1].default_value = (.62, .86, 1.); m.node_tree.links.new(t.outputs[0], mx.inputs[0]); m.node_tree.links.new(mx.outputs[0], b.inputs['Emission Color']); b.inputs['Emission Strength'].default_value = 1.7
    o = bpy.data.objects.new('screen', me); o.data.materials.append(m); sc.collection.objects.link(o); o.parent = holder('display')
if 'battery' in groups:
    block('battery', (37.5, 8.9, -11.95), (93.6, 47.1, -3.9), mat('pouch', (.55, .56, .58), .34, .85), 1.0); block('battery', (31, 9.1, -11.9), (37.8, 46.9, -4.0), mat('kapton', (.72, .33, .03), .25, coat=.8), .7)
    for x, d, c in ((30, 0, (.55, .01, .008)), (36, 1.6, (.01, .01, .01))): tube('battery', [(33, 16 + d, -5), (29.4 - d / 2, 15 + d, -5), (28.4, 9, -5.6), (28.8 + d, 5.5, -5.4), (x, 3.5, -4.8), (x, 3.5, -1), (x, 3.5, 3.6)] if not lift else [(33, 16 + d, -5), (29, 15 + d, -5), (26 + d, 7, -4), (25.5 + d, 4, 4), (26 + d, 4, 12)], .7, mat('wire%d' % x, c, .4))
    cu = bpy.data.curves.new('lab', 'FONT'); cu.body = '3.7 V  2000 mAh'; cu.size = 4.6 * U; cu.align_x = cu.align_y = 'CENTER'; cu.extrude = .00005; o = bpy.data.objects.new('lab', cu); o.location = (65 * U, 28 * U, -3.89 * U); o.data.materials.append(mat('ink', (.02, .03, .10), .6)); sc.collection.objects.link(o); o.parent = holder('battery')
if 'plug' in extra:
    bk = mat('cable', (.012, .012, .013), .45); cyl('plug', -16.5, -2.1, 48, 8, 4.1, bk); cyl('plug', -2.2, 1, 48, 8, 1.75, mat('gold', **NAMED['gold'])); cyl('plug', -21, -16.4, 48, 8, 2.4, bk); tube('plug', [(-20, 48, 8), (-34, 48, 8), (-52, 47, -2), (-64, 40, -8.8), (-74, 18, -8.8), (-60, -30, -8.8), (-90, -90, -8.8)], 1.35, bk)
if 'flip' in extra: root.rotation_euler = (math.pi, 0, 0); root.location = (0, 2 * C[1] * U, 2 * C[2] * U)
bpy.context.view_layer.update()
lo = min((o.matrix_world @ Vector(c)).z for o in sc.objects if o.type == 'MESH' for c in o.bound_box) - (14 * U if 'float' in extra else 0)
# studio
bm = bpy.data.meshes.new('floor'); n = 24; prof = [(-30, 0)] + [(9 + 4 * math.sin(i / n * math.pi / 2), 4 - 4 * math.cos(i / n * math.pi / 2)) for i in range(n + 1)] + [(13, 40)]
yaw = math.radians(az); R = lambda x, y: (C[0] * U + x * math.cos(yaw) - y * math.sin(yaw), C[1] * U + x * math.sin(yaw) + y * math.cos(yaw))
bm.from_pydata([(*R(s * 40, y), lo + z) for y, z in prof for s in (-1, 1)], [], [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(prof) - 1)]); fl = bpy.data.objects.new('floor', bm); fl.data.materials.append(mat('floor', (.64, .635, .62), .6)); bm.polygons.foreach_set('use_smooth', [True] * len(bm.polygons)); sc.collection.objects.link(fl)
def area(x, y, z, size, e, col=(1, 1, 1)):
    l = bpy.data.lights.new('a', 'AREA'); l.shape = 'RECTANGLE'; l.size, l.size_y = size; l.energy = e; l.color = col; o = bpy.data.objects.new('a', l); p = Vector((*R(x, y), lo + z)); o.location = p; o.rotation_euler = (Vector((C[0] * U, C[1] * U, lo + (.8 if VIEW == 'exploded' else 0))) - p).to_track_quat('-Z', 'Y').to_euler(); sc.collection.objects.link(o)
k = 2.6 if VIEW == 'exploded' else 1
area(-2.6 * k, 1.4 * k, 2.8 * k, (2.2, 1.6), 62 * k * k, (1, .97, .93)); area(2.8 * k, -.6 * k, 2. * k, (1.4, 2.2), 20 * k * k, (.92, .96, 1)); area(2.4 * k, 2.2 * k, 1.9 * k, (1.6, 1.0), 26 * k * k)
w = bpy.data.worlds.new('w'); sc.world = w; w.use_nodes = True; w.node_tree.nodes['Background'].inputs[0].default_value = (.80, .85, .92, 1); w.node_tree.nodes['Background'].inputs[1].default_value = .38
cd = bpy.data.cameras.new('c'); cam = bpy.data.objects.new('c', cd); sc.collection.objects.link(cam); sc.camera = cam; cd.lens = 85; cd.clip_end = 200; e, a = math.radians(el), math.radians(az - 90); t = Vector(tgt) * U; cam.location = t + Vector((math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e))) * dist * U; cam.rotation_euler = (t - cam.location).to_track_quat('-Z', 'Y').to_euler()
if VIEW not in ('front', 'exploded', 'board_flat', 'board_back_flat'): cd.dof.use_dof = True; cd.dof.focus_distance = dist * U * .985; cd.dof.aperture_fstop = 9 if VIEW == 'hero' else 16
r = sc.render; r.engine = 'CYCLES'; sc.cycles.device = 'CPU'; sc.cycles.samples = SPP; sc.cycles.use_adaptive_sampling = True; sc.cycles.adaptive_threshold = .03; sc.cycles.use_denoising = True; sc.cycles.max_bounces = 6; sc.cycles.transparent_max_bounces = 12; r.threads_mode = 'FIXED'; r.threads = int(os.environ.get('THREADS', 8)); r.resolution_x = WID; r.resolution_y = int(WID * ratio); r.filepath = OUT; sc.view_settings.view_transform = 'AgX'; sc.view_settings.look = 'AgX - Medium High Contrast'; sc.view_settings.exposure = .42
bpy.ops.render.render(write_still=True); print('DONE', VIEW)
