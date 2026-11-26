"""Gyro - EXPERIMENTAL example of a tilt-reactive ("gyro") wallpaper.

    python examples/gyro.py [device] [output.tendies] [template.tendies]

Three depth planes of soft discs slide against each other when the phone is tilted;
the nearest plane moves the most. On the home screen the planes spread apart, in
sleep they fade out.

Gyro wallpapers are a different wallpaper type from the usual three-bundle one, and
the samples this is modelled on come from recent iOS versions. If it does not load on
your phone, pass a gyro wallpaper that does as ``template``.
"""
import io
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tendies_builder import Gradient, GyroWallpaper, Layer, lint, validate  # noqa: E402

device = sys.argv[1] if len(sys.argv) > 1 else "iphone"
out = sys.argv[2] if len(sys.argv) > 2 else "gyro.tendies"
template = sys.argv[3] if len(sys.argv) > 3 else None

wp = GyroWallpaper("Gyro Depths", device=device)
W, H = wp.width, wp.height


def disc(color, blur):
    im = Image.new("RGBA", (96, 96), tuple(color[:3]) + (0,))
    ImageDraw.Draw(im).ellipse([22, 22, 74, 74], fill=color)
    b = io.BytesIO()
    im.filter(ImageFilter.GaussianBlur(blur)).save(b, "PNG", optimize=True)
    return b.getvalue()


backdrop = Gradient("backdrop", (W, H), (W / 2, H / 2), ["0.02 0.03 0.09", "0.07 0.05 0.18", "0.16 0.07 0.20"])
wp.background.add(backdrop)
wp.state(backdrop, "opacity", 1.0, 1.0, 0.0)

rnd = random.Random(5)
#        name    colour                  blur  count  size        shift  home scale
planes = [("far", (120, 150, 255, 150), 9, 9, (40, 80), 10, 1.0),
          ("mid", (255, 170, 120, 170), 6, 7, (70, 130), 24, 1.15),
          ("near", (255, 235, 215, 200), 3, 5, (110, 190), 46, 1.35)]
for name, color, blur, count, (lo, hi), shift, home in planes:
    wp.asset(name + ".png", disc(color, blur))
    # the plane is larger than the screen so that sliding it never reveals an edge
    plane = Layer(name, (W + 2 * shift, H + 2 * shift), (W / 2, H / 2), group_opacity=False)
    for i in range(count):
        size = rnd.uniform(lo, hi)
        plane.add(Layer("%s %d" % (name, i), (size, size), (rnd.uniform(0, W + 2 * shift), rnd.uniform(H * 0.25, H + shift)),
                        image=name + ".png"))
    group = wp.floating if name == "near" else wp.background
    group.add(plane)
    wp.tilt(plane, "x", "position.x", W / 2 - shift, W / 2 + shift)        # tilt left/right slides the plane sideways
    wp.tilt(plane, "y", "position.y", H / 2 - shift, H / 2 + shift)        # tilt up/down slides it vertically
    #                                    Locked  Unlock  Sleep
    wp.state(plane, "transform.scale.xy", 1.0,   home,   0.9)
    wp.state(plane, "opacity",            1.0,   0.6,    0.0)

wp.save(out, template=template)
report = validate(out, strict=True)
print(report.text())
print(lint(out).text())
print("OK" if report.ok else "FAILED", out, "(%dx%d pt @%dx, gyro)" % (W, H, wp.scale))
sys.exit(0 if report.ok else 1)
