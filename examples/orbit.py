"""Orbit - an example wallpaper made only of procedurally drawn images.

    python examples/orbit.py [device] [output.tendies]

Lock screen : three rings turn slowly around a breathing core, stars twinkle
Home screen : the rings grow and dim into a backdrop behind the icons, the core fades
Sleep       : everything is dark; waking the phone lets the scene swell back in
"""
import io
import math
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tendies_builder import DEVICES, Layer, Spring, Wallpaper, lint, validate  # noqa: E402

device = sys.argv[1] if len(sys.argv) > 1 else "iphone"
out = sys.argv[2] if len(sys.argv) > 2 else "orbit.tendies"

wp = Wallpaper("Orbit", device=device, bg="0.016 0.02 0.05")
W, H, S = wp.width, wp.height, wp.scale
CX, CY = W / 2, H * 0.56


def png(im):
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def ring(diameter, width, color, gap_deg):
    """An open ring, drawn at device resolution (points * S) with 2x supersampling."""
    px = int(diameter * S) * 2
    im = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    m = int(width * S * 2)
    d.arc([m, m, px - m, px - m], gap_deg, 360, fill=color, width=m)
    return im.resize((px // 2, px // 2), Image.LANCZOS)


def glow(diameter, color):
    """Soft blob. Blurry images carry no detail, so a 1x texture is plenty."""
    px = int(diameter)
    im = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse([px * 0.3, px * 0.3, px * 0.7, px * 0.7], fill=color)
    return im.filter(ImageFilter.GaussianBlur(px * 0.09))


bg = wp.background
slow = Spring.critical(stiffness=110)                 # ~1.2 s, no overshoot
late = Spring.critical(stiffness=110, delay=0.12)     # same curve, starts a moment later
bg.transition = slow

# --- stars: tiny layers that only animate opacity (cheap), no group opacity needed
bg.asset("star.png", png(glow(12 * S, (220, 230, 255, 255))))
stars = Layer("stars", (W, H), (W / 2, H / 2), group_opacity=False)
rnd = random.Random(7)
for i in range(14):
    size = rnd.uniform(6, 13)
    lo, hi = rnd.uniform(0.08, 0.25), rnd.uniform(0.6, 1.0)
    dur = rnd.uniform(5, 11)
    stars.add(Layer("star%d" % i, (size, size), (rnd.uniform(10, W - 10), rnd.uniform(10, H - 10)), image="star.png", opacity=lo)
              .loop("opacity", [lo, hi, lo], dur, offset=rnd.uniform(0, dur)))
bg.state(stars, "opacity", 1.0, 0.55, 0.0)

# --- rings: each one is an image layer rotating forever inside a group that the states scale
system = Layer("system", (W, W), (CX, CY), group_opacity=False)   # thin rings: no off-screen pass needed
specs = [(W * 0.78, 1.6, (120, 170, 255, 255), 40, 90), (W * 0.58, 2.2, (255, 190, 120, 255), 200, -64), (W * 0.38, 1.4, (200, 210, 255, 255), 120, 46)]
for i, (dia, width, color, gap, period) in enumerate(specs):
    name = bg.asset("ring%d.png" % i, png(ring(dia, width, color, gap)))
    turn = math.tau if period > 0 else -math.tau
    system.add(Layer("ring%d" % i, (dia, dia), (W / 2, W / 2), image=name).loop("transform.rotation.z", [0, turn], abs(period)))
core_wrap = Layer("core wrap", (W, W), (W / 2, W / 2), group_opacity=False)
core_wrap.add(Layer("core", (W * 0.5, W * 0.5), (W / 2, W / 2), image=bg.asset("core.png", png(glow(W * 0.5, (255, 214, 170, 255)))))
              .loop("opacity", [0.55, 1.0, 0.55], 6))
system.add(core_wrap)

#                    keyPath                 Locked  Unlock  Sleep
bg.state(system, "transform.scale.xy",       1.0,    1.75,   0.6)
bg.state(system, "opacity",                  1.0,    0.32,   0.0)
bg.state(system, "position.y",               CY,     H / 2,  CY)
bg.state(core_wrap, "opacity",               1.0,    0.0,    1.0, transition=late)
bg.add(stars, system)

wp.save(out)
report = validate(out, strict=True)
print(report.text())
print(lint(out).text())
print("OK" if report.ok else "FAILED", out, "(%s, %dx%d pt @%dx)" % (DEVICES[device][2], W, H, S))
sys.exit(0 if report.ok else 1)
