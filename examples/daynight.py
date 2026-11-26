"""Day / Night - an example of light and dark appearance states (iOS 17+).

    python examples/daynight.py [device] [output.tendies] [template.tendies]

Light appearance : pale sky, a warm sun
Dark appearance  : deep blue sky, a moon and stars
In both, the home screen pushes the scene back and sleep fades it out.

Every value that differs between the two appearances is passed as ``dark=(locked,
unlock, sleep)``. Layers cannot change their image per state, so the day and the night
artwork are separate layers that cross-fade.
"""
import io
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tendies_builder import DEVICES, Layer, Spring, Wallpaper, lint, validate  # noqa: E402

device = sys.argv[1] if len(sys.argv) > 1 else "iphone"
out = sys.argv[2] if len(sys.argv) > 2 else "daynight.tendies"
template = sys.argv[3] if len(sys.argv) > 3 else None

wp = Wallpaper("DayNight", device=device, bg="0 0 0")
W, H, S = wp.width, wp.height, wp.scale
CX, CY = W / 2, H * 0.58


def png(im):
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def sky(top, bottom):
    """A vertical gradient. It has no detail, so 2 x 64 pixels stretched by the GPU is enough."""
    im = Image.new("RGB", (2, 64))
    for y in range(64):
        k = y / 63
        im.paste(tuple(round(a + (b - a) * k) for a, b in zip(top, bottom)), (0, y, 2, y + 1))
    return im


def disc(diameter, color, blur):
    px = int(diameter * S)
    im = Image.new("RGBA", (px, px), tuple(color[:3]) + (0,))     # same colour, transparent: no dark fringe when blurred
    m = px * 0.22
    ImageDraw.Draw(im).ellipse([m, m, px - m, px - m], fill=color)
    return im.filter(ImageFilter.GaussianBlur(px * blur))


def moon(diameter):
    px = int(diameter * S)
    im = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    m = px * 0.2
    d.ellipse([m, m, px - m, px - m], fill=(236, 240, 255, 255))
    d.ellipse([m + px * 0.2, m - px * 0.08, px - m + px * 0.2, px - m - px * 0.08], fill=(0, 0, 0, 0))   # bite -> crescent
    return im.filter(ImageFilter.GaussianBlur(px * 0.006))


bg = wp.background
bg.transition = Spring.critical(stiffness=110)

# --- two skies, cross-faded by appearance.           Locked Unlock Sleep        Locked Unlock Sleep
day_sky = Layer("day sky", (W, H), (W / 2, H / 2), image=bg.asset("sky_day.png", png(sky((120, 178, 235), (236, 226, 208)))))
night_sky = Layer("night sky", (W, H), (W / 2, H / 2), image=bg.asset("sky_night.png", png(sky((6, 10, 30), (34, 40, 84)))))
bg.state(day_sky, "opacity",                           1.0,   0.85,  0.0,  dark=(0.0,   0.0,   0.0))
bg.state(night_sky, "opacity",                         0.0,   0.0,   0.0,  dark=(1.0,   0.85,  0.0))

# --- stars: only visible in dark appearance
bg.asset("star.png", png(disc(10, (230, 236, 255, 255), 0.1)))
stars = Layer("stars", (W, H), (W / 2, H / 2), group_opacity=False)
rnd = random.Random(11)
for i in range(16):
    size = rnd.uniform(5, 11)
    lo, hi, dur = rnd.uniform(0.15, 0.35), rnd.uniform(0.7, 1.0), rnd.uniform(4, 9)
    stars.add(Layer("star%d" % i, (size, size), (rnd.uniform(8, W - 8), rnd.uniform(8, H * 0.8)), image="star.png", opacity=lo)
              .loop("opacity", [lo, hi, lo], dur, offset=rnd.uniform(0, dur)))
bg.state(stars, "opacity",                             0.0,   0.0,   0.0,  dark=(1.0,   0.6,   0.0))

# --- sun and moon share one group; the states move and scale the group, appearance picks the body
body = Layer("body", (W, W), (CX, CY), group_opacity=False)
sun = Layer("sun", (W * 0.62, W * 0.62), (W / 2, W / 2), group_opacity=False)
sun.add(Layer("sun glow", (W * 0.62, W * 0.62), (W * 0.31, W * 0.31),
              image=bg.asset("sun.png", png(disc(W * 0.62 / S, (255, 205, 120, 255), 0.07))))   # blurry: 1x texture
        .loop("transform.scale.xy", [1.0, 1.06, 1.0], 7))
mn = Layer("moon", (W * 0.4, W * 0.4), (W / 2, W / 2), image=bg.asset("moon.png", png(moon(W * 0.4))))
body.add(sun, mn)
bg.state(sun, "opacity",                               1.0,   1.0,   1.0,  dark=(0.0,   0.0,   0.0))
bg.state(mn, "opacity",                                0.0,   0.0,   0.0,  dark=(1.0,   1.0,   1.0))
bg.state(mn, "transform.rotation.z",                   -0.6,  -0.6,  -0.6, dark=(0.0,   0.0,   0.0))   # the moon swings in
bg.state(body, "transform.scale.xy",                   1.0,   1.5,   0.7)                              # same in both
bg.state(body, "opacity",                              1.0,   0.4,   0.0)
bg.state(body, "position.y",                           CY,    H * 0.5, CY + 30)
bg.add(day_sky, night_sky, stars, body)

wp.save(out, template=template)
report = validate(out, strict=True)
print(report.text())
print(lint(out).text())
print("OK" if report.ok else "FAILED", out, "(%s, %dx%d pt @%dx)" % (DEVICES[device][2], W, H, S))
sys.exit(0 if report.ok else 1)
