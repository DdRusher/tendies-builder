"""Layer types, filters, blend modes, frame sequences, the Apple state scheme and gyro wallpapers."""
import math
import os
import plistlib
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tendies_builder import (Gradient, GyroWallpaper, Layer, LiquidGlass, Path, Replicator, Shape, Tendies, Text,  # noqa: E402
                             TransformLayer, Wallpaper, color_matrix, lint, validate)
from tendies_builder.model import NS  # noqa: E402
from test_builder import tiny_png  # noqa: E402


def q(tag):
    return "{%s}%s" % (NS, tag)


def root_of(doc):
    return ET.fromstring(doc.caml())[0]


def find(root, name):
    return next(e for e in root.iter() if e.get("name") == name)


def new(tmp_path, **kw):
    wp = Wallpaper("Feat", device="iphone-se", **kw)
    return wp, wp.background, str(tmp_path / "f.tendies")


def test_gradient(tmp_path):
    wp, bg, out = new(tmp_path)
    g = Gradient("g", (375, 667), (187.5, 333.5), ["1 0 0", "0 0 1 0.5"], kind="radial", start=(0.5, 0.5), end=(1, 1), locations=[0, 1])
    g.loop("colors", [["1 0 0", "0 0 1"], ["0 1 0", "1 1 0"]], 5)
    bg.add(g)
    e = find(root_of(bg), "g")
    assert e.tag == q("CAGradientLayer") and e.get("startPoint") == "0.5 0.5" and e.get("endPoint") == "1 1"
    cols = list(e.find(q("colors")))
    assert [c.get("value") for c in cols] == ["1 0 0", "0 0 1"] and cols[1].get("opacity") == "0.5"
    assert e.find(q("type")).get("value") == "radial" and len(e.find(q("locations"))) == 2
    vals = e.find(q("animations"))[0].find(q("values"))
    assert [v.tag for v in vals] == [q("NSArray")] * 2 and len(vals[0]) == 2
    with pytest.raises(ValueError):
        g2 = Gradient("x", (1, 1), (0, 0), ["1 0 0", "0 0 1"])
        g2.loop("colors", [["1 0 0"], ["0 0 1"]], 2)             # wrong number of stops
    with pytest.raises(ValueError):
        Gradient("x", (1, 1), (0, 0), ["1 0 0"])
    wp.save(out)
    assert validate(out, strict=True).ok


def test_text_and_shape(tmp_path):
    wp, bg, out = new(tmp_path)
    bg.add(Text("t", (200, 30), (100, 100), 'a "quoted" <b>', font_size=20, text_color="1 0.5 0", align="right"))
    s = Shape("s", (100, 100), (200, 300), Path.ellipse(50, 50, 40), fill="1 1 1 0.5", stroke="1 0 0", line_width=3, line_cap="round")
    bg.add(s)
    bg.state(s, "strokeEnd", 1, 1, 0)
    r = root_of(bg)
    t = find(r, "t")
    assert t.tag == q("CATextLayer") and t.get("fontSize") == "20" and t.get("alignmentMode") == "right"
    assert t.get("contentsFormat") == "AutomaticAppKit" and t.find(q("string")).get("value") == 'a "quoted" <b>'
    e = find(r, "s")
    assert e.tag == q("CAShapeLayer") and e.get("lineCap") == "round" and e.get("lineWidth") == "3"
    assert e.get("path").startswith("90 50 m ") and e.get("path").endswith(" h") and e.get("path").count(" c") == 4
    assert e.find(q("fillColor")).get("opacity") == "0.5" and e.find(q("strokeColor")).get("value") == "1 0 0"
    assert Path.rect(0, 0, 10, 5).caml() == "0 0 m 10 0 l 10 5 l 0 5 l h"
    arc = Path.arc(0, 0, 10, 0, 90).ops
    assert arc[0] == ("m", 10.0, 0.0) and abs(arc[-1][5]) < 1e-9 and abs(arc[-1][6] - 10) < 1e-9
    with pytest.raises(ValueError):
        Shape("bad", (1, 1), (0, 0), Path())
    wp.save(out)
    assert validate(out, strict=True).ok


def test_replicator_transform_and_layer_options(tmp_path):
    wp, bg, out = new(tmp_path)
    rep = Replicator("rep", (300, 20), (187, 500), count=5, offset=(40, 0), rotation_step=10, delay=0.2, alpha_offset=-0.1)
    rep.add(Layer("unit", (8, 8), (10, 10), color="1 1 1"))
    stage = TransformLayer("stage", (300, 100), (187, 200), perspective=500)
    card = Layer("card", (200, 80), (150, 50), color="0.2 0.2 0.2 0.5", corner_radius=12, border_width=2, border_color="1 1 1 0.4",
                 clip=True, blend="add", rotation_x=20, rotation_y=-10)
    card.filter("gaussianBlur", 4).filter("colorSaturate", 1.5)
    stage.add(card)
    bg.add(rep, stage)
    bg.state(card, "filters.gaussianBlur.inputRadius", 0, 8, 0)
    bg.state(card, "backgroundColor", "0.2 0.2 0.2", "1 0 0", "0 0 0")
    r = root_of(bg)
    e = find(r, "rep")
    assert e.tag == q("CAReplicatorLayer") and e.get("instanceCount") == "5" and e.get("instanceDelay") == "0.2"
    assert e.get("instanceTransform") == "translate(40, 0, 0) rotate(10deg)" and e.get("instanceAlphaOffset") == "-0.1"
    assert find(r, "stage").tag == q("CATransformLayer") and find(r, "stage").get("sublayerTransform") == "perspective(500)"
    c = find(r, "card")
    assert c.get("borderWidth") == "2" and c.get("masksToBounds") == "1" and c.get("cornerRadius") == "12"
    assert c.get("transform") == "rotate(-10deg, 0, 1, 0) rotate(20deg, 1, 0, 0)"
    assert c.find(q("backgroundColor")).get("value") == "0.2 0.2 0.2" and c.find(q("backgroundColor")).get("opacity") == "0.5"
    assert c.find(q("borderColor")).get("opacity") == "0.4"
    assert c.find(q("compositingFilter")).get("filter") == "plusL"
    fl = list(c.find(q("filters")))
    assert [(f.get("filter"), f.get("inputRadius"), f.get("inputAmount")) for f in fl] == [("gaussianBlur", "4", None), ("colorSaturate", None, "1.5")]
    st = r.find(q("states"))[0]
    kinds = {v.get("keyPath"): v.find(q("value")).get("type") for v in st.iter(q("LKStateSetValue"))}
    assert kinds == {"filters.gaussianBlur.inputRadius": "integer", "backgroundColor": "CGColor"}
    with pytest.raises(ValueError):
        card.filter("gaussianBlur", 1)                           # twice
    with pytest.raises(ValueError):
        Layer("x", (1, 1), (0, 0)).filter("nope", 1)
    with pytest.raises(ValueError):
        bg.state(card, "backgroundColor", 1, 2, 3)               # colours, not numbers
    with pytest.raises(ValueError):
        bg.state(card, "opacity", "1 0 0", 1, 1)
    plain = Layer("plain", (1, 1), (0, 0))
    bg.add(plain)
    bg.state(plain, "filters.colorContrast.inputAmount", 1, 2, 1)
    with pytest.raises(ValueError):
        bg.caml()                                                # the layer has no such filter
    del bg.layers[-1]
    for s in bg.overrides.values():
        s.pop((plain.id, "filters.colorContrast.inputAmount"))
    wp.save(out)
    rep_ = validate(out, strict=True)
    assert rep_.ok, rep_.text()
    assert any("constant blur" in w for w in lint(out).warnings) is False      # the radius is state-driven
    assert any("animates a blur radius" in i for i in lint(out).info)


def test_frames_and_colour_loop(tmp_path):
    wp, bg, out = new(tmp_path)
    names = [bg.asset("f%d.png" % i, tiny_png()) for i in range(4)]
    bg.asset("unused.png", tiny_png())
    l = Layer("anim", (20, 20), (50, 50)).frames(names, fps=8, autoreverses=True)
    box = Layer("box", (20, 20), (90, 50), color="1 0 0").loop("backgroundColor", ["1 0 0", "0 0 1", "1 0 0"], 6)
    bg.add(l, box)
    r = root_of(bg)
    a = find(r, "anim").find(q("animations"))[0]
    assert a.get("keyPath") == "contents" and a.get("duration") == "0.5" and a.get("autoreverses") == "1"
    assert [v.get("src") for v in a.find(q("values"))] == ["assets/f%d.png" % i for i in range(4)]
    assert find(r, "anim").find(q("contents")).get("src") == "assets/f0.png"
    vals = find(r, "box").find(q("animations"))[0].find(q("values"))
    assert [v.tag for v in vals] == [q("CGColor")] * 3
    with pytest.raises(ValueError):
        Layer("x", (1, 1), (0, 0)).frames(names)                 # neither duration nor fps
    with pytest.raises(ValueError):
        Layer("x", (1, 1), (0, 0)).loop("backgroundColor", [0, 1], 2)
    with pytest.raises(ValueError):
        Layer("x", (1, 1), (0, 0)).loop("opacity", ["1 0 0", "0 0 1"], 2)
    wp.save(out)
    assert validate(out, strict=True).ok
    files = Tendies(out).names
    assert sum("/assets/f" in n for n in files) == 4 and not any("unused" in n for n in files)


def test_apple_state_scheme(tmp_path):
    wp, bg, out = new(tmp_path, states="apple")
    l = Layer("l", (10, 10), (5, 5), color="1 1 1")
    bg.add(l)
    bg.state(l, "opacity", 1, 0.5, 0)
    wp.save(out)
    w = Tendies(out).wallpapers[0]
    st = w.bundles["Background"].states()
    assert len(st) == 12 and list(st)[:3] == ["Sleep PortraitUp", "Lock PortraitUp", "Home PortraitUp"]
    assert float(st["Home LandscapeLeft"][(l.id, "opacity")]) == 0.5
    assert len(w.bundles["Background"].transitions()) == 24 and w.plist["appearanceAware"] is False
    assert validate(out, strict=True).ok

    bg.state(l, "opacity", 1, 0.5, 0, dark=(0.8, 0.4, 0))
    wp.save(out)
    w = Tendies(out).wallpapers[0]
    st = w.bundles["Background"].states()
    assert len(st) == 24 and "Lock PortraitDown Dark" in st and w.plist["appearanceAware"] is True
    assert float(st["Lock PortraitUp Dark"][(l.id, "opacity")]) == 0.8 and float(st["Lock PortraitUp Light"][(l.id, "opacity")]) == 1
    r = validate(out, strict=True)
    assert r.ok, r.text()

    plain = str(tmp_path / "plain.tendies")
    Wallpaper("Plain", device="iphone-se").save(plain)
    wp.save(out, template=plain)                                              # the template's flag follows the scheme
    assert Tendies(out).wallpapers[0].plist["appearanceAware"] is True

    wp2 = Wallpaper("Feat", device="iphone-se", appearance_aware=True)       # CAPlayground names, flag forced on
    wp2.background.add(l)
    wp2.background.state(l, "opacity", 1, 0.5, 0, dark=(0.8, 0.4, 0))
    wp2.save(out)
    w = Tendies(out).wallpapers[0]
    assert "Locked Dark" in w.bundles["Background"].states() and w.plist["appearanceAware"] is True
    with pytest.raises(ValueError):
        Wallpaper("x", states="nope")


def make_gyro(tmp_path):
    wp = GyroWallpaper("Gyro Test", device="iphone-se")
    wp.asset("dot.png", tiny_png())
    back = Layer("back", (375, 667), (187.5, 333.5), color="0 0 0.3")
    plane = Layer("plane", (415, 707), (187.5, 333.5)).add(Layer("dot", (40, 40), (207, 353), image="dot.png"))
    wp.background.add(back)
    wp.floating.add(plane)
    wp.tilt(plane, "x", "position.x", 167.5, 207.5)
    wp.state(plane, "opacity", 1, 0.5, 0)
    out = str(tmp_path / "g.tendies")
    wp.save(out)
    return wp, plane, out


def test_gyro_wallpaper(tmp_path):
    wp, plane, out = make_gyro(tmp_path)
    r = validate(out, strict=True)
    assert r.ok, r.text()
    w = Tendies(out).wallpapers[0]
    assert w.type == "ParameterizedCA" and w.plist["wantsDeviceMotion"] is True and w.plist["logicalScreenClass"] == "any"
    assert list(w.bundles) == ["Wallpaper"] and w.size == (750.0, 1334.0)
    root = w.bundles["Wallpaper"].root
    assert root.get("geometryFlipped") is None
    groups = list(root.find(q("sublayers")))
    assert [g.get("name") for g in groups] == ["BACKGROUND", "FLOATING"] and groups[0].tag == q("CATransformLayer")
    canvas = groups[1].find(q("sublayers"))[0]
    assert canvas.get("geometryFlipped") == "1" and canvas.get("transform") == "scale(2, 2, 1)" and canvas.get("bounds") == "0 0 375 667"
    style = root.find(q("style"))
    par = style.find(q("wallpaperParallaxGroups"))[0]
    assert {c.tag.split("}")[1]: c.get("value") for c in par} == {
        "axis": "x", "image": "null", "keyPath": "position.x", "layerName": "plane", "mapMaxTo": "207.5", "mapMinTo": "167.5", "view": "Floating"}
    prop = style.find(q("wallpaperPropertyGroups"))[0]
    assert prop.find(q("v_lock")).get("value") == "1" and prop.find(q("v_home")).get("value") == "0.5" and prop.find(q("view")).get("value") == "Floating"
    assert len(root.find(q("states"))) == 0
    with pytest.raises(ValueError):
        wp.tilt(Layer("stranger", (1, 1), (0, 0)), "x", "position.x", 0, 1)   # not added yet
    with pytest.raises(ValueError):
        wp.tilt(plane, "z", "position.x", 0, 1)
    wp.background.add(Layer("plane", (1, 1), (0, 0)))                         # duplicate name
    with pytest.raises(ValueError):
        wp.caml()
    with pytest.raises(ValueError):                                           # a normal wallpaper is not a gyro template
        from test_builder import make
        _, plain = make(tmp_path)
        del wp.background.children[-1]
        wp.save(str(tmp_path / "x.tendies"), template=plain)
    wp.save(str(tmp_path / "g2.tendies"), template=out)                       # a gyro template works
    assert validate(str(tmp_path / "g2.tendies"), strict=True).ok


def test_preview_features(tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("numpy")
    from tendies_builder import preview
    wp, bg, out = new(tmp_path)
    bg.add(Gradient("g", (375, 667), (187.5, 333.5), ["1 0 0", "0 0 1"]))                      # red at the top, blue at the bottom
    bg.add(Shape("s", (100, 100), (187.5, 333.5), Path.rect(0, 0, 100, 100), fill="0 1 0"))
    bg.add(Replicator("rep", (375, 20), (187.5, 600), count=3, offset=(100, 0)).add(Layer("unit", (20, 20), (60, 10), color="1 1 1")))
    card = Layer("card", (100, 40), (187.5, 100), color="1 1 1", border_width=4, border_color="0 0 0")
    bg.add(card)
    blurred = Layer("blurred", (40, 40), (60, 200), color="1 1 1").filter("gaussianBlur", 6)
    glow = Layer("glow", (40, 40), (320, 200), color="0 0.5 0", blend="add")
    bg.add(blurred, glow)
    bg.add(Text("t", (200, 40), (187.5, 480), "Hi", font_size=30, text_color="1 1 1"))
    wp.save(out)
    r = preview.Renderer(out, scale=1)
    im = r.render("Locked")
    top, bottom = im.getpixel((5, 3)), im.getpixel((5, 663))
    assert top[0] > 240 and top[2] < 15 and bottom[2] > 240 and bottom[0] < 15                 # gradient direction
    assert im.getpixel((187, 333)) == (0, 255, 0)                                               # shape fill
    assert [im.getpixel((x, 600)) for x in (60, 160, 260)] == [(255, 255, 255)] * 3             # three replicated copies
    assert im.getpixel((187, 100)) == (255, 255, 255) and im.getpixel((139, 100)) == (0, 0, 0)  # border
    assert 0 < im.getpixel((36, 200))[1] - im.getpixel((36, 260))[1] < 200                      # blur spills outside the layer
    g = im.getpixel((320, 200))
    assert g[1] > im.getpixel((300, 170))[1] + 100 and g[0] > 100                               # additive: brighter, keeps the red
    assert "exact fonts (text is drawn with a fallback font)" in r.skipped
    box = im.crop((90, 460, 290, 500))
    assert box.getextrema()[1][1] > 200                                                         # some text was drawn

    _, _, gyro = make_gyro(tmp_path)
    r = preview.Renderer(gyro, scale=1)
    assert r.is_gyro and (r.W, r.H) == (375, 667)
    left, right = r.render("Locked", tilt=(-1, 0)), r.render("Locked", tilt=(1, 0))
    assert left.tobytes() != right.tobytes()                                                    # tilt moves the plane
    assert r.render("Sleep").getpixel((100, 180)) == r.render("Sleep", tilt=(1, 0)).getpixel((100, 180))   # faded out in sleep


def test_examples_build(tmp_path):
    pytest.importorskip("PIL")
    env = dict(os.environ, PYTHONPATH=ROOT)
    for name in ("showcase", "gyro", "daynight"):
        out = str(tmp_path / (name + ".tendies"))
        p = subprocess.run([sys.executable, os.path.join(ROOT, "examples", name + ".py"), "iphone-se", out],
                           env=env, capture_output=True, text=True)
        assert p.returncode == 0, p.stdout + p.stderr
        assert validate(out, strict=True).ok
    assert math.isclose(plistlib.loads(Tendies(str(tmp_path / "gyro.tendies")).read(
        [n for n in Tendies(str(tmp_path / "gyro.tendies")).names if n.endswith("Wallpaper.plist")][0]))["contentVersion"], 1.07)


def test_liquid_glass_and_sepia(tmp_path):
    wp, bg, out = new(tmp_path)
    photo = Layer("photo", (375, 667), (187.5, 333.5), color="0.3 0.2 0.5").filter("CISepiaTone", 0.6)
    glass = LiquidGlass("glass", (240, 120), (187.5, 400), corner_radius=30)
    bg.add(photo, glass)
    bg.state(glass, "position.y", 400, 520, 400)
    with pytest.raises(ValueError):
        glass.add(Layer("x", (1, 1), (0, 0)))
    with pytest.raises(ValueError):
        bg.state(photo, "filters.CISepiaTone.inputIntensity", 0, 1, 0)
    r = root_of(bg)
    g = find(r, "glass")
    assert g.tag == q("CABackdropLayer") and g.get("caplayKind") == "liquidGlass" and g.get("cornerRadius") == "30"
    f = g.find(q("filters"))[0]
    assert f.get("filter") == "displacementMap" and f.get("inputSourceSublayerName") == "sdfLayer" and f.get("inputAmount") == "-80"
    sdf = g.find(q("sublayers"))[0]
    assert sdf.tag == q("CASDFLayer") and sdf.get("name") == "sdfLayer" and sdf.get("id") == g.get("id") + "_sdfLayer"
    assert sdf.find(q("effect")).get("type") == "CASDFGlassDisplacementEffect"
    el = sdf.find(q("sublayers"))[0]
    assert el.tag == q("CASDFElementLayer") and el.get("cornerRadius") == "30" and el.get("bounds") == "0 0 240 120"
    sep = find(r, "photo").find(q("filters"))[0]
    assert sep.tag == q("CIFilter") and sep.find(q("inputIntensity")).get("value") == "0.6"
    wp.save(out)
    assert validate(out, strict=True).ok
    assert any("iOS 26" in line for line in lint(out).info)
    from tendies_builder.preview import Renderer
    rd = Renderer(out, scale=1)
    assert rd.render("Locked", 0).size[0] > 0 and "glass refraction" in rd.skipped


def test_mask_and_color_matrix(tmp_path):
    wp, bg, out = new(tmp_path)
    lum = (0.2, 0.7, 0.1)
    grey = Layer("grey", (375, 667), (187.5, 333.5), color="1 0 0").filter("colorMatrix", color_matrix(lum, lum, lum))
    hole = Shape("hole", (200, 200), (187.5, 333.5), Path.ellipse(100, 100, 100), fill="1 1 1")
    blue = Layer("blue", (375, 667), (187.5, 333.5), color="0 0 1").mask(hole)
    bg.add(grey, blue)
    bg.state(hole, "transform.scale.xy", 1.0, 4.0, 0.0)             # a mask is a state target like any layer
    assert color_matrix() == [1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0]
    with pytest.raises(ValueError):
        Layer("x", (1, 1), (0, 0)).filter("colorMatrix", [1, 2, 3])
    with pytest.raises(ValueError):
        Layer("y", (1, 1), (0, 0)).mask(Layer("m", (1, 1), (0, 0)).add(Layer("c", (1, 1), (0, 0))))
    r = root_of(bg)
    b = find(r, "blue")
    mk = b.find(q("mask"))
    assert mk is not None and mk.get("type") == "CAShapeLayer" and mk.get("name") == "hole" and mk.get("path")
    assert mk.get("id") and list(b).index(mk) == 1                  # after backgroundColor, before anything else
    f = find(r, "grey").find(q("filters"))[0]
    assert f.get("filter") == "colorMatrix" and f.get("inputColorMatrix").startswith("matrix(0.2 0.7 0.1 0 0 ")
    wp.save(out)
    assert validate(out, strict=True).ok
    assert any("masked" in line for line in lint(out).info)
    from tendies_builder.preview import Renderer
    rd = Renderer(out, scale=1)
    im = rd.render("Locked", 0).convert("RGB")
    cr, cg, cb = im.getpixel((187, 333))                             # inside the hole: the blue copy
    er, eg, eb = im.getpixel((20, 20))                               # outside: red turned grey (0.2)
    assert cb > 200 and cr < 30
    assert abs(er - 51) <= 3 and abs(er - eg) <= 2 and abs(er - eb) <= 2
    im = rd.render("Unlock", 0).convert("RGB")
    assert im.getpixel((20, 20))[2] > 200                            # the mask has grown over the corner
