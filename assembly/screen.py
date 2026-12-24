"""The player screen, drawn by the real software (software/shuffy/ui.py)."""
import os, sys
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, H + '/../software'); sys.dont_write_bytecode = True
from PIL import Image, ImageDraw, ImageFont
from shuffy import ui
class Surf:
    def __init__(s, font): s.im = Image.new('1', (128, 64)); s.d = ImageDraw.Draw(s.im); s.f = font
    def clear(s): s.d.rectangle((0, 0, 127, 63), fill=0)
    def text(s, x, y, t): s.d.text((x, y), t, fill=1, font=s.f)
    def rect(s, *a): s.d.rectangle(a, fill=1)
for tag, f in (('new', ImageFont.load_default()), ('old', ImageFont.load_default_imagefont())):
    s = Surf(f); ui.render_player(s, title='Blue Lamp - Drift', volume=64, playing=True); s.im.save(H + '/work/screen_%s.png' % tag)
