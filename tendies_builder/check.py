"""validate: is the archive structurally sound?   lint: is it likely to be cheap to render?"""
from __future__ import annotations

import re
import struct
import urllib.parse

from .archive import Tendies, q, strip
from .model import APPEARANCE_STATES, APPEARANCE_TRANSITIONS, STATES, TRANSITIONS

LAYER_TAGS = {"CALayer", "CAEmitterLayer", "CAGradientLayer", "CATextLayer", "CAShapeLayer", "CAReplicatorLayer",
              "CATransformLayer", "CABackdropLayer"}


class Report:
    def __init__(self):
        self.errors, self.warnings, self.info = [], [], []

    @property
    def ok(self):
        return not self.errors

    def text(self):
        lines = ["  " + i for i in self.info]
        lines += ["  WARN  " + w for w in self.warnings]
        lines += ["  ERROR " + e for e in self.errors]
        return "\n".join(lines)


# --------------------------------------------------------------------------- validate
def validate(path, strict=False) -> Report:
    """Check structure, XML, asset references and state consistency.

    With ``strict=True`` warnings are promoted to errors (used for archives produced
    by this library, which should be completely clean).
    """
    r = Report()
    try:
        t = path if isinstance(path, Tendies) else Tendies(path)
    except Exception as e:               # noqa: BLE001
        r.errors.append("cannot open archive: %s" % e)
        return r
    parts = {p.lower() for n in t.names for p in n.split("/")[:-1]}
    if not t.wallpapers:
        if any("container" in p for p in parts):
            r.errors.append("this is a 'container' archive (a full PosterBoard backup), not a descriptor wallpaper")
        else:
            r.errors.append("no Wallpaper.plist found")
        return r
    if not any("descriptor" in p for p in parts):
        r.warnings.append("no folder named descriptors/ (found: %s); Nugget looks for that name" % ", ".join(t.tops))
    elif not any(x.lower().startswith("descriptor") for x in t.tops):
        r.info.append("descriptors/ is nested inside %s/" % t.tops[0])
    r.info.append("%d wallpaper(s), %d files" % (len(t.wallpapers), len(t.names)))
    for wp in t.wallpapers:
        _validate_wallpaper(t, wp, r, strict)
    if strict:
        r.errors += r.warnings
        r.warnings = []
    return r


def _validate_wallpaper(t, wp, r, strict=False):
    label = wp.dir.split("/")[-1]
    if wp.error:
        r.errors.append("%s: %s" % (label, wp.error))
        return
    d = wp.descriptor_dir
    ident = None
    for req in ("com.apple.posterkit.provider.descriptor.identifier", "com.apple.posterkit.role.identifier"):
        if d + "/" + req not in t.nameset:
            (r.warnings if strict else r.info).append("%s: missing %s" % (label, req))
    if d + "/com.apple.posterkit.provider.descriptor.identifier" in t.nameset:
        ident = t.read(d + "/com.apple.posterkit.provider.descriptor.identifier").decode("ascii", "replace").strip()
        if str(wp.plist.get("identifier")) != ident:
            r.warnings.append("%s: Wallpaper.plist identifier (%s) differs from descriptor identifier (%s)" % (label, wp.plist.get("identifier"), ident))
    if d + "/com.apple.posterkit.role.identifier" in t.nameset and t.read(d + "/com.apple.posterkit.role.identifier").strip() != b"PRPosterRoleLockScreen":
        r.warnings.append("%s: unexpected role identifier" % label)
    if wp.userinfo is None:
        r.warnings.append("%s: missing com.apple.posterkit.provider.contents.userInfo next to the .wallpaper folder" % label)
    elif wp.userinfo.get("wallpaperRepresentingFileName") != label:
        r.errors.append("%s: userInfo.wallpaperRepresentingFileName is %r" % (label, wp.userinfo.get("wallpaperRepresentingFileName")))
    if not wp.bundles:
        (r.errors if strict else r.info).append("%s: no animation bundles (type=%s); nothing to check" % (label, wp.type))
    r.info.append("%s  class=%s  type=%s  id=%s" % (label, wp.plist.get("logicalScreenClass"), wp.type, ident))
    for role, b in wp.bundles.items():
        if "main.caml" not in b.files:
            r.warnings.append("%s: %s bundle %s has no main.caml" % (label, role, b.name))
            continue
        if b.error:
            r.errors.append("%s: %s" % (role, b.error))
            continue
        _validate_bundle(role, b, r, strict)


def _validate_bundle(role, b, r, strict=False):
    if b.root is None or strip(b.root.tag) not in LAYER_TAGS:
        r.errors.append("%s: main.caml has no root layer" % role)
        return
    layers = list(b.layers())
    ids = [e.get("id") for e in b.root.iter() if e.get("id")]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        (r.errors if strict else r.warnings).append("%s: duplicate layer ids %s" % (role, sorted(dup)[:5]))
    for src in sorted(b.asset_refs()):
        if src not in b.files:
            (r.errors if strict else r.warnings).append("%s: missing asset %s" % (role, src))
    states = b.states()
    apple_style = all(str(s).split(" ")[0] in ("Lock", "Home", "Sleep", "Locked", "Unlock") for s in states)
    split = set(states) == set(APPEARANCE_STATES)
    apple_full = bool(states) and len(states) in (12, 24) and all(
        re.fullmatch(r"(Lock|Home|Sleep) (PortraitUp|PortraitDown|LandscapeLeft|LandscapeRight)( Light| Dark)?", str(s)) for s in states)
    if states and set(states) != set(STATES) and not split and not apple_full and (strict or not apple_style):
        r.warnings.append("%s: states are %s (expected %s, or those with a Light/Dark suffix)"
                          % (role, sorted(states)[:4], list(STATES)))
    if split:
        same = all(states["%s Light" % s] == states["%s Dark" % s] for s in STATES)
        r.info.append("  %s: light/dark appearance states (iOS 17+)%s" % (role, " - but both are identical" if same else ""))
    allk = set().union(*states.values()) if states else set()
    for s, ks in states.items():
        miss = allk - set(ks)
        if miss:
            r.warnings.append("%s: state %s lacks %d override(s) set in other states, e.g. %s - transitions for them will not animate"
                              % (role, s, len(miss), sorted(miss, key=str)[0]))
    idset = set(ids)
    for tid, kp in sorted(allk, key=str):
        if tid not in idset:
            r.errors.append("%s: state targets unknown layer id %s" % (role, tid))
    trs = b.transitions()
    if strict:
        if apple_full:
            expected = [p for s in states for p in (("*", s), (s, "*"))]
        elif not states and b.root.find(q("style")) is not None:
            expected = []                                # gyro wallpapers have no states at all
        else:
            expected = list(APPEARANCE_TRANSITIONS if split else TRANSITIONS)
        if [(f, to) for f, to, _ in trs] != expected:
            r.warnings.append("%s: transition list is not the usual %d entries" % (role, len(expected)))
        for f, to, d in trs:
            miss = allk - set(d)
            if miss:
                r.warnings.append("%s: transition %s->%s has no element for %d overridden propertie(s)" % (role, f, to, len(miss)))
                break
    else:
        animated = set().union(*[set(d) for _, _, d in trs]) if trs else set()
        if allk - animated:
            r.info.append("  %s: %d state propertie(s) have no transition element and will switch instantly" % (role, len(allk - animated)))
    for e, _ in layers:
        an = e.find(q("animations"))
        if an is None:
            continue
        for a in an:
            kp = a.get("keyPath")
            if e.get("id") and (e.get("id"), kp) in allk:
                r.warnings.append("%s: layer %r animates %s in a loop and in states at the same time" % (role, e.get("name"), kp))
            vals, kts = a.find(q("values")), a.find(q("keyTimes"))
            if vals is not None and kts is not None and len(kts) not in (len(vals), len(vals) + 1):
                r.warnings.append("%s: layer %r has %d keyTimes for %d values" % (role, e.get("name"), len(kts), len(vals)))
    style = b.root.find(q("style"))
    if style is not None:                                # gyro wallpapers address layers by name
        names = [e.get("name") for e, _ in layers]
        n = 0
        for d in style.iter(q("NSDictionary")):
            ln = d.find(q("layerName"))
            n += 1
            if ln is not None and names.count(ln.get("value")) != 1:
                (r.errors if strict else r.warnings).append(
                    "%s: tilt/state entry refers to layer name %r, which exists %d times" % (role, ln.get("value"), names.count(ln.get("value"))))
        r.info.append("  %s: gyro wallpaper with %d tilt/state entries" % (role, n))
    r.info.append("  %-10s %3d layers, %3d state properties, %3d assets" % (role, len(layers), len(allk), len(b.asset_refs())))


# --------------------------------------------------------------------------- lint
def image_size(data: bytes):
    """Pixel size of a PNG / JPEG / GIF without needing Pillow. Returns None if unknown."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", data[6:10])
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            m = data[i + 1]
            if m in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                i += 2
                continue
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


def _f(s, default=0.0):
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def lint(path) -> Report:
    """Estimate rendering cost and point out cheap wins. Heuristic, not a profiler."""
    r = Report()
    t = path if isinstance(path, Tendies) else Tendies(path)
    for wp in t.wallpapers:
        sw, sh = wp.size
        dscale = wp.device_scale
        total_mem = total_bytes = total_anims = 0
        for role, b in wp.bundles.items():
            if b.root is None:
                continue
            states = b.states()
            sizes = {}
            for src in b.asset_refs():
                if src in b.files:
                    data = b.read(src)
                    total_bytes += len(data)
                    sizes[src] = image_size(data)
            mem = sum(w * h * 4 for s in sizes.values() if s for w, h in [s])
            total_mem += mem
            unknown = [s for s, v in sizes.items() if v is None]
            if unknown:
                r.info.append("%s: size of %d asset(s) unknown (e.g. %s)" % (role, len(unknown), unknown[0]))
            anims = sum(len(e.find(q("animations"))) for e, _ in b.layers() if e.find(q("animations")) is not None)
            total_anims += anims
            r.info.append("%-10s textures %5.1f MB decoded, %3d looping animations" % (role, mem / 1048576, anims))

            def state_vals(e, kp, base):
                vals = [base]
                for s in states.values():
                    if (e.get("id"), kp) in s:
                        vals.append(_f(s[(e.get("id"), kp)], base))
                return vals

            def own_scale(e):
                m = re.match(r".*scale[(]([-0-9.]+)", e.get("transform") or "")
                return max([abs(v) for v in state_vals(e, "transform.scale.xy", _f(m.group(1), 1.0) if m else 1.0)] + [1.0])

            chain = []                                   # max scale of each ancestor on the current path
            for e, depth in b.layers():
                del chain[depth:]
                inherited = 1.0
                for v in chain:
                    inherited *= v
                chain.append(own_scale(e))
                name = e.get("name") or e.get("id") or strip(e.tag)
                bounds = [_f(x) for x in (e.get("bounds") or "0 0 0 0").split()]
                w, h = bounds[2], bounds[3]
                c = e.find(q("contents"))
                src = None
                if c is not None and c.get("src"):
                    src = urllib.parse.unquote(c.get("src"))
                # 1. images much larger than they are ever shown
                if src and sizes.get(src) and w > 0 and h > 0:
                    smax = own_scale(e) * inherited
                    wmax = max(state_vals(e, "bounds.size.width", w))
                    hmax = max(state_vals(e, "bounds.size.height", h))
                    need_w, need_h = wmax * smax * dscale, hmax * smax * dscale
                    iw, ih = sizes[src]
                    if depth > 0 and iw > need_w * 1.5 and ih > need_h * 1.5 and iw * ih > 250_000:
                        save = (iw * ih - need_w * need_h) * 4 / 1048576
                        r.warnings.append("%s: image %s is %dx%d px but layer %r never needs more than %dx%d px (saves ~%.1f MB)"
                                          % (role, src, iw, ih, name, round(need_w), round(need_h), save))
                # 2. translucent groups composited off-screen
                if e.get("allowsGroupOpacity") != "0" and depth > 0:
                    drawable = sum(1 for x in e.iter() if x is not e and (x.find(q("contents")) is not None or x.find(q("backgroundColor")) is not None))
                    ops = state_vals(e, "opacity", _f(e.get("opacity"), 1.0))
                    if drawable >= 2 and any(0 < o < 1 for o in ops):
                        r.warnings.append("%s: group %r (%d drawable sublayers) is translucent in some state; it is rendered off-screen "
                                          "every frame unless allowsGroupOpacity=\"0\" (group_opacity=False)" % (role, name, drawable))
                # 3. particle systems
                if strip(e.tag) == "CAEmitterLayer":
                    alive = sum(_f(cell.get("birthRate")) * _f(cell.get("lifetime")) for cell in e.iter(q("CAEmitterCell"))) * _f(e.get("birthRate"), 1.0)
                    if alive > 300:
                        r.warnings.append("%s: emitter %r keeps ~%d particles alive" % (role, name, alive))
                # 4. frame-by-frame image animations
                an = e.find(q("animations"))
                for a in (an if an is not None else ()):
                    if a.get("keyPath") == "contents":
                        vals = a.find(q("values"))
                        frames = len(vals) if vals is not None else 0
                        if frames > 60:
                            r.warnings.append("%s: layer %r plays %d image frames; every frame is a full decoded texture" % (role, name, frames))
                # 5. filters need an off-screen pass; a blur is the most expensive one
                fl = e.find(q("filters"))
                for f in (fl if fl is not None else ()):
                    if f.get("filter") != "gaussianBlur" or f.get("enabled") in ("0", "false"):
                        continue
                    kp = "filters.%s.inputRadius" % (f.get("name") or "gaussianBlur")
                    moving = any((e.get("id"), kp) in s for s in states.values()) or any(
                        a.get("keyPath") == kp for a in (e.find(q("animations")) if e.find(q("animations")) is not None else ()))
                    if moving:
                        r.info.append("%s: layer %r animates a blur radius; this is re-rendered every frame of the change" % (role, name))
                    elif _f(f.get("inputRadius")) > 0:
                        r.warnings.append("%s: layer %r has a constant blur (radius %s); blurring the image file instead costs nothing at run time"
                                          % (role, name, f.get("inputRadius")))
                if fl is not None and e.find(q("animations")) is not None:
                    r.info.append("%s: layer %r combines filters with a looping animation" % (role, name))
                if e.find(q("mask")) is not None:
                    r.info.append("%s: layer %r is masked; it is rendered off-screen first" % (role, name))
                if strip(e.tag) == "CABackdropLayer":
                    r.info.append("%s: layer %r is a backdrop (liquid glass) layer; it needs iOS 26 or later" % (role, name))
                # 6. replicators multiply everything below them
                if strip(e.tag) == "CAReplicatorLayer":
                    copies = _f(e.get("instanceCount"), 1) * max(1, sum(1 for x in e.iter() if x is not e and x.get("bounds")))
                    if copies > 300:
                        r.warnings.append("%s: replicator %r draws ~%d layer instances" % (role, name, copies))
        r.info.append("total: %.1f MB of decoded textures, %.0f KB of image files, %d looping animations"
                      % (total_mem / 1048576, total_bytes / 1024, total_anims))
        if total_mem > 150 * 1048576:
            r.warnings.append("decoded textures exceed 150 MB; PosterBoard may be killed for memory on older devices")
        if total_anims > 80:
            r.warnings.append("%d animations run permanently, also on the home screen" % total_anims)
    return r
