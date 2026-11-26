import os
import plistlib
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from tendies_builder import Emitter, Layer, Spring, Tendies, Wallpaper, lint, pack, unpack, validate  # noqa: E402
from tendies_builder.check import image_size  # noqa: E402
from tendies_builder.model import NS, bake_phase  # noqa: E402


def q(tag):
    return "{%s}%s" % (NS, tag)


def tiny_png(w=4, h=4):
    """A valid PNG without needing Pillow."""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\xff\x80\x40\xff" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def make(tmp_path):
    wp = Wallpaper("Test Wall", device="iphone-se")
    bg = wp.background
    dot = bg.asset("dot.png", tiny_png())
    child = Layer("dot", (20, 20), (100, 100), image=dot).loop("opacity", [0.2, 1, 0.2], 4, offset=1.3)
    group = Layer("group", (375, 667), (187.5, 333.5), group_opacity=False).add(child)
    bg.add(group)
    bg.state(group, "opacity", 1, 0.5, 0)
    bg.state(group, "transform.scale.xy", 1, 1.5, 0.9, transition=Spring.critical(delay=0.1))
    out = str(tmp_path / "t.tendies")
    wp.save(out)
    return wp, out


def test_build_is_strictly_valid(tmp_path):
    _, out = make(tmp_path)
    r = validate(out, strict=True)
    assert r.ok, r.text()


def test_descriptor_layout(tmp_path):
    wp, out = make(tmp_path)
    z = zipfile.ZipFile(out)
    names = z.namelist()
    base = "descriptors/%s/" % wp.uuid
    assert z.read(base + "com.apple.posterkit.role.identifier") == b"PRPosterRoleLockScreen"
    assert z.read(base + "com.apple.posterkit.provider.descriptor.identifier") == str(wp.identifier).encode()
    assert plistlib.loads(z.read(base + "providerInfo.plist"))["$archiver"] == "NSKeyedArchiver"
    wdir = [n for n in names if n.endswith(".wallpaper/")][0]
    plist = plistlib.loads(z.read(wdir + "Wallpaper.plist"))
    assert plist["logicalScreenClass"] == "375w-667h@2x~iphone" and plist["identifier"] == wp.identifier
    asset = plist["assets"]["lockAndHome"]["default"]
    assert asset["type"] == "LayeredAnimation"
    for key in ("backgroundAnimationFileName", "floatingAnimationFileNameKey", "foregroundAnimationFileName"):
        assert wdir + asset[key] + "/main.caml" in names
    ui_path = "/".join(wdir.rstrip("/").split("/")[:-1]) + "/com.apple.posterkit.provider.contents.userInfo"
    ui = plistlib.loads(z.read(ui_path))
    assert ui["wallpaperRepresentingFileName"] == wdir.rstrip("/").split("/")[-1]


def test_caml_shape(tmp_path):
    wp, _ = make(tmp_path)
    root = ET.fromstring(wp.background.caml())[0]
    assert root.get("geometryFlipped") == "1" and root.get("bounds") == "0 0 375 667"
    states = root.find(q("states"))
    assert [s.get("name") for s in states] == ["Locked", "Unlock", "Sleep"]
    keys = [{(v.get("targetId"), v.get("keyPath")) for v in s.iter(q("LKStateSetValue"))} for s in states]
    assert keys[0] == keys[1] == keys[2] and len(keys[0]) == 2
    trs = root.find(q("stateTransitions"))
    assert len(trs) == 6
    for t in trs:
        assert {(e.get("targetId"), e.get("key")) for e in t.iter(q("LKStateTransitionElement"))} == keys[0]
    delayed = [a for a in trs.iter(q("animation")) if a.get("beginTime") == "0.1"]
    assert len(delayed) == 6 and all(a.get("keyPath") == "transform.scale.xy" for a in delayed)
    loop = root.find(".//" + q("animations"))[0]
    assert loop.get("repeatCount") == "inf" and loop.get("timeOffset") is None
    kts = [float(k.get("value")) for k in loop.find(q("keyTimes"))]
    assert kts[0] == 0 and kts[-1] == 1 and kts == sorted(kts)


def test_bake_phase_preserves_the_curve():
    kts, vals = [0, 0.25, 0.75, 1], [0, 1, 1, 0]
    k2, v2 = bake_phase(kts, vals, 0.4)

    def f(ks, vs, t):
        for i in range(len(ks) - 1):
            if ks[i] <= t <= ks[i + 1] and ks[i + 1] > ks[i]:
                return vs[i] + (vs[i + 1] - vs[i]) * (t - ks[i]) / (ks[i + 1] - ks[i])
        return vs[-1]
    for i in range(50):
        t = i / 50
        assert abs(f(k2, v2, t) - f(kts, vals, (t + 0.4) % 1)) < 1e-3


def test_model_rejects_mistakes():
    wp = Wallpaper("x", device="iphone")
    layer = Layer("a", (10, 10), (0, 0)).loop("opacity", [0, 1], 2)
    with pytest.raises(ValueError):
        wp.background.state(layer, "opacity", 1, 0, 0)          # loop and state on the same property
    with pytest.raises(ValueError):
        wp.background.state(layer, "filters.blur", 1, 0, 0)      # unknown keyPath
    with pytest.raises(ValueError):
        layer.loop("opacity", [0, 1], 2)                         # second loop on the same keyPath
    wp.background.add(Layer("img", (10, 10), (0, 0), image="missing.png"))
    with pytest.raises(ValueError):
        wp.background.caml()


def test_spring_critical_does_not_overshoot():
    s = Spring.critical(stiffness=120, mass=2)
    assert abs(s.damping - 30.98) < 0.01
    xs = [s.progress(i * 0.02) for i in range(1, 80)]
    assert max(xs) <= 1.0001 and xs == sorted(xs)
    assert s.settling_time() <= s.duration


def test_emitter_serializes(tmp_path):
    wp = Wallpaper("p", device="iphone")
    fl = wp.floating
    fl.asset("d.png", tiny_png())
    fl.add(Emitter("snow", (390, 10), (195, -5), cells=[
        {"image": "d.png", "birthRate": 3, "lifetime": 12, "velocity": 30, "emissionLongitude": 1.5708}]))
    out = str(tmp_path / "p.tendies")
    wp.save(out)
    assert validate(out, strict=True).ok
    assert 'emitterPosition="195 5"' in wp.floating.caml()


def test_roundtrip_unpack_pack(tmp_path):
    _, out = make(tmp_path)
    d = str(tmp_path / "un")
    n = unpack(out, d)
    out2 = str(tmp_path / "re.tendies")
    assert pack(d, out2) == n
    a, b = Tendies(out), Tendies(out2)
    assert a.names == b.names and all(a.read(x) == b.read(x) for x in a.names)


def test_validate_catches_damage(tmp_path):
    _, out = make(tmp_path)
    d = str(tmp_path / "un")
    unpack(out, d)
    t = Tendies(d)
    asset = [n for n in t.names if n.endswith("dot.png")][0]
    os.remove(os.path.join(d, asset))
    r = validate(d, strict=True)
    assert not r.ok and any("missing asset" in e for e in r.errors)
    caml = [n for n in t.names if "Background" in n and n.endswith("main.caml")][0]
    with open(os.path.join(d, caml), "w") as f:
        f.write("<caml><oops></caml>")
    assert any("well-formed" in e for e in validate(d).errors)


def test_lint_flags_oversized_images_and_groups(tmp_path):
    wp = Wallpaper("l", device="iphone")
    bg = wp.background
    big = bg.asset("big.png", tiny_png(1200, 1200))
    g = Layer("g", (390, 844), (195, 422)).add(Layer("a", (50, 50), (100, 100), image=big),
                                              Layer("b", (50, 50), (120, 120), image=big))
    bg.add(g)
    bg.state(g, "opacity", 1, 0.5, 0)
    out = str(tmp_path / "l.tendies")
    wp.save(out)
    w = lint(out).warnings
    assert any("never needs more than" in x for x in w) and any("allowsGroupOpacity" in x for x in w)


def test_image_size():
    assert tuple(image_size(tiny_png(7, 9))) == (7, 9)
    assert image_size(b"not an image") is None


def test_preview_and_example(tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("numpy")
    from PIL import Image

    from tendies_builder import preview
    out = str(tmp_path / "orbit.tendies")
    env = dict(os.environ, PYTHONPATH=ROOT)
    subprocess.run([sys.executable, os.path.join(ROOT, "examples", "orbit.py"), "iphone-se", out],
                   check=True, env=env, capture_output=True)
    files, skipped = preview.stills(out, str(tmp_path / "prev"), scale=1)
    assert len(files) == 3 and not skipped
    locked, sleep = Image.open(files[0]), Image.open(files[2])
    assert locked.size == (375, 667)
    assert locked.getextrema()[0][1] > 150 and sleep.getextrema()[0][1] < 40      # the sleep state is dark
    r = preview.Renderer(out, scale=1)
    mid = r.render("Unlock", 1.0, prev="Locked", dt=0.3)
    assert mid.tobytes() not in (r.render("Locked", 1.0).tobytes(), r.render("Unlock", 1.0).tobytes())


def make_dark(tmp_path):
    wp = Wallpaper("Dark Test", device="iphone-se")
    bg = wp.background
    day = Layer("day", (375, 667), (187.5, 333.5), color="1 1 1")
    night = Layer("night", (375, 667), (187.5, 333.5), color="0 0 0.4")
    bg.add(day, night)
    bg.state(day, "opacity", 1, 1, 0, dark=(0, 0, 0))
    bg.state(night, "opacity", 0, 0, 0, dark=(1, 1, 0))
    bg.state(day, "transform.scale.xy", 1, 1.2, 1)             # no dark= : same in both
    out = str(tmp_path / "d.tendies")
    wp.save(out)
    return wp, out


def test_dark_appearance_states(tmp_path):
    wp, out = make_dark(tmp_path)
    assert wp.background.appearance_aware and not wp.floating.appearance_aware
    r = validate(out, strict=True)
    assert r.ok and not r.warnings, r.text()
    w = Tendies(out).wallpapers[0]
    st = w.bundles["Background"].states()
    assert list(st) == ["Locked Light", "Unlock Light", "Sleep Light", "Locked Dark", "Unlock Dark", "Sleep Dark"]
    assert all(len(v) == 3 for v in st.values())                # every state lists every property
    day = next(k for k in st["Locked Light"] if k[1] == "opacity")
    assert float(st["Locked Light"][day]) == 1 and float(st["Locked Dark"][day]) == 0
    scale = next(k for k in st["Unlock Light"] if k[1] == "transform.scale.xy")
    assert float(st["Unlock Light"][scale]) == float(st["Unlock Dark"][scale]) == 1.2
    trs = w.bundles["Background"].transitions()
    assert len(trs) == 12 and all(len(d) == 3 for _, _, d in trs)
    assert ("*", "Unlock Dark") in [(f, t) for f, t, _ in trs]
    assert list(w.bundles["Floating"].states()) == ["Locked", "Unlock", "Sleep"]   # untouched bundle stays plain
    with pytest.raises(ValueError):
        wp.background.state(wp.background.layers[0], "position.x", 1, 2, 3, dark=(1, 2))
    # dropping the dark values again turns the document back into a three-state one
    for l in wp.background.layers:
        wp.background.state(l, "opacity", 1, 1, 0)
    assert not wp.background.appearance_aware and "Locked Dark" not in wp.background.caml()


def test_preview_dark(tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("numpy")
    from tendies_builder import preview
    _, out = make_dark(tmp_path)
    r = preview.Renderer(out, scale=1)
    assert r.has_appearance
    assert r.render("Locked").getpixel((10, 10)) == (255, 255, 255)
    assert r.render("Locked", appearance="dark").getpixel((10, 10)) == (0, 0, 102)
    mid = r.render("Locked", prev="Locked", dt=0.2, appearance="dark", prev_appearance="light").getpixel((10, 10))
    assert mid not in ((255, 255, 255), (0, 0, 102))            # switching appearance is animated
    files, _ = preview.stills(out, str(tmp_path / "p"), scale=1)
    assert len(files) == 6 and files[3].endswith("preview_Locked_Dark.png")
    _, plain = make(tmp_path)
    assert not preview.Renderer(plain, scale=1).has_appearance


def test_cli(tmp_path):
    _, out = make(tmp_path)
    env = dict(os.environ, PYTHONPATH=ROOT)
    for args in (["validate", "--strict", out], ["inspect", out], ["lint", out]):
        p = subprocess.run([sys.executable, "-m", "tendies_builder"] + args, env=env, capture_output=True, text=True)
        assert p.returncode == 0, p.stdout + p.stderr
