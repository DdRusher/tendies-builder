"""Software renderer for previews. Requires Pillow and NumPy.

It reads the CAML that is actually inside the archive (not the Python model), so what
you see is what was serialized. It understands image, colour, gradient, shape, text,
replicator and transform layers, borders, clipping, the common filters and blend
modes, states, spring/basic transitions, keyframe loops, frame sequences and the tilt
mapping of gyro wallpapers. It is an approximation: text uses a fallback font, 3D
rotation has no perspective, and particles are not drawn. Whatever was left out is
listed in ``Renderer.skipped``.
"""
from __future__ import annotations

import io
import math
import re
import urllib.parse

from .archive import Tendies, q, strip
from .model import Basic, Spring

ORDER = ("Background", "Wallpaper", "Floating", "Foreground")
SIMPLE_KEYS = ("strokeStart", "strokeEnd", "lineWidth", "borderWidth", "cornerRadius")
BLENDS = {"plusL": "add", "plusLighter": "add", "screenBlendMode": "screen", "multiplyBlendMode": "multiply",
          "overlayBlendMode": "overlay", "lightenBlendMode": "lighten", "darkenBlendMode": "darken",
          "normalBlendMode": None}


def _floats(s, n, default=0.0):
    try:
        v = [float(x) for x in (s or "").split()]
    except ValueError:
        v = []
    return v + [default] * (n - len(v))


def _parse(v):
    """A state/keyframe value string -> float, list of floats (colour) or None."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        pass
    try:
        parts = [float(x) for x in str(v).split()]
    except ValueError:
        return None
    return parts if len(parts) in (3, 4) else None


def _lerp(a, b, k):
    if isinstance(a, list) or isinstance(b, list):
        if not (isinstance(a, list) and isinstance(b, list)):
            return b
        a, b = a + [1.0] * (4 - len(a)), b + [1.0] * (4 - len(b))
        return [x + (y - x) * k for x, y in zip(a, b)]
    return a + (b - a) * k


def _color(el, default=None):
    """<... value="r g b [a]" [opacity="a"]/> -> [r, g, b, a]"""
    if el is None or not el.get("value"):
        return default
    c = _floats(el.get("value"), 4, 1.0)[:4]
    if el.get("opacity"):
        c[3] = float(el.get("opacity"))
    return c


def _rgba8(c):
    return tuple(int(max(0.0, min(1.0, x)) * 255 + 0.5) for x in (list(c) + [1.0])[:4])


def _anim_from(el):
    if el is None:
        return Basic(0.0001)
    if el.get("type") == "CASpringAnimation":
        return Spring(float(el.get("damping", 10)), float(el.get("mass", 1)), float(el.get("stiffness", 100)),
                      float(el.get("duration", 1)), float(el.get("beginTime", 0) or 0))
    return Basic(max(float(el.get("duration", 0.25)), 0.0001))


def _transform(tr):
    """Parse a CAML transform string. Returns (sx, sy, rot_z, tx, ty, unsupported)."""
    sx = sy = 1.0
    rot = tx = ty = 0.0
    bad = None
    for name, args in re.findall(r"(\w+)\(([^)]*)\)", tr or ""):
        try:
            v = [float(x.strip().replace("deg", "")) for x in args.split(",") if x.strip()]
        except ValueError:
            bad = name
            continue
        if name == "scale" and v:
            sx *= v[0]
            sy *= v[1] if len(v) > 1 else v[0]
        elif name == "rotate" and v:
            ang = math.radians(v[0])
            axis = v[1:4] if len(v) >= 4 else [0, 0, 1]
            if axis[2]:
                rot += ang
            elif axis[1]:
                sx *= math.cos(ang)             # turning around the y axis: no perspective, just foreshortening
            elif axis[0]:
                sy *= math.cos(ang)
        elif name == "translate" and len(v) >= 2:
            tx, ty = tx + v[0], ty + v[1]
        elif name != "perspective":
            bad = name
    return sx, sy, rot, tx, ty, bad


class Renderer:
    def __init__(self, path, scale=None, wallpaper=0):
        import numpy as np
        from PIL import Image
        self.np, self.Image = np, Image
        self.t = path if isinstance(path, Tendies) else Tendies(path)
        self.wp = self.t.wallpapers[wallpaper]
        self.w, self.h = self.wp.size
        self.is_gyro = self.wp.type == "ParameterizedCA"
        # gyro documents are in device pixels: 3x phones are wider than 1000 px, 2x ones are not
        unit = (1 / 3.0 if self.w > 1000 else 0.5) if self.is_gyro and self.w > 600 else 1.0
        self.scale = (scale or self.wp.device_scale) * unit
        self.W, self.H = round(self.w * self.scale), round(self.h * self.scale)
        self.skipped = set()
        self._img = {}
        self._progress = {}
        self.bundles = [self.wp.bundles[r] for r in ORDER if r in self.wp.bundles and self.wp.bundles[r].root is not None]
        self._states = {b.role: b.states() for b in self.bundles}
        self._trans = {b.role: b.transitions() for b in self.bundles}
        self._tilt, self._prop = {}, {}
        for b in self.bundles:
            self._read_style(b)
        self.tilt = (0.0, 0.0)

    def _read_style(self, b):
        """Gyro wallpapers: tilt mappings and per-state values, both addressed by layer name."""
        st = b.root.find(q("style"))
        if st is None:
            return

        def field(d, k):
            e = d.find(q(k))
            return e.get("value") if e is not None else None

        for d in st.iter(q("NSDictionary")):
            name, kp = field(d, "layerName"), field(d, "keyPath")
            try:
                if field(d, "axis") is not None:
                    self._tilt[(b.role, name, kp)] = (field(d, "axis"), float(field(d, "mapMinTo")), float(field(d, "mapMaxTo")))
                elif field(d, "v_lock") is not None:
                    self._prop[(b.role, name, kp)] = {"Locked": float(field(d, "v_lock")), "Unlock": float(field(d, "v_home")),
                                                      "Sleep": float(field(d, "v_sleep"))}
            except (TypeError, ValueError):
                continue

    @property
    def has_appearance(self):
        """True when a bundle has separate states for light and dark appearance."""
        for b in self.bundles:
            st = self._states[b.role]
            for n in st:
                if str(n).endswith(" Dark") and st.get(str(n)[:-5] + " Light") != st[n]:
                    return True
        return False

    def _resolve(self, bundle, state, appearance):
        """Map Locked/Unlock/Sleep to the name this bundle uses (CAPlayground or Apple style)."""
        names = self._states[bundle.role]
        suf = "Dark" if str(appearance).lower() == "dark" else "Light"
        apple = {"Locked": "Lock", "Unlock": "Home"}.get(state, state)
        for c in (state, "%s %s" % (state, suf), "%s PortraitUp %s" % (apple, suf), "%s PortraitUp" % apple,
                  "Unlocked" if state == "Unlock" else state):
            if c in names:
                return c
        return state

    # ------------------------------------------------------------------ values
    def _image(self, bundle, src):
        key = (bundle.role, src)
        if key not in self._img:
            try:
                self._img[key] = self.Image.open(io.BytesIO(bundle.read(src))).convert("RGBA")
            except Exception:            # noqa: BLE001 - missing or unsupported (HEIC) assets are skipped
                self._img[key] = None
                self.skipped.add("image " + src)
        return self._img[key]

    def _mix(self, bundle, lid, kp, base, a, b, dt):
        """Value of a property while moving from state ``a`` to state ``b`` (dt seconds after the switch)."""
        st = self._states[bundle.role]
        va = _parse(st.get(a, {}).get((lid, kp)))
        vb = _parse(st.get(b, {}).get((lid, kp)))
        va = base if va is None else va
        vb = base if vb is None else vb
        if va is None or vb is None:
            return vb if vb is not None else va
        if a == b or dt is None or va == vb:
            return vb
        key = (bundle.role, lid, kp, a, b)
        if key not in self._progress:
            el = None
            for f, to, d in self._trans[bundle.role]:
                if (lid, kp) in d and (to == b or (to == "*" and f == a)):
                    el = d[(lid, kp)]
                    if to == b:
                        break
            self._progress[key] = _anim_from(el)
        return _lerp(va, vb, self._progress[key].progress(dt))

    def _named(self, bundle, name, kp, base, a, s, dt):
        """Gyro wallpapers: per-state values and tilt mappings."""
        p = self._prop.get((bundle.role, name, kp))
        if p is not None:
            va, vb = p.get(a, base), p.get(s, base)
            if va is not None and vb is not None:
                base = vb if (a == s or dt is None) else _lerp(va, vb, self._progress.setdefault("gyro", Spring()).progress(dt))
        tl = self._tilt.get((bundle.role, name, kp))
        if tl is not None:
            axis, lo, hi = tl
            base = lo + (hi - lo) * (max(-1.0, min(1.0, self.tilt[0 if axis == "x" else 1])) + 1) / 2
        return base

    @staticmethod
    def _loop_value(an, t):
        vals_el = an.find(q("values"))
        if vals_el is None or len(vals_el) < 2:
            return None
        d = float(an.get("duration", 1) or 1) / (float(an.get("speed", 1) or 1) or 1)
        x = (t / d) if d > 0 else 0
        if x < 0:
            x = 0.0
        elif an.get("autoreverses") == "1":
            x = x % 2
            x = 2 - x if x > 1 else x
        elif an.get("repeatCount") or an.get("repeatDuration"):
            x = x % 1
        else:
            x = min(x, 1)
        kt = an.find(q("keyTimes"))
        n = len(vals_el)
        kts = [float(k.get("value")) for k in kt] if kt is not None and len(kt) >= n else [i / (n - 1) for i in range(n)]
        if vals_el[0].get("src"):                       # frame animation: pick an image
            i = min(int(x * n), n - 1) if kt is None else max(j for j in range(n) if kts[j] <= x + 1e-9)
            return urllib.parse.unquote(vals_el[i].get("src"))
        if strip(vals_el[0].tag) == "NSArray":          # gradient colours: a list of stops per keyframe
            vals = [[_color(c, [0, 0, 0, 1]) for c in v] for v in vals_el]
        elif strip(vals_el[0].tag) == "CGColor":
            vals = [_color(v, [0, 0, 0, 1]) for v in vals_el]
        else:
            try:
                vals = [float(v.get("value")) for v in vals_el]
            except (TypeError, ValueError):
                return None
        for i in range(n - 1):
            if kts[i] <= x <= kts[i + 1] and kts[i + 1] > kts[i]:
                k = (x - kts[i]) / (kts[i + 1] - kts[i])
                if isinstance(vals[i], list) and vals[i] and isinstance(vals[i][0], list):
                    if len(vals[i]) != len(vals[i + 1]):
                        return vals[i]
                    return [_lerp(c0, c1, k) for c0, c1 in zip(vals[i], vals[i + 1])]
                return _lerp(vals[i], vals[i + 1], k)
        return vals[-1]

    # ------------------------------------------------------------------ drawing
    def render(self, state="Locked", t=0.0, prev=None, dt=None, background=(0, 0, 0), clock=False,
               appearance="light", prev_appearance=None, tilt=(0.0, 0.0)):
        """Render one frame. ``prev``/``dt`` describe a transition in progress.

        ``state`` is Locked, Unlock or Sleep; ``appearance`` is "light" or "dark" and only
        matters for wallpapers that have separate states for the two. ``tilt`` is the
        device tilt (x, y), each -1..1, for gyro wallpapers.
        """
        np = self.np
        self.tilt = tilt
        canvas = self.Image.new("RGBA", (self.W, self.H), tuple(background) + (255,))
        prev = prev or state
        for b in self.bundles:
            if clock and b.role == "Floating":
                self._clock(canvas, state, prev, dt)
                clock = False
            y_up = b.root.get("geometryFlipped") != "1"
            M = np.diag([self.scale, self.scale, 1.0])
            self._draw(canvas, b, b.root, M, 1.0, t, self._resolve(b, prev, prev_appearance or appearance),
                       self._resolve(b, state, appearance), dt, parent_h=self.h, y_up=y_up, is_root=True)
        if clock:
            self._clock(canvas, state, prev, dt)
        return canvas.convert("RGB")

    def _draw(self, canvas, b, e, M, alpha, t, a, s, dt, parent_h, y_up, is_root=False):
        np = self.np
        tag = strip(e.tag)
        if tag == "mask":
            tag = e.get("type") or "CALayer"
        lid, name = e.get("id"), e.get("name")
        bx, by, w, h = _floats(e.get("bounds"), 4)
        px, py = _floats(e.get("position"), 2)
        ax, ay = _floats(e.get("anchorPoint"), 2, 0.5) if e.get("anchorPoint") else (0.5, 0.5)
        sx, sy, rot, tx, ty, bad = _transform(e.get("transform"))
        if bad:
            self.skipped.add("transform " + bad)
        op = float(e.get("opacity", 1))
        hidden = float(e.get("hidden", 0) or 0)
        src = None
        c = e.find(q("contents"))
        if c is not None and c.get("src"):
            src = urllib.parse.unquote(c.get("src"))
        bg_el = e.find(q("backgroundColor"))
        bg = _color(bg_el) if bg_el is not None else (_floats(e.get("backgroundColor"), 4, 1.0)[:4] if e.get("backgroundColor") else None)
        extra = {k: float(e.get(k)) for k in SIMPLE_KEYS if e.get(k)}
        filters = []
        fl = e.find(q("filters"))
        for f in (fl if fl is not None else ()):
            if f.get("enabled", "1") not in ("0", "false"):
                filters.append([f.get("filter"), f])
        colors = None

        def val(kp, base):
            v = self._mix(b, lid, kp, base, a, s, dt) if lid else base
            if name and (self._prop or self._tilt):
                v = self._named(b, name, kp, v, a, s, dt)
            return v

        px, py, op = val("position.x", px), val("position.y", py), val("opacity", op)
        w, h = val("bounds.size.width", w), val("bounds.size.height", h)
        sxy = val("transform.scale.xy", None)
        if sxy is not None:
            sx = sy = sxy
        sx, sy = val("transform.scale.x", sx), val("transform.scale.y", sy)
        rot = val("transform.rotation.z", rot)
        rx, ry = val("transform.rotation.x", None), val("transform.rotation.y", None)
        tx, ty = val("transform.translation.x", tx), val("transform.translation.y", ty)
        bg = val("backgroundColor", bg)
        for k in SIMPLE_KEYS:
            v = val(k, extra.get(k))
            if v is not None:
                extra[k] = v
        fvals = {}
        for kind, f in filters:
            for inp in ("inputRadius", "inputAmount", "inputAngle"):
                if f.get(inp) is not None:
                    fvals[(kind, inp)] = val("filters.%s.%s" % (f.get("name") or kind, inp), float(f.get(inp)))
            if kind == "colorMatrix":
                txt = (f.get("inputColorMatrix") or "").replace("matrix(", "").replace(")", "").replace(",", " ").split()
                try:
                    fvals[(kind, "inputColorMatrix")] = [float(x) for x in txt]
                except ValueError:
                    pass
        if lid and (lid, "hidden") in self._states[b.role].get(s, {}):
            hidden = float(self._states[b.role][s][(lid, "hidden")] or 0)
        an = e.find(q("animations"))
        for x in (an if an is not None else ()):
            kp = x.get("keyPath")
            v = self._loop_value(x, t)
            if v is None:
                continue
            if kp == "contents":
                if isinstance(v, str):
                    src = v
            elif isinstance(v, str):
                continue
            elif kp == "colors":
                colors = v
            elif kp == "backgroundColor":
                bg = v
            elif isinstance(v, list):
                continue
            elif kp == "opacity": op = v
            elif kp == "position.x": px = v
            elif kp == "position.y": py = v
            elif kp == "transform.scale.xy": sx = sy = v
            elif kp == "transform.scale.x": sx = v
            elif kp == "transform.scale.y": sy = v
            elif kp == "transform.rotation.z": rot = v
            elif kp == "transform.rotation.x": rx = v
            elif kp == "transform.rotation.y": ry = v
            elif kp == "transform.translation.x": tx = v
            elif kp == "transform.translation.y": ty = v
            elif kp == "bounds.size.width": w = v
            elif kp == "bounds.size.height": h = v
            elif kp in SIMPLE_KEYS: extra[kp] = v
            elif kp and kp.startswith("filters."):
                parts = kp.split(".")
                if len(parts) == 3:
                    fvals[(parts[1], parts[2])] = v
        if rx:
            sy *= math.cos(rx)
        if ry:
            sx *= math.cos(ry)
        if hidden or op <= 0.001:
            return
        if is_root:
            L = M
        else:
            if y_up:            # parent measures y from its bottom edge
                py, ay, ty, rot = parent_h - py, 1 - ay, -ty, -rot
            cr, sr = math.cos(rot), math.sin(rot)
            L = (M @ np.array([[1, 0, px + tx], [0, 1, py + ty], [0, 0, 1.0]])
                 @ np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1.0]])
                 @ np.array([[sx, 0, 0], [0, sy, 0], [0, 0, 1.0]])
                 @ np.array([[1, 0, -ax * w], [0, 1, -ay * h], [0, 0, 1.0]]))
        if tag in ("CAEmitterLayer", "CABackdropLayer", "CAScrollLayer"):
            self.skipped.add({"CAEmitterLayer": "particles", "CABackdropLayer": "glass refraction"}.get(tag, tag))
        if tag == "CABackdropLayer":        # only mark where the glass is: a faint pane with a rim
            filters = []
            bg = bg if bg is not None else [1.0, 1.0, 1.0, 0.08]
            extra.setdefault("borderWidth", 1.0)
        child_y_up = y_up if is_root else ((not y_up) if e.get("geometryFlipped") == "1" else y_up)
        sub = e.find(q("sublayers"))
        kids = list(sub) if sub is not None and tag != "CABackdropLayer" else []
        has_own = src is not None or bg is not None or tag in ("CAGradientLayer", "CAShapeLayer", "CATextLayer")
        comp = e.find(q("compositingFilter"))
        blend = None
        if comp is not None and comp.get("filter"):
            if comp.get("filter") in BLENDS:
                blend = BLENDS[comp.get("filter")]
            else:
                self.skipped.add("blend mode " + comp.get("filter"))
        clip = e.get("masksToBounds") == "1" and kids and not is_root
        known = [(k, f) for k, f in filters if k in ("gaussianBlur", "colorSaturate", "colorContrast", "colorBrightness", "colorHueRotate", "colorMatrix")]
        mask_el = e.find(q("mask")) if not is_root else None
        for k, _ in filters:
            if k not in [x for x, _ in known]:
                self.skipped.add("filter %s" % k)
        group = op < 0.999 and e.get("allowsGroupOpacity") != "0" and (len(kids) + (1 if has_own else 0)) >= 2 and not is_root
        if group or known or blend or clip or mask_el is not None:
            tmp = self.Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
            self._own(tmp, b, e, tag, src, bg, colors, extra, L, w, h, 1.0, y_up)
            if clip:
                kid_canvas = self.Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
                self._kids(kid_canvas, b, e, tag, kids, L, 1.0, t, a, s, dt, w, h, child_y_up)
                tmp.alpha_composite(self._clip(kid_canvas, L, w, h, extra.get("cornerRadius", 0)))
            else:
                self._kids(tmp, b, e, tag, kids, L, 1.0, t, a, s, dt, w, h, child_y_up)
            for kind, _ in known:
                tmp = self._filter(tmp, kind, fvals, L)
            if mask_el is not None:
                from PIL import ImageChops
                mk = self.Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
                self._draw(mk, b, mask_el, L, 1.0, t, a, s, dt, h, child_y_up)
                tmp.putalpha(ImageChops.multiply(tmp.getchannel("A"), mk.getchannel("A")))
            self._composite(canvas, tmp, op * alpha, blend)
            return
        alpha *= op
        self._own(canvas, b, e, tag, src, bg, colors, extra, L, w, h, alpha, y_up)
        self._kids(canvas, b, e, tag, kids, L, alpha, t, a, s, dt, w, h, child_y_up)

    def _kids(self, canvas, b, e, tag, kids, L, alpha, t, a, s, dt, w, h, child_y_up):
        np = self.np
        if tag != "CAReplicatorLayer":
            for k in kids:
                self._draw(canvas, b, k, L, alpha, t, a, s, dt, h, child_y_up)
            return
        n = max(1, int(float(e.get("instanceCount", 1) or 1)))
        delay = float(e.get("instanceDelay", 0) or 0)
        fade = float(e.get("instanceAlphaOffset", 0) or 0)
        sx, sy, rot, tx, ty, bad = _transform(e.get("instanceTransform"))
        if bad:
            self.skipped.add("instanceTransform " + bad)
        if child_y_up:
            ty, rot = -ty, -rot
        cr, sr = math.cos(rot), math.sin(rot)
        C = np.array([[1, 0, w / 2], [0, 1, h / 2], [0, 0, 1.0]])           # applied about the layer's centre
        T = (C @ np.array([[1, 0, tx], [0, 1, ty], [0, 0, 1.0]]) @ np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1.0]])
             @ np.array([[sx, 0, 0], [0, sy, 0], [0, 0, 1.0]]) @ np.linalg.inv(C))
        Mi = L
        for i in range(min(n, 200)):
            ai = alpha * max(0.0, min(1.0, 1 + fade * i))
            if ai > 0.003:
                for k in kids:
                    self._draw(canvas, b, k, Mi, ai, t - i * delay, a, s, dt, h, child_y_up)
            Mi = Mi @ T

    def _px(self, L):
        """Pixels per layer unit under matrix L (for rasterising vector content crisply)."""
        return max(0.05, min(8.0, math.sqrt(abs(self.np.linalg.det(L[:2, :2]))) or 1.0))

    def _own(self, canvas, b, e, tag, src, bg, colors, extra, L, w, h, alpha, y_up):
        """Draw what the layer itself contributes (not its children)."""
        from PIL import ImageDraw
        if w <= 0 or h <= 0:
            return
        k = self._px(L)
        pw, ph = max(1, min(4096, int(math.ceil(w * k)))), max(1, min(4096, int(math.ceil(h * k))))
        radius = min(extra.get("cornerRadius", 0) or 0, w / 2, h / 2)
        rect = (0.0, 0.0, w, h)
        if bg is not None and (len(bg) < 4 or bg[3] > 0.003):
            if radius > 0.25:
                im = self.Image.new("RGBA", (pw, ph), _rgba8(bg)[:3] + (0,))
                ImageDraw.Draw(im).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=radius * k, fill=_rgba8(bg))
            else:
                im = self.Image.new("RGBA", (2, 2), _rgba8(bg))
            self._blit(canvas, im, L, rect, alpha)
        if tag == "CAGradientLayer":
            im = self._gradient(e, colors, y_up)
            if im is not None:
                if radius > 0.25:
                    im = im.resize((pw, ph), self.Image.BILINEAR)
                    mask = self.Image.new("L", (pw, ph), 0)
                    ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=radius * k, fill=255)
                    im.putalpha(self.Image.composite(im.getchannel("A"), mask, mask))
                self._blit(canvas, im, L, rect, alpha)
        if src:
            im = self._image(b, src)
            if im is not None:
                self._blit(canvas, im, L, rect, alpha)
        if tag == "CAShapeLayer":
            self._shape(canvas, e, extra, L, w, h, alpha, y_up)
        if tag == "CATextLayer":
            im = self._text(e, w, h, k)
            if im is not None:
                self._blit(canvas, im, L, rect, alpha)
        bw = extra.get("borderWidth", 0) or 0
        if bw > 0:
            bc_el = e.find(q("borderColor"))
            bc = _color(bc_el) if bc_el is not None else (_floats(e.get("borderColor"), 4, 1.0)[:4] if e.get("borderColor")
                                                        else [1, 1, 1, 0.35] if tag == "CABackdropLayer" else [0, 0, 0, 1])
            if bc and bc[3] > 0.003:
                im = self.Image.new("RGBA", (pw, ph), _rgba8(bc)[:3] + (0,))
                ImageDraw.Draw(im).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=radius * k, outline=_rgba8(bc),
                                                     width=max(1, int(round(bw * k))))
                self._blit(canvas, im, L, rect, alpha)

    def _gradient(self, e, colors, y_up):
        np = self.np
        if colors is None:
            ce = e.find(q("colors"))
            colors = [_color(c, [0, 0, 0, 1]) for c in ce] if ce is not None else []
        if len(colors) < 2:
            return None
        colors = [(c + [1.0] * 4)[:4] for c in colors]
        loc = e.find(q("locations"))
        try:
            locs = [float(x.get("value")) for x in loc] if loc is not None and len(loc) == len(colors) else None
        except (TypeError, ValueError):
            locs = None
        locs = locs or [i / (len(colors) - 1) for i in range(len(colors))]
        sx_, sy_ = _floats(e.get("startPoint") or "0.5 0", 2)
        ex_, ey_ = _floats(e.get("endPoint") or "0.5 1", 2)
        te = e.find(q("type"))
        kind = (te.get("value") if te is not None else None) or e.get("type") or "axial"
        n = 96
        v, u = np.mgrid[0:n, 0:n] / (n - 1.0)
        if y_up:
            v = 1 - v
        dx, dy = ex_ - sx_, ey_ - sy_
        if kind == "radial":
            tt = np.sqrt(((u - sx_) / (dx or 1e-6)) ** 2 + ((v - sy_) / (dy or 1e-6)) ** 2)
        elif kind == "conic":
            tt = ((np.arctan2(v - sy_, u - sx_) - math.atan2(dy, dx)) / (2 * math.pi)) % 1.0
        else:
            tt = ((u - sx_) * dx + (v - sy_) * dy) / ((dx * dx + dy * dy) or 1e-6)
        tt = np.clip(tt, 0, 1)
        arr = np.stack([np.interp(tt, locs, [c[i] for c in colors]) for i in range(4)], axis=-1)
        return self.Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA")

    def _text(self, e, w, h, k):
        from PIL import ImageDraw, ImageFont
        se = e.find(q("string"))
        text = se.get("value") if se is not None else None
        if not text:
            return None
        self.skipped.add("exact fonts (text is drawn with a fallback font)")
        size = float(e.get("fontSize", 12) or 12) * k
        try:
            font = ImageFont.load_default(size=size)
        except TypeError:                # Pillow < 10.1
            return None
        pw, ph = max(1, int(math.ceil(w * k))), max(1, int(math.ceil(h * k)))
        col = _rgba8(_floats(e.get("foregroundColor") or "1 1 1", 4, 1.0)[:4])
        im = self.Image.new("RGBA", (pw, ph), col[:3] + (0,))
        d = ImageDraw.Draw(im)
        lines = []
        for para in text.split("\n"):
            if e.get("wrapped") != "1":
                lines.append(para)
                continue
            cur = ""
            for word in para.split(" "):
                trial = (cur + " " + word).strip()
                if cur and d.textlength(trial, font=font) > pw:
                    lines.append(cur)
                    cur = word
                else:
                    cur = trial
            lines.append(cur)
        align = e.get("alignmentMode") or "left"
        y = 0.0
        for ln in lines:
            tw = d.textlength(ln, font=font)
            x = {"center": (pw - tw) / 2, "right": pw - tw}.get(align, 0)
            d.text((x, y), ln, font=font, fill=col)
            y += size * 1.2
        return im

    def _shape(self, canvas, e, extra, L, w, h, alpha, y_up):
        from PIL import ImageDraw
        subs, cur, stack = [], [], []
        for tok in (e.get("path") or "").split():
            try:
                stack.append(float(tok))
                continue
            except ValueError:
                pass
            if tok == "m" and len(stack) >= 2:
                if cur:
                    subs.append((cur, False))
                cur = [(stack[-2], stack[-1])]
            elif tok == "l" and len(stack) >= 2 and cur:
                cur.append((stack[-2], stack[-1]))
            elif tok == "c" and len(stack) >= 6 and cur:
                x0, y0 = cur[-1]
                x1, y1, x2, y2, x3, y3 = stack[-6:]
                for i in range(1, 17):
                    u = i / 16.0
                    m = 1 - u
                    cur.append((m ** 3 * x0 + 3 * m * m * u * x1 + 3 * m * u * u * x2 + u ** 3 * x3,
                                m ** 3 * y0 + 3 * m * m * u * y1 + 3 * m * u * u * y2 + u ** 3 * y3))
            elif tok == "h" and cur:
                subs.append((cur + [cur[0]], True))
                cur = []
            stack = []
        if cur:
            subs.append((cur, False))
        if not subs:
            return
        if y_up:
            subs = [([(x, h - y) for x, y in pts], closed) for pts, closed in subs]
        lw = extra.get("lineWidth", float(e.get("lineWidth", 1) or 1))
        xs = [p[0] for pts, _ in subs for p in pts]
        ys = [p[1] for pts, _ in subs for p in pts]
        x0, y0, x1, y1 = min(xs) - lw, min(ys) - lw, max(xs) + lw, max(ys) + lw
        k = self._px(L) * 2                                   # 2x supersampling
        k = min(k, 4096.0 / max(x1 - x0, y1 - y0, 1e-6))
        im = self.Image.new("RGBA", (max(1, int((x1 - x0) * k)), max(1, int((y1 - y0) * k))), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        fe, se = e.find(q("fillColor")), e.find(q("strokeColor"))
        fill = _color(fe) if fe is not None else (_floats(e.get("fillColor"), 4, 1.0)[:4] if e.get("fillColor") else [0, 0, 0, 1])
        stroke = _color(se) if se is not None else (_floats(e.get("strokeColor"), 4, 1.0)[:4] if e.get("strokeColor") else None)

        def P(pts):
            return [((x - x0) * k, (y - y0) * k) for x, y in pts]

        if fill and fill[3] > 0.003:
            for pts, _ in subs:
                if len(pts) >= 3:
                    d.polygon(P(pts), fill=_rgba8(fill))
        if stroke and stroke[3] > 0.003 and lw > 0:
            start = max(0.0, min(1.0, extra.get("strokeStart", 0.0)))
            end = max(0.0, min(1.0, extra.get("strokeEnd", 1.0)))
            segs = [(p0, p1) for pts, _ in subs for p0, p1 in zip(pts, pts[1:])]
            total = sum(math.dist(p0, p1) for p0, p1 in segs) or 1e-9
            pos, width = 0.0, max(1, int(round(lw * k)))
            for p0, p1 in segs:
                ln = math.dist(p0, p1)
                lo, hi = max(start * total, pos), min(end * total, pos + ln)
                if hi > lo and ln > 0:
                    f0, f1 = (lo - pos) / ln, (hi - pos) / ln
                    q0 = (p0[0] + (p1[0] - p0[0]) * f0, p0[1] + (p1[1] - p0[1]) * f0)
                    q1 = (p0[0] + (p1[0] - p0[0]) * f1, p0[1] + (p1[1] - p0[1]) * f1)
                    d.line(P([q0, q1]), fill=_rgba8(stroke), width=width)
                    if e.get("lineCap") == "round" or width > 2:
                        r = width / 2.0
                        for cx, cy in P([q0, q1]):
                            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_rgba8(stroke))
                pos += ln
        self._blit(canvas, im, L, (x0, y0, x1 - x0, y1 - y0), alpha)

    def _blit(self, canvas, img, L, rect, alpha):
        """Draw ``img`` so that it covers ``rect`` = (x, y, w, h) in the layer's coordinates."""
        np = self.np
        x, y, w, h = rect
        if w <= 0 or h <= 0:
            return
        A = L @ np.array([[w / img.width, 0, x], [0, h / img.height, y], [0, 0, 1.0]])
        corners = A @ np.array([[0, img.width, img.width, 0], [0, 0, img.height, img.height], [1, 1, 1, 1.0]])
        x0, y0 = max(int(math.floor(corners[0].min())), 0), max(int(math.floor(corners[1].min())), 0)
        x1, y1 = min(int(math.ceil(corners[0].max())), self.W), min(int(math.ceil(corners[1].max())), self.H)
        if x1 <= x0 or y1 <= y0 or abs(np.linalg.det(A)) < 1e-12:
            return
        inv = np.linalg.inv(A) @ np.array([[1, 0, x0], [0, 1, y0], [0, 0, 1.0]])
        out = img.transform((x1 - x0, y1 - y0), self.Image.AFFINE, tuple(inv[:2].flatten()), self.Image.BILINEAR)
        if alpha < 0.999:
            arr = np.asarray(out, dtype=np.float32)
            arr[..., 3] *= alpha
            out = self.Image.fromarray(arr.astype(np.uint8), "RGBA")
        canvas.alpha_composite(out, (x0, y0))

    def _clip(self, img, L, w, h, radius):
        from PIL import ImageChops, ImageDraw
        k = 2
        mask = self.Image.new("L", (self.W * k, self.H * k), 0)
        pts = (L @ self.np.array([[0, w, w, 0], [0, 0, h, h], [1, 1, 1, 1.0]]))[:2].T * k
        ImageDraw.Draw(mask).polygon([tuple(p) for p in pts], fill=255)
        mask = mask.resize((self.W, self.H), self.Image.BILINEAR)
        if radius > 0.25:
            self.skipped.add("rounded corners on clipping layers (clipped to the plain rectangle)")
        img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))
        return img

    def _filter(self, img, kind, fvals, L):
        from PIL import ImageEnhance, ImageFilter
        np = self.np
        if kind == "gaussianBlur":
            r = (fvals.get((kind, "inputRadius")) or 0) * self._px(L)
            if r <= 0.05:
                return img
            return img.convert("RGBa").filter(ImageFilter.GaussianBlur(r)).convert("RGBA")   # premultiplied: no dark fringes
        if kind == "colorMatrix":
            mtx = fvals.get((kind, "inputColorMatrix"))
            if not mtx or len(mtx) != 20:
                return img
            mtx = np.array(mtx, dtype=np.float32).reshape(4, 5)
            arr = np.asarray(img, dtype=np.float32) / 255.0
            res = arr @ mtx[:, :4].T + mtx[:, 4]
            return self.Image.fromarray((np.clip(res, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA")
        amt = fvals.get((kind, "inputAmount"))
        alpha_ch = img.getchannel("A")
        rgb = img.convert("RGB")
        if kind == "colorSaturate" and amt is not None:
            rgb = ImageEnhance.Color(rgb).enhance(max(0.0, amt))
        elif kind == "colorContrast" and amt is not None:
            rgb = ImageEnhance.Contrast(rgb).enhance(max(0.0, amt))
        elif kind == "colorBrightness" and amt is not None:
            arr = np.clip(np.asarray(rgb, dtype=np.float32) + amt * 255.0, 0, 255).astype(np.uint8)
            rgb = self.Image.fromarray(arr, "RGB")
        elif kind == "colorHueRotate":
            ang = fvals.get((kind, "inputAngle")) or 0.0
            hsv = np.asarray(rgb.convert("HSV")).copy()
            hsv[..., 0] = (hsv[..., 0].astype(np.int32) + int(round(ang / (2 * math.pi) * 255))) % 256
            rgb = self.Image.fromarray(hsv, "HSV").convert("RGB")
        out = rgb.convert("RGBA")
        out.putalpha(alpha_ch)
        return out

    def _composite(self, canvas, tmp, opacity, blend):
        np = self.np
        if not blend:
            if opacity < 0.999:
                arr = np.asarray(tmp, dtype=np.float32)
                arr[..., 3] *= opacity
                tmp = self.Image.fromarray(arr.astype(np.uint8), "RGBA")
            canvas.alpha_composite(tmp)
            return
        box = tmp.getbbox()
        if not box:
            return
        src = np.asarray(tmp.crop(box), dtype=np.float32) / 255.0
        dst = np.asarray(canvas.crop(box), dtype=np.float32) / 255.0
        s, d, al = src[..., :3], dst[..., :3], src[..., 3:4] * opacity
        if blend == "add":
            out = np.clip(d + s * al, 0, 1)
        else:
            if blend == "screen":
                m = 1 - (1 - d) * (1 - s)
            elif blend == "multiply":
                m = d * s
            elif blend == "lighten":
                m = np.maximum(d, s)
            elif blend == "darken":
                m = np.minimum(d, s)
            else:                               # overlay
                m = np.where(d < 0.5, 2 * d * s, 1 - 2 * (1 - d) * (1 - s))
            out = d * (1 - al) + m * al
        res = np.concatenate([out, dst[..., 3:4]], axis=-1)
        canvas.paste(self.Image.fromarray((res * 255 + 0.5).astype(np.uint8), "RGBA"), box[:2])

    def _clock(self, canvas, state, prev, dt):
        """A stand-in for the lock-screen clock so the composition can be judged."""
        from PIL import ImageDraw, ImageFont
        vis = {"Locked": 1.0}.get(state, 0.0)
        if dt is not None and prev != state:
            k = min(dt / 0.35, 1.0)
            vis = {"Locked": 1.0}.get(prev, 0.0) * (1 - k) + vis * k
        if vis <= 0.01:
            return
        layer = self.Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        try:
            big = ImageFont.load_default(size=self.H * 0.125)
            small = ImageFont.load_default(size=self.H * 0.03)
        except TypeError:                # Pillow < 10.1
            return
        col = (255, 255, 255, int(235 * vis))
        d.text((self.W / 2, self.H * 0.105), "Tuesday, 9 January", font=small, fill=col, anchor="mm")
        d.text((self.W / 2, self.H * 0.185), "9:41", font=big, fill=col, anchor="mm")
        canvas.alpha_composite(layer)


def stills(path, out_dir, t=3.0, scale=None, clock=False, tilt=(0.0, 0.0)):
    """Write one PNG per state (and per appearance, if the wallpaper has both); return the file names."""
    import os
    r = Renderer(path, scale)
    os.makedirs(out_dir, exist_ok=True)
    out = []
    for ap in (("light", "dark") if r.has_appearance else ("light",)):
        for s in ("Locked", "Unlock", "Sleep"):
            p = os.path.join(out_dir, "preview_%s%s.png" % (s, "_Dark" if ap == "dark" else ""))
            r.render(s, t, clock=clock, appearance=ap, tilt=tilt).save(p)
            out.append(p)
    return out, r.skipped


def gif(path, out_path, fps=15, scale=1, hold=2.0, clock=True, sequence=None, appearance=None):
    """Animated preview walking through the states, including the transitions.

    ``sequence`` items are state names, optionally with an appearance: ``"Locked:dark"``.
    By default a wallpaper with light/dark states is shown in light, then switches to dark.
    ``appearance`` ("light"/"dark") forces one appearance for the default sequence.
    Gyro wallpapers are additionally tilted in a slow circle.
    """
    r = Renderer(path, scale)
    if sequence is None:
        sequence = ["Sleep", "Locked", "Unlock", "Locked"]
        if appearance:
            sequence = ["%s:%s" % (s, appearance) for s in sequence]
        elif r.has_appearance:
            sequence += ["Locked:dark", "Unlock:dark", "Locked:dark"]
    steps = [(s.split(":") + ["light"])[:2] for s in sequence]
    frames, t, (prev, prev_ap) = [], 0.0, steps[0]
    for i, (s, ap) in enumerate(steps):
        seg = 0.6 if i == 0 else hold
        for k in range(int(seg * fps)):
            tilt = (math.sin(t * 2.2), math.cos(t * 2.2) * 0.7) if r._tilt else (0.0, 0.0)
            frames.append(r.render(s, t, prev=prev, dt=k / fps if i else None, clock=clock,
                                   appearance=ap, prev_appearance=prev_ap, tilt=tilt))
            t += 1 / fps
        prev, prev_ap = s, ap
    pal = [f.quantize(colors=128, method=0, dither=0) for f in frames]
    pal[0].save(out_path, save_all=True, append_images=pal[1:], duration=int(1000 / fps), loop=0, optimize=False)
    return out_path, len(frames), r.skipped
