"""Glass - EXPERIMENTAL example of a "liquid glass" panel (iOS 26 and later only).

    python examples/glass.py [device] [output.tendies] [template.tendies]

A rounded glass pane floats over a field of colour bars and bends them. On the home
screen the pane slides down, in sleep everything fades out.

The layer classes behind this effect only exist on iOS 26+. On older systems the
pane is invisible at best; do not use it in a wallpaper meant for them.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tendies_builder import DEVICES, Gradient, Layer, LiquidGlass, Spring, Wallpaper, lint, validate  # noqa: E402

device = sys.argv[1] if len(sys.argv) > 1 else "iphone"
out = sys.argv[2] if len(sys.argv) > 2 else "glass.tendies"
template = sys.argv[3] if len(sys.argv) > 3 else None

wp = Wallpaper("Glass", device=device, bg="0 0 0")
W, H, S = wp.width, wp.height, wp.scale
bg = wp.background
bg.transition = Spring.critical(stiffness=120)

scene = Layer("scene", (W, H), (W / 2, H / 2), group_opacity=False)
scene.add(Gradient("sky", (W, H), (W / 2, H / 2), ["0.05 0.06 0.16", "0.20 0.10 0.30", "0.55 0.25 0.30"]))
# slanted bars give the glass something with edges to bend
N = 9
for i in range(N):
    bar = Layer("bar %d" % i, (W * 0.05, H * 1.4), (W * (i + 0.5) / N, H / 2), rotation=18,
                color="1 %.2f %.2f 0.55" % (0.75 - 0.05 * i, 0.45 + 0.05 * i))
    bar.loop("position.x", [W * (i + 0.5) / N, W * (i + 0.5) / N + W / N, W * (i + 0.5) / N], 14)
    scene.add(bar)
bg.state(scene, "opacity", 1.0, 0.8, 0.0)

pane = LiquidGlass("pane", (W * 0.72, W * 0.44), (W / 2, H * 0.55), corner_radius=W * 0.09)
#                               Locked     Unlock     Sleep
bg.state(pane, "position.y",    H * 0.55,  H * 0.72,  H * 0.55)
bg.state(pane, "opacity",       1.0,       1.0,       0.0)

bg.add(scene, pane)

wp.save(out, template=template)
report = validate(out, strict=True)
print(report.text())
print(lint(out).text())
print("OK" if report.ok else "FAILED", out, "(%s, %dx%d pt @%dx)" % (DEVICES[device][2], W, H, S))
sys.exit(0 if report.ok else 1)
