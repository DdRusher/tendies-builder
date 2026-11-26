"""Porthole - an example of a mask and a colour-matrix filter.

    python examples/mask.py [device] [output.tendies] [template.tendies]

The same scene is drawn twice: once turned grey by a colour matrix, and on top of it
once in colour, but only inside a round mask. On the lock screen the colour shows
through a porthole that breathes slowly; going home opens the porthole until the whole
screen is in colour; sleep closes it.

What to look for on a device:
  grey outside the circle, colour inside   both features work
  colour everywhere                        the mask is ignored
  colour outside the circle as well        the colour matrix is ignored
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tendies_builder import (DEVICES, Gradient, Layer, Path, Shape, Spring, Wallpaper, color_matrix,  # noqa: E402
                             lint, validate)

device = sys.argv[1] if len(sys.argv) > 1 else "iphone"
out = sys.argv[2] if len(sys.argv) > 2 else "mask.tendies"
template = sys.argv[3] if len(sys.argv) > 3 else None

wp = Wallpaper("Porthole", device=device, bg="0 0 0")
W, H, S = wp.width, wp.height, wp.scale
bg = wp.background
bg.transition = Spring.critical(stiffness=90)


def scene(tag):
    """A warm-to-cold sky with slow diagonal bands. Layer names must be unique, hence ``tag``."""
    root = Layer("scene " + tag, (W, H), (W / 2, H / 2), clip=True)
    root.add(Gradient("sky " + tag, (W, H), (W / 2, H / 2), ["0.04 0.10 0.30", "0.45 0.16 0.42", "0.98 0.52 0.25"]))
    n = 6
    for i in range(n):
        x = W * (i + 0.5) / n
        band = Layer("band %s %d" % (tag, i), (W * 0.07, H * 1.5), (x, H / 2), rotation=24,
                     color="%.2f %.2f %.2f 0.5" % (1.0, 0.35 + 0.1 * i, 0.9 - 0.12 * i))
        band.loop("position.x", [x, x + W / n, x], 16)
        root.add(band)
    return root


# 1. the grey copy: every channel becomes the luminance, slightly darkened
lum = (0.2126 * 0.6, 0.7152 * 0.6, 0.0722 * 0.6)
grey = scene("grey").filter("colorMatrix", color_matrix(lum, lum, lum))
bg.state(grey, "opacity", 1.0, 1.0, 0.0)

# 2. the colour copy, visible only inside the mask
R = W * 0.30
CY = H * 0.60
hole = Shape("porthole", (2 * R, 2 * R), (W / 2, CY), Path.ellipse(R, R, R), fill="1 1 1")
hole.loop("position.y", [CY, CY - 10, CY], 7)               # the mask itself can animate
colour = scene("colour").mask(hole)
grow = (H * 1.3) / R                                        # large enough to uncover the whole screen
#                                    Locked  Unlock  Sleep
bg.state(hole, "transform.scale.xy", 1.0,    grow,   0.0)
bg.state(colour, "opacity",          1.0,    1.0,    0.0)

# 3. a thin rim that floats with the porthole on the lock screen
rim = Shape("rim", (2 * R, 2 * R), (W / 2, CY), Path.ellipse(R, R, R - 0.75), stroke="1 0.9 0.8 0.7", line_width=1.5)
rim.loop("position.y", [CY, CY - 10, CY], 7)
rim_group = Layer("rim group", (W, H), (W / 2, H / 2), group_opacity=False).add(rim)
bg.state(rim_group, "opacity", 1.0, 0.0, 0.0)

bg.add(grey, colour, rim_group)

wp.save(out, template=template)
report = validate(out, strict=True)
print(report.text())
print(lint(out).text())
print("OK" if report.ok else "FAILED", out, "(%s, %dx%d pt @%dx)" % (DEVICES[device][2], W, H, S))
sys.exit(0 if report.ok else 1)
