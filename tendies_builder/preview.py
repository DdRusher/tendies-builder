"""Software renderer for previews. Requires Pillow and NumPy.

It reads the CAML that is actually inside the archive (not the Python model), so what
you see is what was serialized. It understands plain layers, images, solid colours,
states, spring/basic transitions and numeric keyframe loops. Particles, gradients,
text, shapes and filters are skipped and reported in ``Renderer.skipped``.
"""
from __future__ import annotations

import io
import math
import re
import urllib.parse

from .archive import Tendies, q, strip
from .model import Basic, Spring

ORDER = ("Background", "Wallpaper", "Floating", "Foreground")


def _floats(s, n, default=0.0):
    try:
        v = [float(x) for x in (s or "").split()]
    except ValueError:
        v = []
    return v + [default] * (n - len(v))


def _anim_from(el):
    if el is None:
        return Basic(0.0001)
    if el.get("type") == "CASpringAnimation":
        return Spring(float(el.get("damping", 10)), float(el.get("mass", 1)), float(el.get("stiffness", 100)),
                      float(el.get("duration", 1)), float(el.get("beginTime", 0) or 0))
    return Basic(max(float(el.get("duration", 0.25)), 0.0001))


class Renderer:
    def __init__(self, path, scale=None, wallpaper=0):
        import numpy as np
        from PIL import Image
        self.np, self.Image = np, Image
        self.t = path if isinstance(path, Tendies) else Tendies(path)
        self.wp = self.t.wallpapers[wallpaper]
        self.w, self.h = self.wp.size
        self.scale = scale or self.wp.device_scale
        self.W, self.H = round(self.w * self.scale), round(self.h * self.scale)
        self.skipped = set()
        self._img = {}
        self._progress = {}
        self.bundles = [self.wp.bundles[r] for r in ORDER if r in self.wp.bundles and self.wp.bundles[r].root is not None]
        self._states = {b.role: b.states() for b in self.bundles}
        self._trans = {b.role: b.transitions() for b in self.bundles}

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
        va = st.get(a, {}).get((lid, kp))
        vb = st.get(b, {}).get((lid, kp))
        va = base if va is None else float(va)
        vb = base if vb is None else float(vb)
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
        return va + (vb - va) * self._progress[key].progress(dt)

    @staticmethod
    def _loop_value(an, t):
        vals_el = an.find(q("values"))
        if vals_el is None or len(vals_el) < 2:
            return None
        d = float(an.get("duration", 1) or 1) / (float(an.get("speed", 1) or 1) or 1)
        x = (t / d) if d > 0 else 0
        if an.get("autoreverses") == "1":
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
            i = max(j for j in range(n) if kts[j] <= x + 1e-9)
            return urllib.parse.unquote(vals_el[i].get("src"))
        try:
            vals = [float(v.get("value")) for v in vals_el]
        except (TypeError, ValueError):
            return None
        for i in range(n - 1):
            if kts[i] <= x <= kts[i + 1] and kts[i + 1] > kts[i]:
                return vals[i] + (vals[i + 1] - vals[i]) * (x - kts[i]) / (kts[i + 1] - kts[i])
        return vals[-1]

    # ------------------------------------------------------------------ drawing
    def render(self, state="Locked", t=0.0, prev=None, dt=None, background=(0, 0, 0), clock=False,
               appearance="light", prev_appearance=None):
        """Render one frame. ``prev``/``dt`` describe a transition in progress.

        ``state`` is Locked, Unlock or Sleep; ``appearance`` is "light" or "dark" and only
        matters for wallpapers that have separate states for the two.
        """
        np = self.np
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
        lid = e.get("id")
        bx, by, w, h = _floats(e.get("bounds"), 4)
        px, py = _floats(e.get("position"), 2)
        ax, ay = _floats(e.get("anchorPoint"), 2, 0.5) if e.get("anchorPoint") else (0.5, 0.5)
        sx = sy = 1.0
        rot = tx = ty = 0.0
        tr = e.get("transform") or ""
        m = re.search(r"scale\(([-\d.e]+)(?:,\s*([-\d.e]+))?", tr)
        if m:
            sx = float(m.group(1))
            sy = float(m.group(2)) if m.group(2) else sx
        m = re.search(r"rotate\(([-\d.e]+)deg\)", tr)
        if m:
            rot = math.radians(float(m.group(1)))
        if tr and not re.fullmatch(r"\s*((scale\([^)]*\)|rotate\([-\d.e]+deg\))\s*)*", tr):
            self.skipped.add("transform " + tr.split("(")[0])
        op = float(e.get("opacity", 1))
        hidden = float(e.get("hidden", 0) or 0)
        src = None
        c = e.find(q("contents"))
        if c is not None and c.get("src"):
            src = urllib.parse.unquote(c.get("src"))

        def val(kp, base):
            return self._mix(b, lid, kp, base, a, s, dt) if lid else base

        px, py, op = val("position.x", px), val("position.y", py), val("opacity", op)
        w, h = val("bounds.size.width", w), val("bounds.size.height", h)
        sxy = val("transform.scale.xy", None)
        if sxy is not None:
            sx = sy = sxy
        sx, sy, rot = val("transform.scale.x", sx), val("transform.scale.y", sy), val("transform.rotation.z", rot)
        tx, ty = val("transform.translation.x", tx), val("transform.translation.y", ty)
        if lid and (lid, "hidden") in self._states[b.role].get(s, {}):
            hidden = float(self._states[b.role][s][(lid, "hidden")])
        an = e.find(q("animations"))
        for x in (an if an is not None else ()):
            v = self._loop_value(x, t)
            kp = x.get("keyPath")
            if v is None:
                continue
            if kp == "contents" and isinstance(v, str):
                src = v
            elif isinstance(v, str):
                continue
            elif kp == "opacity": op = v
            elif kp == "position.x": px = v
            elif kp == "position.y": py = v
            elif kp == "transform.scale.xy": sx = sy = v
            elif kp == "transform.scale.x": sx = v
            elif kp == "transform.scale.y": sy = v
            elif kp == "transform.rotation.z": rot = v
            elif kp == "transform.translation.x": tx = v
            elif kp == "transform.translation.y": ty = v
            elif kp == "bounds.size.width": w = v
            elif kp == "bounds.size.height": h = v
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
        if tag not in ("CALayer", "CATransformLayer"):
            self.skipped.add(tag)
        child_y_up = (not y_up) if (e.get("geometryFlipped") == "1" and not is_root) else y_up
        if is_root:
            child_y_up = y_up
        sub = e.find(q("sublayers"))
        kids = list(sub) if sub is not None else []
        bg = e.find(q("backgroundColor"))
        has_own = src is not None or (bg is not None and bg.get("value"))
        # true group opacity needs an off-screen pass; only do it when it can make a visible difference
        if op < 0.999 and e.get("allowsGroupOpacity") != "0" and (len(kids) + (1 if has_own else 0)) >= 2 and not is_root:
            tmp = self.Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
            self._content(tmp, b, src, bg, L, w, h, 1.0)
            for k in kids:
                self._draw(tmp, b, k, L, 1.0, t, a, s, dt, h, child_y_up)
            arr = np.asarray(tmp, dtype=np.float32)
            arr[..., 3] *= op * alpha
            canvas.alpha_composite(self.Image.fromarray(arr.astype(np.uint8), "RGBA"))
            return
        alpha *= op
        self._content(canvas, b, src, bg, L, w, h, alpha)
        for k in kids:
            self._draw(canvas, b, k, L, alpha, t, a, s, dt, h, child_y_up)

    def _content(self, canvas, b, src, bg, L, w, h, alpha):
        np = self.np
        if w <= 0 or h <= 0:
            return
        img = None
        if src:
            img = self._image(b, src)
        elif bg is not None and bg.get("value"):
            col = _floats(bg.get("value"), 4, 1.0)
            if bg.get("opacity"):
                col[3] = float(bg.get("opacity"))
            img = self.Image.new("RGBA", (2, 2), tuple(int(max(0, min(1, x)) * 255) for x in col))
        if img is None:
            return
        A = L @ np.array([[w / img.width, 0, 0], [0, h / img.height, 0], [0, 0, 1.0]])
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
            big = ImageFont.load_default(size=self.h * 0.125 * self.scale)
            small = ImageFont.load_default(size=self.h * 0.03 * self.scale)
        except TypeError:                # Pillow < 10.1
            return
        col = (255, 255, 255, int(235 * vis))
        d.text((self.W / 2, self.H * 0.105), "Tuesday, 9 January", font=small, fill=col, anchor="mm")
        d.text((self.W / 2, self.H * 0.185), "9:41", font=big, fill=col, anchor="mm")
        canvas.alpha_composite(layer)


def stills(path, out_dir, t=3.0, scale=None, clock=False):
    """Write one PNG per state (and per appearance, if the wallpaper has both); return the file names."""
    import os
    r = Renderer(path, scale)
    os.makedirs(out_dir, exist_ok=True)
    out = []
    for ap in (("light", "dark") if r.has_appearance else ("light",)):
        for s in ("Locked", "Unlock", "Sleep"):
            p = os.path.join(out_dir, "preview_%s%s.png" % (s, "_Dark" if ap == "dark" else ""))
            r.render(s, t, clock=clock, appearance=ap).save(p)
            out.append(p)
    return out, r.skipped


def gif(path, out_path, fps=15, scale=1, hold=2.0, clock=True, sequence=None, appearance=None):
    """Animated preview walking through the states, including the transitions.

    ``sequence`` items are state names, optionally with an appearance: ``"Locked:dark"``.
    By default a wallpaper with light/dark states is shown in light, then switches to dark.
    ``appearance`` ("light"/"dark") forces one appearance for the default sequence.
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
            frames.append(r.render(s, t, prev=prev, dt=k / fps if i else None, clock=clock,
                                   appearance=ap, prev_appearance=prev_ap))
            t += 1 / fps
        prev, prev_ap = s, ap
    pal = [f.quantize(colors=128, method=0, dither=0) for f in frames]
    pal[0].save(out_path, save_all=True, append_images=pal[1:], duration=int(1000 / fps), loop=0, optimize=False)
    return out_path, len(frames), r.skipped
