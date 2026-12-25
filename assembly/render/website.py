"""Cut-out pictures for website/, from the same scene as scene.py.
Usage: blender -b --factory-startup -P render/website.py -- VIEW OUT.webp [width] [samples]
Views: plate, knob, step1 to step5, inside, and layer_* (one part each, same camera, stacked by the page).
Finished by hand in a browser canvas afterwards, so the page needs no CSS filters or masks:
- plate and layer_back: edges faded to clear (left and top 14%, right 14%, bottom 18%); plate-1200 is plate at 1200 px wide
- knob and layer_knob: saturate(1.25) brightness(1.14)"""
import os, sys, math
HERE = os.path.dirname(os.path.abspath(__file__)); NAME = sys.argv[sys.argv.index('--') + 1]
STEPS = dict(step1='step1_small_parts', step2='step2_front_modules', step3='step3_charger_and_boost_on_back', step4='step4_pi_from_behind', step5='step5_display')
LAYERS = dict(back=['back'], wall=['back'], battery=['battery'], plate=['battery_plate'], pi=['pi'], board=['board', 'charger_seat', 'display_spacer', 'display_rest'], display=['display'], front=['front', 'bezel'], knob=['knob'])
layer = NAME[6:] if NAME.startswith('layer_') else None
sys.argv[sys.argv.index('--') + 1] = STEPS.get(NAME, 'front' if NAME in ('plate', 'knob') else 'inside' if NAME == 'inside' else NAME)
src = open(os.path.join(HERE, 'scene.py')).read()
if layer: src = src.replace("ONLY = sum(", "V[VIEW] = (%r, {}, ((47.5, 27.5, 4), -32, 32, 600), .8, [])\nONLY = sum(" % LAYERS[layer], 1)
src = src.replace("bpy.ops.render.render(write_still=True); print('DONE', VIEW)", "").replace("__file__", repr(os.path.join(HERE, 'scene.py')))
exec(compile(src, 'scene.py', 'exec'))

floor = bpy.data.objects['floor']; floor.is_shadow_catcher = True
r.film_transparent = True; r.image_settings.file_format = 'WEBP'; r.image_settings.color_mode = 'RGBA'; r.image_settings.quality = 82
sc.view_settings.exposure = .4 if NAME.endswith('knob') else 1.35 if NAME in ('plate', 'layer_front', 'layer_back', 'layer_wall') else .8; cd.dof.use_dof = False
if layer:
    cd.type = 'ORTHO'; cd.ortho_scale = 1.36
    if layer != 'back': floor.hide_render = True
    if layer == 'wall':                       # only the two walls nearest the camera, drawn again in front of the parts
        import bmesh
        for o in [o for o in sc.objects if o.type == 'MESH' and o.parent and o.parent.name == 'g_back']:
            b = bmesh.new(); b.from_mesh(o.data)
            far = [f for f in b.faces if (o.matrix_world @ f.calc_center_median()).y > .035 and (o.matrix_world @ f.calc_center_median()).x > .035]
            bmesh.ops.delete(b, geom=far, context='FACES'); b.to_mesh(o.data)
if NAME.startswith('step') or NAME == 'inside': floor.hide_render = True
knobs = [o for o in sc.objects if o.name.startswith('knob')]
if NAME == 'plate':
    for o in knobs: o.visible_camera = False
if NAME == 'knob':
    floor.hide_render = True
    for o in sc.objects:
        if o.type in ('MESH', 'CURVE', 'FONT') and o not in knobs: o.visible_camera = False
    r.use_border = r.use_crop_to_border = True
    x, w, y = .63231, .18192, .45455; h = w / .66
    r.border_min_x, r.border_max_x, r.border_min_y, r.border_max_y = x, x + w, 1 - y - h, 1 - y
p = bpy.context.preferences.addons['cycles'].preferences
try: p.compute_device_type = 'METAL'; p.get_devices(); [setattr(d, 'use', d.type == 'METAL') for d in p.devices]; sc.cycles.device = 'GPU'
except Exception as e: print('CPU', e)
bpy.ops.render.render(write_still=True); print('DONE', NAME)
