"""Command line interface:  python -m tendies_builder <command> ...   (or just `tendies ...`)"""
from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .archive import Tendies, pack, q, strip, unpack
from .check import lint, validate

STARTER = '''"""Starter wallpaper. Run:  python {file}"""
import io
from PIL import Image, ImageDraw, ImageFilter
from tendies_builder import Layer, Spring, Wallpaper, validate

wp = Wallpaper("{name}", device="{device}", bg="0.02 0.02 0.05")
W, H = wp.width, wp.height


def png(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


# a soft disc drawn at {scale}x so it is sharp on the device
S = {scale}
disc = Image.new("RGBA", (160 * S, 160 * S), (0, 0, 0, 0))
ImageDraw.Draw(disc).ellipse([10 * S, 10 * S, 150 * S, 150 * S], fill=(120, 180, 255, 255))
disc = disc.filter(ImageFilter.GaussianBlur(3 * S))

bg = wp.background
bg.transition = Spring.critical(stiffness=160)            # no overshoot
orb = Layer("orb", (160, 160), (W / 2, H * 0.55), image=bg.asset("disc.png", png(disc)))
orb.loop("opacity", [0.75, 1, 0.75], duration=6)          # breathing, forever
group = Layer("group", (W, H), (W / 2, H / 2), group_opacity=False).add(orb)
bg.add(group)

#                 keyPath                Locked  Unlock  Sleep
bg.state(group, "transform.scale.xy",   1.0,    1.6,    0.8)
bg.state(group, "opacity",              1.0,    0.35,   0.0)

out = wp.save("{out}")
report = validate(out, strict=True)
print(report.text())
print("OK" if report.ok else "FAILED", out)
'''


def _open(path):
    try:
        return Tendies(path)
    except Exception as e:               # noqa: BLE001
        raise SystemExit("cannot open %s: %s" % (path, e))


def cmd_inspect(a):
    t = _open(a.file)
    print("%s: %d files, top level: %s" % (os.path.basename(a.file), len(t.names), ", ".join(t.tops)))
    for wp in t.wallpapers:
        print("\n%s" % wp.dir)
        print("  name=%r  class=%s  type=%s  id=%s" % (wp.plist.get("name"), wp.plist.get("logicalScreenClass"), wp.type, wp.plist.get("identifier")))
        for role, b in wp.bundles.items():
            if b.root is None:
                print("  [%s] %s  (%s)" % (role, b.name, b.error or "no main.caml"))
                continue
            states = b.states()
            print("  [%s] %s" % (role, b.name))
            print("      states: %s" % (", ".join("%s(%d)" % (s, len(v)) for s, v in states.items()) or "none"))
            shown = 0
            for e, depth in b.layers():
                if depth > a.depth:
                    continue
                shown += 1
                if shown > a.max:
                    print("      ... (use --max to see more)")
                    break
                bits = [strip(e.tag), repr(e.get("name") or "")]
                if e.get("id"):
                    bits.append("id=" + e.get("id"))
                bd = (e.get("bounds") or "").split()
                if len(bd) == 4:
                    bits.append("%sx%s @ %s" % (bd[2], bd[3], (e.get("position") or "?").replace(" ", ",")))
                c = e.find(q("contents"))
                if c is not None and c.get("src"):
                    bits.append(c.get("src"))
                an = e.find(q("animations"))
                if an is not None:
                    bits.append("loops: " + ",".join(x.get("keyPath") or "?" for x in an))
                print("      " + "  " * depth + " ".join(bits))
    return 0


def cmd_validate(a):
    rc = 0
    for f in a.files:
        r = validate(f, strict=a.strict)
        print("%s: %s" % (f, "OK" if r.ok else "FAILED"))
        if a.verbose or not r.ok or r.warnings:
            print(r.text())
        rc |= 0 if r.ok else 1
    return rc


def cmd_lint(a):
    r = lint(_open(a.file))
    print(r.text())
    print("%d suggestion(s)" % len(r.warnings))
    return 0


def cmd_preview(a):
    try:
        from . import preview
    except ImportError:
        raise SystemExit("preview needs Pillow and NumPy:  pip install pillow numpy")
    if a.gif:
        out, n, skipped = preview.gif(a.file, a.gif, fps=a.fps, scale=a.scale or 1, clock=not a.no_clock,
                                      appearance=a.appearance)
        print("%s (%d frames)" % (out, n))
    else:
        try:
            tilt = tuple(float(x) for x in a.tilt.split(","))
            assert len(tilt) == 2
        except (ValueError, AssertionError):
            raise SystemExit("--tilt needs two numbers between -1 and 1, e.g. --tilt 0.5,-0.3")
        out, skipped = preview.stills(a.file, a.out, t=a.time, scale=a.scale, clock=a.clock, tilt=tilt)
        print("\n".join(out))
    if skipped:
        print("not drawn by the preview renderer: " + ", ".join(sorted(skipped)))
    return 0


def cmd_unpack(a):
    print("%d files -> %s" % (unpack(a.file, a.dir), a.dir))
    return 0


def cmd_pack(a):
    n = pack(a.dir, a.file)
    r = validate(a.file)
    print("%d files -> %s (%s)" % (n, a.file, "valid" if r.ok else "INVALID"))
    if not r.ok or r.warnings:
        print(r.text())
    return 0 if r.ok else 1


def cmd_new(a):
    from .model import DEVICES
    if os.path.exists(a.file):
        raise SystemExit("%s already exists" % a.file)
    scale = 2 if "@2x" in DEVICES[a.device][2] else 3
    name = os.path.splitext(os.path.basename(a.file))[0]
    with open(a.file, "w", encoding="utf-8") as f:
        f.write(STARTER.format(file=a.file, name=name, device=a.device, scale=scale, out=name + ".tendies"))
    print("wrote %s - run it with: python %s" % (a.file, a.file))
    return 0


def main(argv=None):
    from .model import DEVICES
    p = argparse.ArgumentParser(prog="tendies", description="Build, inspect, check and preview .tendies wallpapers.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("inspect", help="print the structure of an archive")
    s.add_argument("file")
    s.add_argument("--depth", type=int, default=3)
    s.add_argument("--max", type=int, default=40, help="max layers listed per bundle")
    s.set_defaults(fn=cmd_inspect)

    s = sub.add_parser("validate", help="check structure, XML, assets and states")
    s.add_argument("files", nargs="+")
    s.add_argument("--strict", action="store_true", help="treat warnings as errors")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_validate)

    s = sub.add_parser("lint", help="estimate rendering cost and suggest optimisations")
    s.add_argument("file")
    s.set_defaults(fn=cmd_lint)

    s = sub.add_parser("preview", help="render PNG stills per state, or an animated GIF")
    s.add_argument("file")
    s.add_argument("-o", "--out", default="preview", help="output folder for stills")
    s.add_argument("--gif", metavar="FILE", help="write an animated GIF (Sleep -> Locked -> Unlock -> Locked)")
    s.add_argument("--time", type=float, default=3.0, help="time in seconds at which loops are sampled")
    s.add_argument("--scale", type=float, help="pixels per point (default: device scale, 1 for GIF)")
    s.add_argument("--fps", type=int, default=15)
    s.add_argument("--clock", action="store_true", help="draw a stand-in lock screen clock on stills")
    s.add_argument("--no-clock", action="store_true", help="omit the stand-in clock in the GIF")
    s.add_argument("--tilt", default="0,0", metavar="X,Y", help="stills of gyro wallpapers: device tilt, each -1..1")
    s.add_argument("--appearance", choices=("light", "dark"),
                   help="GIF: show only this appearance (default: light, then dark if the wallpaper has both)")
    s.set_defaults(fn=cmd_preview)

    s = sub.add_parser("unpack", help="extract an archive into a folder")
    s.add_argument("file")
    s.add_argument("dir")
    s.set_defaults(fn=cmd_unpack)

    s = sub.add_parser("pack", help="zip a folder (containing descriptors/) into a .tendies")
    s.add_argument("dir")
    s.add_argument("file")
    s.set_defaults(fn=cmd_pack)

    s = sub.add_parser("new", help="write a starter build script")
    s.add_argument("file", help="e.g. my_wallpaper.py")
    s.add_argument("--device", default="iphone", choices=sorted(DEVICES))
    s.set_defaults(fn=cmd_new)

    a = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
