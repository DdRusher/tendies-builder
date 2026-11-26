"""Showcase - one of everything: gradient, shape, text, replicator, frame sequence,
filter, blend mode, border, clipping and a 3D tilt. All artwork is drawn in code.

    python examples/showcase.py [device] [output.tendies] [template.tendies]

It is a feature tour, not a tasteful wallpaper - and it deliberately uses expensive
things (an animated blur), so ``tendies lint`` has remarks about it.
"""
import io
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tendies_builder import (DEVICES, Gradient, Layer, Path, Replicator, Shape, Spring, Text,  # noqa: E402
                             TransformLayer, Wallpaper, lint, validate)

device = sys.argv[1] if len(sys.argv) > 1 else "iphone"
out = sys.argv[2] if len(sys.argv) > 2 else "showcase.tendies"
template = sys.argv[3] if len(sys.argv) > 3 else None

wp = Wallpaper("Showcase", device=device, bg="0 0 0")
W, H, S = wp.width, wp.height, wp.scale
bg = wp.background
bg.transition = Spring.critical(stiffness=120)


def png(im):
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


# 1. gradient layer whose colours drift forever -------------------------------------------
night = ["0.03 0.04 0.12", "0.10 0.07 0.25", "0.32 0.14 0.33"]
dusk = ["0.02 0.07 0.14", "0.06 0.16 0.30", "0.36 0.22 0.24"]
sky = Gradient("sky", (W, H), (W / 2, H / 2), night, locations=[0, 0.55, 1])
sky.loop("colors", [night, dusk, night], 24)
bg.state(sky, "opacity", 1.0, 0.7, 0.0)

# 2. blend mode: a soft glow added on top of the sky ----------------------------------------
blob = Image.new("RGBA", (96, 96), (255, 150, 90, 0))
ImageDraw.Draw(blob).ellipse([28, 28, 68, 68], fill=(255, 150, 90, 210))
bg.asset("glow.png", png(blob.filter(ImageFilter.GaussianBlur(8))))
glow = Layer("glow", (W * 1.5, W * 1.5), (W / 2, H * 0.56), image="glow.png", blend="add", opacity=0.75)
glow.loop("transform.scale.xy", [1.0, 1.12, 1.0], 9)
glow_group = Layer("glow group", (W, H), (W / 2, H / 2), group_opacity=False).add(glow)
bg.state(glow_group, "opacity", 1.0, 0.45, 0.0)

# 3. shape layer: a ring that draws itself when the phone wakes -----------------------------
R = W * 0.36
ring = Shape("ring", (2 * R, 2 * R), (W / 2, H * 0.56), Path.arc(R, R, R - 2, -90, 270),
             stroke="1 0.86 0.7", line_width=1.6, line_cap="round")
bg.state(ring, "strokeEnd", 1.0, 1.0, 0.0, transition=Spring.critical(stiffness=40))
bg.state(ring, "transform.scale.xy", 1.0, 1.55, 0.9)
bg.state(ring, "opacity", 1.0, 0.35, 1.0)
tri = Shape("triangle", (60, 52), (W / 2, H * 0.56), Path.polygon([(30, 0), (60, 52), (0, 52)]),
            fill="1 0.86 0.7 0.18", stroke="1 0.86 0.7", line_width=1)
tri.loop("transform.rotation.z", [0, math.tau], 40)
tri_group = Layer("triangle group", (60, 52), (W / 2, H * 0.56), group_opacity=False)
tri.pos = (30, 26)
tri_group.add(tri)
bg.state(tri_group, "opacity", 1.0, 0.0, 0.0)

# 4. replicator: one pulsing dot becomes a travelling wave ----------------------------------
dot_img = Image.new("RGBA", (24, 24), (255, 220, 190, 0))
ImageDraw.Draw(dot_img).ellipse([4, 4, 20, 20], fill=(255, 220, 190, 255))
bg.asset("dot.png", png(dot_img.filter(ImageFilter.GaussianBlur(1.2))))
N = 13
step = (W - 60) / (N - 1)
wave = Replicator("wave", (W, 20), (W / 2, H * 0.80), count=N, offset=(step, 0), delay=0.14)
wave.add(Layer("dot", (8, 8), (30, 10), image="dot.png", opacity=0.25)
         .loop("opacity", [0.25, 1.0, 0.25, 0.25], 2.6, key_times=[0, 0.2, 0.45, 1])
         .loop("position.y", [10, 2, 10, 10], 2.6, key_times=[0, 0.2, 0.45, 1]))
bg.state(wave, "opacity", 1.0, 0.0, 0.0)

# 5. frame sequence: eight procedurally drawn frames ----------------------------------------
frames = []
for i in range(8):
    im = Image.new("RGBA", (int(28 * S), int(28 * S)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for j in range(8):
        a = math.tau * j / 8
        c = (im.width / 2 + math.cos(a) * im.width * 0.34, im.height / 2 + math.sin(a) * im.height * 0.34)
        r = im.width * 0.07
        d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=(255, 235, 215, 255 if j == i else 70))
    frames.append(bg.asset("spin%d.png" % i, png(im)))
spinner = Layer("spinner", (28, 28), (W / 2, H * 0.88)).frames(frames, fps=8)
bg.state(spinner, "opacity", 0.9, 0.0, 0.0)

# 6. a card: border + rounded corners + clipping, tilted in 3D, blurred on the home screen ---
# A tilted layer really leans back in space: without ``z`` its far half sinks behind the
# layers drawn at depth 0 (seen on a device), so the stage is lifted towards the viewer.
stage = TransformLayer("stage", (W, 120), (W / 2, H * 0.31), perspective=500, z=120)
card = Layer("card", (W * 0.7, 84), (W / 2, 60), color="1 1 1 0.06", corner_radius=18,
             border_width=1, border_color="1 0.86 0.7 0.55", clip=True, rotation_x=18)
card.loop("transform.rotation.y", [-0.22, 0.22, -0.22], 10)
card.add(Gradient("sheen", (W * 0.5, 200), (0, 42), ["1 1 1 0", "1 1 1 0.22", "1 1 1 0"], start=(0, 0.5), end=(1, 0.5), rotation=20)
         .loop("position.x", [-W * 0.3, W, W], 7, key_times=[0, 0.5, 1]))
card.add(Text("title", (W * 0.7, 26), (W * 0.35, 34), "tendies-builder", font_size=19, font="SFProDisplay-Semibold",
              text_color="1 0.93 0.85"))
card.add(Text("subtitle", (W * 0.7, 18), (W * 0.35, 58), "gradient · shape · text · replicator", font_size=11,
              text_color="1 0.93 0.85 0.7"))
stage.add(card)
card.filter("gaussianBlur", 0)
bg.state(card, "filters.gaussianBlur.inputRadius", 0, 9, 0)
bg.state(stage, "opacity", 1.0, 0.5, 0.0)

bg.add(sky, glow_group, ring, tri_group, wave, spinner, stage)

wp.save(out, template=template)
report = validate(out, strict=True)
print(report.text())
print(lint(out).text())
print("OK" if report.ok else "FAILED", out, "(%s, %dx%d pt @%dx)" % (DEVICES[device][2], W, H, S))
sys.exit(0 if report.ok else 1)
