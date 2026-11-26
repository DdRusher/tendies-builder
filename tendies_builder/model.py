"""Layer model and CAML serialization.

The CAML dialect written here mirrors what Apple's internal "Mica" tool emits and
what PosterBoard's CollectionsPoster extension loads:

* root layer: ``bounds`` = screen size in points, ``geometryFlipped="1"`` (y grows
  downwards, origin top-left), ``position`` = centre
* exactly three states: ``Locked`` / ``Unlock`` / ``Sleep`` - or, when a document uses
  ``dark=`` values, the six states ``Locked Light`` ... ``Sleep Dark``
* a (layer, keyPath) pair overridden in one state must be overridden in all three,
  otherwise the transition does not animate
* six ``LKStateTransition`` entries, one ``LKStateTransitionElement`` per override
* looping animations live in ``<animations>``; the first is written as
  ``<animation>``, the following ones as ``<p key="animation-N">``
"""
from __future__ import annotations

import math
import urllib.parse

NS = "http://www.apple.com/CoreAnimation/1.0"
STATES = ("Locked", "Unlock", "Sleep")
TRANSITIONS = (("*", "Unlock"), ("Unlock", "*"), ("*", "Locked"), ("Locked", "*"), ("*", "Sleep"), ("Sleep", "*"))
APPEARANCES = ("Light", "Dark")
#: state names of a document that distinguishes light and dark appearance (iOS 17+)
APPEARANCE_STATES = tuple("%s %s" % (s, a) for a in APPEARANCES for s in STATES)
#: Apple's own naming: Lock/Home/Sleep x orientation [x Light/Dark]
APPLE_STATES = {"Locked": "Lock", "Unlock": "Home", "Sleep": "Sleep"}
APPLE_ORIENTATIONS = ("PortraitUp", "LandscapeLeft", "PortraitDown", "LandscapeRight")
APPEARANCE_TRANSITIONS = tuple((f if f == "*" else "%s %s" % (f, a), t if t == "*" else "%s %s" % (t, a))
                               for a in APPEARANCES for f, t in TRANSITIONS)

#: logical screen sizes in points, and the "logicalScreenClass" string PosterBoard uses
DEVICES = {
    "iphone-se": (375, 667, "375w-667h@2x~iphone"),      # SE 2/3, 6/7/8
    "iphone-plus": (414, 736, "414w-736h@3x~iphone"),    # 6/7/8 Plus
    "iphone-mini": (375, 812, "375w-812h@3x~iphone"),    # X/XS/11 Pro/12 mini/13 mini
    "iphone": (390, 844, "390w-844h@3x~iphone"),         # 12/13/14 (CAPlayground default)
    "iphone-pro": (393, 852, "393w-852h@3x~iphone"),     # 14 Pro/15/16
    "iphone-max": (430, 932, "430w-932h@3x~iphone"),     # 14 Pro Max/15 Plus/16 Plus
    "iphone-16-pro": (402, 874, "402w-874h@3x~iphone"),
    "iphone-16-pro-max": (440, 956, "440w-956h@3x~iphone"),
}

#: keyPaths that are known (from real-world wallpapers) to work in states
STATE_KEYPATHS = {
    "position.x", "position.y", "opacity", "hidden", "zPosition", "cornerRadius",
    "transform.scale.xy", "transform.scale.x", "transform.scale.y", "transform.rotation.z",
    "transform.translation.x", "transform.translation.y", "bounds.size.width", "bounds.size.height",
}
#: CAFilter name -> the input a single number controls
FILTERS = {"gaussianBlur": "inputRadius", "colorSaturate": "inputAmount", "colorContrast": "inputAmount",
           "colorBrightness": "inputAmount", "colorHueRotate": "inputAngle", "CISepiaTone": "inputIntensity",
           "colorMatrix": "inputColorMatrix"}
#: the sepia filter (a CIFilter with a child element) and the colour matrix are written as constants only
FILTER_KEYPATHS = {"filters.%s.%s" % kv for kv in FILTERS.items() if kv[0] not in ("CISepiaTone", "colorMatrix")}


def color_matrix(r=(1, 0, 0), g=(0, 1, 0), b=(0, 0, 1), bias=(0, 0, 0), alpha=1.0):
    """The 20 numbers of a ``colorMatrix`` filter: each output channel as a mix of the
    input channels. ``r``, ``g``, ``b`` are the (red, green, blue) weights that make up
    the new red, green and blue; ``bias`` is added to each (0..1); ``alpha`` scales
    opacity. The defaults change nothing. Greyscale, for example::

        lum = (0.2126, 0.7152, 0.0722)
        layer.filter("colorMatrix", color_matrix(lum, lum, lum))
    """
    rows = [tuple(r) + (0, bias[0]), tuple(g) + (0, bias[1]), tuple(b) + (0, bias[2]), (0, 0, 0, alpha, 0)]
    return [float(v) for row in rows for v in row]
#: keyPaths whose values are colours ("r g b" / "r g b a") instead of numbers
COLOR_KEYPATHS = {"backgroundColor", "fillColor", "strokeColor"}
STATE_KEYPATHS |= {"transform.rotation.x", "transform.rotation.y", "borderWidth", "backgroundColor",
                   "strokeStart", "strokeEnd", "lineWidth"} | FILTER_KEYPATHS
LOOP_KEYPATHS = (STATE_KEYPATHS - {"hidden", "zPosition"}) | {"colors", "fillColor", "strokeColor"}

#: friendly blend mode names -> compositingFilter names
BLEND_MODES = {
    "add": "plusL", "screen": "screenBlendMode", "multiply": "multiplyBlendMode", "overlay": "overlayBlendMode",
    "lighten": "lightenBlendMode", "darken": "darkenBlendMode", "color-dodge": "colorDodgeBlendMode",
    "color-burn": "colorBurnBlendMode", "soft-light": "softLightBlendMode", "hard-light": "hardLightBlendMode",
    "difference": "differenceBlendMode", "exclusion": "exclusionBlendMode", "hue": "hueBlendMode",
    "saturation": "saturationBlendMode", "color": "colorBlendMode", "luminosity": "luminosityBlendMode",
}

EMITTER_CELL_ATTRS = {
    "birthRate", "lifetime", "lifetimeRange", "velocity", "velocityRange", "emissionLongitude", "emissionLatitude",
    "emissionRange", "scale", "scaleRange", "scaleSpeed", "spin", "spinRange", "rotation", "rotationRange",
    "xAcceleration", "yAcceleration", "alphaRange", "alphaSpeed", "color", "contentsScale", "beginTime", "fillMode",
}


def num(v) -> str:
    """Format a number the way Mica does: ints without a dot, reals with <= 4 decimals."""
    if isinstance(v, str):
        return v
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return ("%.4f" % v).rstrip("0").rstrip(".")


def typed(v):
    return ("integer" if abs(v - round(v)) < 1e-9 else "real"), num(v)


def color_attrs(c) -> str:
    """``"r g b"`` or ``"r g b a"`` -> the attributes CAML uses: value="r g b" [opacity="a"]."""
    parts = str(c).split()
    if len(parts) not in (3, 4):
        raise ValueError("a colour is 'r g b' or 'r g b a' with components in 0..1, got %r" % (c,))
    [float(x) for x in parts]
    a = 'value="%s"' % " ".join(parts[:3])
    if len(parts) == 4 and float(parts[3]) < 1:
        a += ' opacity="%s"' % parts[3]
    return a


def value_xml(tag, v) -> str:
    """``<tag type=... value=.../>`` for a number or a colour."""
    if isinstance(v, str):
        return '<%s type="CGColor" %s/>' % (tag, color_attrs(v))
    return '<%s type="%s" value="%s"/>' % ((tag,) + typed(v))


def bake_phase(key_times, values, phase):
    """Rewrite a piecewise-linear loop f(t) as g(t) = f((t + phase) mod 1).

    This desynchronises loops without the ``timeOffset`` attribute, which is rare in
    real wallpapers. A jump at the wrap point is expressed with two equal keyTimes.
    """
    if phase < 1e-6 or phase > 1 - 1e-6:
        return list(key_times), list(values)

    def f(t):
        for i in range(len(key_times) - 1):
            if key_times[i] <= t <= key_times[i + 1]:
                k = (t - key_times[i]) / max(key_times[i + 1] - key_times[i], 1e-9)
                return values[i] + (values[i + 1] - values[i]) * k
        return values[-1]

    pts = [(0.0, f(phase))]
    pts += [(kt - phase, v) for kt, v in zip(key_times, values) if kt - phase > 1e-6]
    pts += [(kt - phase + 1, v) for kt, v in zip(key_times, values) if kt - phase < -1e-6]
    pts.append((1.0, f(phase)))
    out = [pts[0]]
    for t, v in pts[1:]:
        if abs(t - out[-1][0]) < 1e-6 and abs(v - out[-1][1]) < 1e-6:
            continue
        out.append((t, v))
    return [round(t, 4) for t, _ in out], [round(v, 3) for _, v in out]


# --------------------------------------------------------------------------- transitions
class Spring:
    """State transition driven by a CASpringAnimation.

    ``duration`` is the animation's running time, *not* the settling time: if the
    spring needs longer than ``duration`` to settle it is cut off. Critical damping
    (no overshoot) is ``2 * sqrt(stiffness * mass)``; see :meth:`critical`.
    """

    def __init__(self, damping=50, mass=2, stiffness=300, duration=0.8, delay=0.0):
        self.damping, self.mass, self.stiffness, self.duration, self.delay = damping, mass, stiffness, duration, delay

    @classmethod
    def critical(cls, stiffness=120, mass=2, duration=None, delay=0.0):
        """A spring that reaches its target as fast as possible without overshooting."""
        omega = math.sqrt(stiffness / mass)
        if duration is None:
            duration = round(max(0.3, 9.0 / omega), 2)   # ~99.9 % settled
        return cls(round(2 * math.sqrt(stiffness * mass), 2), mass, stiffness, duration, delay)

    def settling_time(self) -> float:
        """Rough time to get within 1 % of the target (used by lint and preview)."""
        return _settle(self)

    def progress(self, t: float) -> float:
        """Normalised position (0 -> 1) at time t after the transition started."""
        t -= self.delay
        if t <= 0:
            return 0.0
        if t >= self.duration:
            return 1.0
        return _spring_pos(self, t)

    def xml(self, key_path):
        a = 'type="CASpringAnimation" damping="%s" mass="%s" stiffness="%s" velocity="0" mica_autorecalculatesDuration="1" keyPath="%s"' % (
            num(self.damping), num(self.mass), num(self.stiffness), key_path)
        if self.delay:
            a += ' beginTime="%s"' % num(self.delay)
        return "<animation %s duration=\"%s\" fillMode=\"backwards\"/>" % (a, num(self.duration))


class Basic:
    """State transition driven by a CABasicAnimation (default ease timing)."""

    delay = 0.0

    def __init__(self, duration=1.0):
        self.duration = duration

    def settling_time(self):
        return self.duration

    def progress(self, t):
        x = min(max(t / self.duration, 0.0), 1.0)
        return x * x * (3 - 2 * x)

    def xml(self, key_path):
        return '<animation type="CABasicAnimation" keyPath="%s" duration="%s" fillMode="backwards"/>' % (key_path, num(self.duration))


def _spring_pos(s, t, dt=0.002):
    x, v = 0.0, 0.0
    for _ in range(int(t / dt)):
        a = (s.stiffness * (1 - x) - s.damping * v) / s.mass
        v += a * dt
        x += v * dt
    return x


def _settle(s, dt=0.004, limit=20.0):
    x, v, t, last = 0.0, 0.0, 0.0, 0.0
    while t < limit:
        a = (s.stiffness * (1 - x) - s.damping * v) / s.mass
        v += a * dt
        x += v * dt
        t += dt
        if abs(1 - x) > 0.01:
            last = t
    return last + s.delay


# --------------------------------------------------------------------------- layers
class Loop:
    """An endlessly repeating CAKeyframeAnimation attached to a layer."""

    def __init__(self, key_path, values, duration, key_times=None, offset=0.0, autoreverses=False, max_fps=None):
        if key_path not in LOOP_KEYPATHS:
            raise ValueError("unsupported loop keyPath %r (supported: %s)" % (key_path, sorted(LOOP_KEYPATHS)))
        if len(values) < 2:
            raise ValueError("a loop needs at least two values")
        self.numeric = not isinstance(values[0], (str, list, tuple))
        if (key_path in COLOR_KEYPATHS or key_path == "colors") == self.numeric:
            raise ValueError("%s needs %s values" % (key_path, "colour" if self.numeric else "numeric"))
        if not self.numeric:
            if offset:
                raise ValueError("offset= is only available for numeric loops")
            for v in values:
                [color_attrs(c) for c in ([v] if isinstance(v, str) else v)]
        if key_times is None:
            key_times = [i / (len(values) - 1) for i in range(len(values))]
        if len(key_times) != len(values) or key_times[0] != 0 or key_times[-1] != 1 or sorted(key_times) != list(key_times):
            raise ValueError("key_times must start at 0, end at 1, be non-decreasing and match values in length")
        if offset:
            key_times, values = bake_phase(key_times, values, (offset / duration) % 1.0)
        self.key_path, self.values, self.duration, self.key_times = key_path, list(values), duration, list(key_times)
        self.autoreverses, self.max_fps = autoreverses, max_fps

    def xml(self, index, pad):
        a = 'type="CAKeyframeAnimation" keyPath="%s"' % self.key_path
        if self.autoreverses:
            a += ' autoreverses="1"'
        a += ' beginTime="1e-100" duration="%s" fillMode="both"' % num(self.duration)
        if self.max_fps:  # experimental: only seen in a couple of real wallpapers
            a += ' preferredFrameRateRangeMaximum="%d" preferredFrameRateRangeMinimum="0" preferredFrameRateRangePreferred="0"' % self.max_fps
        a += ' removedOnCompletion="0" repeatCount="inf"'
        tag = "animation" if index == 0 else "p"
        head = "<animation " if index == 0 else '<p key="animation-%d" ' % index
        o = [pad + head + a + ">", pad + "  <keyTimes>"]
        o += [pad + '    <%s value="%s"/>' % typed(k) for k in self.key_times]
        o += [pad + "  </keyTimes>", pad + "  <values>"]
        for v in self.values:
            if self.numeric:
                o.append(pad + '    <%s value="%s"/>' % typed(v))
            elif isinstance(v, str):
                o.append(pad + "    <CGColor %s/>" % color_attrs(v))
            else:                                   # gradient "colors": one array of stops per keyframe
                o.append(pad + "    <NSArray>" + "".join("<CGColor %s/>" % color_attrs(c) for c in v) + "</NSArray>")
        o += [pad + "  </values>", pad + "</%s>" % tag]
        return o


class Frames:
    """An image sequence played in a loop (what CAPlayground calls a video layer)."""

    key_path = "contents"

    def __init__(self, images, duration, autoreverses=False):
        if len(images) < 2:
            raise ValueError("a frame sequence needs at least two images")
        self.images, self.duration, self.autoreverses = list(images), duration, autoreverses

    def xml(self, index, pad):
        tag = "animation" if index == 0 else "p"
        head = "<animation " if index == 0 else '<p key="animation-%d" ' % index
        o = [pad + head + 'type="CAKeyframeAnimation" calculationMode="linear" keyPath="contents" autoreverses="%d" '
             'beginTime="1e-100" duration="%s" removedOnCompletion="0" repeatCount="inf" repeatDuration="0" speed="1" '
             'timeOffset="0">' % (1 if self.autoreverses else 0, num(self.duration)), pad + "  <values>"]
        o += [pad + '    <CGImage src="assets/%s"/>' % urllib.parse.quote(n) for n in self.images]
        o += [pad + "  </values>", pad + "</%s>" % tag]
        return o


class Layer:
    """A CALayer. ``pos`` is the position of the anchor point in the parent, in points.

    ``rotation`` is in degrees (state and loop values for ``transform.rotation.z``
    are in radians, as Core Animation expects).
    ``image`` is the name of an asset registered with :meth:`Document.asset`.
    ``color`` is ``"r g b"`` or ``"r g b a"`` with components in 0..1.
    ``group_opacity=False`` writes ``allowsGroupOpacity="0"``, which avoids an
    off-screen render pass when the layer is translucent (see docs/PERFORMANCE.md).
    ``border_width`` / ``border_color`` draw an outline, ``clip=True`` (masksToBounds)
    cuts children off at the layer's (rounded) bounds.
    ``blend`` is a blend mode: a key of :data:`BLEND_MODES` such as ``"add"`` or
    ``"screen"``, or a raw compositingFilter name.
    ``rotation_x`` / ``rotation_y`` (degrees) tilt the layer in 3D; they only look
    three-dimensional below a :class:`TransformLayer` with ``perspective``.
    """

    tag = "CALayer"
    contents_format = "RGBA8"

    def __init__(self, name, size, pos, image=None, opacity=1.0, scale=1.0, rotation=0.0, anchor=(0.5, 0.5),
                 color=None, corner_radius=0.0, z=0.0, hidden=False, group_opacity=True, id=None,
                 border_width=0.0, border_color=None, clip=False, blend=None, rotation_x=0.0, rotation_y=0.0):
        self.name, self.size, self.pos, self.image = name, tuple(size), tuple(pos), image
        self.opacity, self.scale, self.rotation, self.anchor = opacity, scale, rotation, tuple(anchor)
        self.color, self.corner_radius, self.z, self.hidden, self.group_opacity = color, corner_radius, z, hidden, group_opacity
        self.id = id
        self.border_width, self.border_color, self.clip = border_width, border_color, clip
        self.blend = BLEND_MODES.get(blend, blend)
        self.rotation_x, self.rotation_y = rotation_x, rotation_y
        if color:
            color_attrs(color)
        if border_color:
            color_attrs(border_color)
        self.children: list[Layer] = []
        self.loops: list[Loop] = []
        self.filters: list[tuple] = []
        self.mask_layer = None

    def filter(self, kind, value):
        """Add a CAFilter: ``gaussianBlur`` (radius in points), ``colorSaturate``,
        ``colorContrast``, ``colorBrightness`` (amounts; 1, 1 and 0 are neutral) or
        ``colorHueRotate`` (radians), or ``CISepiaTone`` (intensity 0..1, constant only), or ``colorMatrix`` (20 numbers, see
        :func:`color_matrix`; constant only). Filters need an off-screen pass and a blur is the
        most expensive thing a wallpaper can do: blur the image file instead when the
        radius never changes. Animate one with the keyPath ``filters.<kind>.<input>``.
        """
        if kind not in FILTERS:
            raise ValueError("unsupported filter %r (supported: %s)" % (kind, sorted(FILTERS)))
        if any(k == kind for k, _ in self.filters):
            raise ValueError("%s already has a %s filter" % (self.name, kind))
        if kind == "colorMatrix":
            value = [float(v) for v in value]
            if len(value) != 20:
                raise ValueError("a colorMatrix needs 20 numbers (4 rows of r g b a bias)")
        self.filters.append((kind, value))
        return self

    def mask(self, layer):
        """Show this layer (and its children) only where ``layer`` is opaque.

        The mask is positioned like a child, in this layer's own coordinates. Its
        colour does not matter, only its alpha: a :class:`Shape` gives a hard-edged
        cut-out, a :class:`Gradient` or an image with soft alpha gives a soft one.
        The mask can be animated with states and loops like any other layer. A masked
        layer needs an off-screen render pass (see docs/PERFORMANCE.md).
        """
        if layer.children or layer.mask_layer:
            raise ValueError("a mask cannot have children or a mask of its own")
        self.mask_layer = layer
        return self

    def frames(self, images, duration=None, fps=None, autoreverses=False):
        """Play asset images as a looping sequence. Give ``duration`` (seconds per
        cycle) or ``fps``. Every frame is a full texture in memory - keep them few
        and small (see docs/PERFORMANCE.md)."""
        if (duration is None) == (fps is None):
            raise ValueError("give either duration= or fps=")
        if any(l.key_path == "contents" for l in self.loops):
            raise ValueError("%s already has a frame sequence" % self.name)
        self.loops.append(Frames(images, duration if duration is not None else len(images) / fps, autoreverses))
        if self.image is None:
            self.image = images[0]
        return self

    def images(self):
        """Names of all assets this layer itself refers to."""
        out = [self.image] if self.image else []
        for lp in self.loops:
            out += getattr(lp, "images", [])
        return out + [c["image"] for c in getattr(self, "cells", [])]

    def add(self, *layers):
        self.children.extend(layers)
        return self

    def loop(self, key_path, values, duration, **kw):
        if any(l.key_path == key_path for l in self.loops):
            raise ValueError("%s already has a loop on %s" % (self.name, key_path))
        self.loops.append(Loop(key_path, values, duration, **kw))
        return self

    def walk(self):
        yield self
        if self.mask_layer:
            yield self.mask_layer
        for c in self.children:
            yield from c.walk()

    # -- serialization
    def _attrs(self):
        a = []
        if self.id:
            a.append('id="%s"' % self.id)
        a += self._extra_attrs()
        a += ['allowsEdgeAntialiasing="1"', 'allowsGroupOpacity="%d"' % (1 if self.group_opacity else 0)]
        if self.anchor != (0.5, 0.5):
            a.append('anchorPoint="%s %s"' % (num(self.anchor[0]), num(self.anchor[1])))
        if self.border_width:
            a.append('borderWidth="%s"' % num(self.border_width))
        a += ['bounds="0 0 %s %s"' % (num(self.size[0]), num(self.size[1])),
              'contentsFormat="%s"' % self.contents_format, 'cornerCurve="circular"']
        if self.corner_radius:
            a.append('cornerRadius="%s"' % num(self.corner_radius))
        a.append('hidden="%d"' % (1 if self.hidden else 0))
        if self.clip:
            a.append('masksToBounds="1"')
        a.append('name="%s"' % _esc(self.name))
        if self.opacity != 1.0:
            a.append('opacity="%s"' % num(self.opacity))
        a.append('position="%s %s"' % (num(self.pos[0]), num(self.pos[1])))
        tr = []
        if self.rotation:
            tr.append("rotate(%sdeg)" % num(self.rotation))
        if self.rotation_y:
            tr.append("rotate(%sdeg, 0, 1, 0)" % num(self.rotation_y))
        if self.rotation_x:
            tr.append("rotate(%sdeg, 1, 0, 0)" % num(self.rotation_x))
        if self.scale != 1.0:
            tr.append("scale(%s, %s, 1)" % (num(self.scale), num(self.scale)))
        if tr:
            a.append('transform="%s"' % " ".join(tr))
        if self.z:
            a.append('zPosition="%s"' % num(self.z))
        return a

    def _extra_attrs(self):
        return []

    def _extra_xml(self, pad):
        return []

    def xml(self, ind=0):
        p = "  " * ind
        o = [p + "<%s %s>" % (self.tag, " ".join(self._attrs()))]
        if self.color:
            o.append(p + "  <backgroundColor %s/>" % color_attrs(self.color))
        if self.border_width and self.border_color:
            o.append(p + "  <borderColor %s/>" % color_attrs(self.border_color))
        if self.image:
            o.append(p + '  <contents type="CGImage" src="assets/%s"/>' % urllib.parse.quote(self.image))
        if self.blend:
            o.append(p + '  <compositingFilter type="CAFilter" filter="%s" name="%s"/>' % (self.blend, self.blend))
        if self.filters:
            o.append(p + "  <filters>")
            for kind, v in self.filters:
                if kind == "CISepiaTone":
                    o += [p + '    <CIFilter filter="CISepiaTone" name="CISepiaTone" enabled="true">',
                          p + '      <inputIntensity type="real" value="%s"/>' % num(v), p + "    </CIFilter>"]
                    continue
                if kind == "colorMatrix":
                    o.append(p + '    <CAFilter filter="colorMatrix" name="colorMatrix" inputColorMatrix="matrix(%s)"/>'
                             % " ".join(num(x) for x in v))
                    continue
                extra = ' inputQuality="default" inputHardEdges="0"' if kind == "gaussianBlur" else ""
                o.append(p + '    <CAFilter filter="%s" name="%s" %s="%s"%s/>' % (kind, kind, FILTERS[kind], num(v), extra))
            o.append(p + "  </filters>")
        o += self._extra_xml(p + "  ")
        if self.mask_layer:
            mx = self.mask_layer.xml(ind + 1)
            mx[0] = mx[0].replace("<%s " % self.mask_layer.tag, '<mask type="%s" ' % self.mask_layer.tag, 1)
            mx[-1] = p + "  </mask>"
            o += mx
        if self.children:
            o.append(p + "  <sublayers>")
            for c in self.children:
                o += c.xml(ind + 2)
            o.append(p + "  </sublayers>")
        if self.loops:
            o.append(p + "  <animations>")
            for i, lp in enumerate(self.loops):
                o += lp.xml(i, p + "    ")
            o.append(p + "  </animations>")
        o.append(p + "</%s>" % self.tag)
        return o


class Emitter(Layer):
    """A CAEmitterLayer (particle system). EXPERIMENTAL: the built-in preview cannot
    draw particles, so tune it on a device.

    ``emitter_pos`` is in the layer's own coordinates (Core Animation's default is
    (0, 0), i.e. the corner, which is rarely what you want - here it defaults to the
    centre of the layer). ``cells`` is a list of dicts: ``{"image": "dot.png",
    "birthRate": 2, "lifetime": 10, "velocity": 20, ...}``.
    """

    tag = "CAEmitterLayer"

    def __init__(self, name, size, pos, cells, shape="rectangle", emitter_size=None, emitter_pos=None, render_mode=None, **kw):
        super().__init__(name, size, pos, **kw)
        self.shape, self.render_mode = shape, render_mode
        self.emitter_size = emitter_size or self.size
        self.emitter_pos = emitter_pos or (self.size[0] / 2, self.size[1] / 2)
        for c in cells:
            bad = set(c) - EMITTER_CELL_ATTRS - {"image", "name"}
            if bad or "image" not in c:
                raise ValueError("emitter cell needs 'image' and only known attributes; unknown: %s" % sorted(bad))
        self.cells = cells

    def _extra_attrs(self):
        a = ['emitterPosition="%s %s"' % (num(self.emitter_pos[0]), num(self.emitter_pos[1])),
             'emitterShape="%s"' % self.shape, 'emitterSize="%s %s"' % (num(self.emitter_size[0]), num(self.emitter_size[1]))]
        if self.render_mode:
            a.append('renderMode="%s"' % self.render_mode)
        return a

    def _extra_xml(self, pad):
        o = [pad + "<emitterCells>"]
        for i, c in enumerate(self.cells):
            attrs = " ".join('%s="%s"' % (k, num(v)) for k, v in sorted(c.items()) if k not in ("image", "name"))
            o.append(pad + '  <CAEmitterCell %s name="%s">' % (attrs, _esc(c.get("name", "Cell %d" % i))))
            o.append(pad + '    <contents type="CGImage" src="assets/%s"/>' % urllib.parse.quote(c["image"]))
            o.append(pad + "  </CAEmitterCell>")
        o.append(pad + "</emitterCells>")
        return o


def _esc(s):
    return str(s).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


# --------------------------------------------------------------------------- document
class Document:
    """One ``.ca`` bundle: the Background, Floating or Foreground part of a wallpaper."""

    def __init__(self, width, height, bg=None):
        self.w, self.h, self.bg = width, height, bg
        self.layers: list[Layer] = []
        self.scheme = "caplayground"                   # or "apple": Lock/Home/Sleep x orientation [x Light/Dark]
        self.overrides = {s: {} for s in STATES}       # state -> {(layer id, keyPath): value}
        self.dark = {s: {} for s in STATES}            # same, values that differ in dark appearance
        self.anims = {}                                # (layer id, keyPath) -> Spring | Basic
        self.transition = Spring()                     # default for this document
        self.assets: dict[str, bytes] = {}
        self._n = 0

    def add(self, *layers):
        self.layers.extend(layers)
        return self

    def asset(self, name, data: bytes):
        """Register an image file (PNG/JPEG bytes) and return its name."""
        if "/" in name or "\\" in name:
            raise ValueError("asset names must be plain file names")
        self.assets[name] = data
        return name

    def state(self, layer, key_path, locked, unlock, sleep, transition=None, dark=None):
        """Give one property of a layer a value in each of the three states.

        ``dark=(locked, unlock, sleep)`` gives different values while the phone is in
        dark appearance; the three positional values are then the light ones. Using
        ``dark=`` anywhere turns the document into a six-state one (``Locked Light``,
        ``Locked Dark``, ...), which needs iOS 17 or later.
        """
        if dark is not None:
            dark = tuple(dark)
            if len(dark) != 3:
                raise ValueError("dark= needs three values: (locked, unlock, sleep)")
        if key_path not in STATE_KEYPATHS:
            raise ValueError("unsupported state keyPath %r (supported: %s)" % (key_path, sorted(STATE_KEYPATHS)))
        if any(l.key_path == key_path for l in layer.loops):
            raise ValueError("%s: %s is already driven by a loop; put the loop on a child layer" % (layer.name, key_path))
        for v in (locked, unlock, sleep) + tuple(dark or ()):
            if (key_path in COLOR_KEYPATHS) != isinstance(v, str):
                raise ValueError("%s needs %s values" % (key_path, "colour ('r g b')" if key_path in COLOR_KEYPATHS else "numeric"))
            if isinstance(v, str):
                color_attrs(v)
        if layer.id is None:
            self._n += 1
            layer.id = "#%d" % self._n
        for i, (s, v) in enumerate(zip(STATES, (locked, unlock, sleep))):
            self.overrides[s][(layer.id, key_path)] = v
            if dark is not None:
                self.dark[s][(layer.id, key_path)] = dark[i]
            else:
                self.dark[s].pop((layer.id, key_path), None)
        if transition is not None:
            self.anims[(layer.id, key_path)] = transition

    @property
    def appearance_aware(self):
        """True when any state value differs between light and dark appearance."""
        return any(self.dark[s] for s in STATES)

    def state_table(self):
        """``[(state name, {(layer id, keyPath): value})]`` exactly as it is serialized."""
        dark = {s: {**self.overrides[s], **self.dark[s]} for s in STATES}
        if self.scheme == "apple":
            out = []
            for ap in (APPEARANCES if self.appearance_aware else ("",)):
                for o in APPLE_ORIENTATIONS:
                    for s in ("Sleep", "Locked", "Unlock"):
                        out.append((" ".join(x for x in (APPLE_STATES[s], o, ap) if x), dark[s] if ap == "Dark" else self.overrides[s]))
            return out
        if not self.appearance_aware:
            return [(s, self.overrides[s]) for s in STATES]
        return [("%s Light" % s, self.overrides[s]) for s in STATES] + [("%s Dark" % s, dark[s]) for s in STATES]

    def transition_table(self):
        """``[(fromState, toState)]`` exactly as it is serialized."""
        if self.scheme == "apple":
            return [p for s, _ in self.state_table() for p in (("*", s), (s, "*"))]
        return list(APPEARANCE_TRANSITIONS if self.appearance_aware else TRANSITIONS)

    def walk(self):
        for l in self.layers:
            yield from l.walk()

    def check(self):
        """Raise ValueError for problems that would produce a broken bundle."""
        ids = [l.id for l in self.walk() if l.id]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate layer ids")
        for l in self.walk():
            for im in l.images():
                if im not in self.assets:
                    raise ValueError("layer %r uses unknown asset %r" % (l.name, im))
            for lp in l.loops:
                if l.id and (l.id, lp.key_path) in self.overrides["Locked"]:
                    raise ValueError("%s: %s is driven by both a loop and a state" % (l.name, lp.key_path))
        for tid, kp in self.overrides["Locked"]:
            if tid not in ids:
                raise ValueError("state refers to layer %s which is not in this document" % tid)
            if kp.startswith("filters."):
                layer = next(l for l in self.walk() if l.id == tid)
                if kp.split(".")[1] not in [k for k, _ in layer.filters]:
                    raise ValueError("%s: state on %s but the layer has no such filter" % (layer.name, kp))

    def caml(self) -> str:
        self.check()
        o = ['<?xml version="1.0" encoding="UTF-8"?>', "", '<caml xmlns="%s">' % NS,
             '  <CALayer allowsEdgeAntialiasing="1" allowsGroupOpacity="1" bounds="0 0 %s %s" contentsFormat="RGBA8" '
             'cornerCurve="circular" geometryFlipped="1" hidden="0" name="Root Layer" position="%s %s">'
             % (num(self.w), num(self.h), num(self.w / 2), num(self.h / 2))]
        if self.bg:
            o.append('    <backgroundColor value="%s"/>' % self.bg)
        if self.layers:
            o.append("    <sublayers>")
            for l in self.layers:
                o += l.xml(3)
            o.append("    </sublayers>")
        o += ["    <scriptComponents/>", "    <states>"]
        for s, ov in self.state_table():
            o.append('      <LKState name="%s">' % s)
            if ov:
                o.append("        <elements>")
                for (tid, kp), v in ov.items():
                    o += ['          <LKStateSetValue targetId="%s" keyPath="%s">' % (tid, kp),
                          "            " + value_xml("value", v), "          </LKStateSetValue>"]
                o.append("        </elements>")
            else:
                o.append("        <elements/>")
            o.append("      </LKState>")
        o += ["    </states>", "    <stateTransitions>"]
        keys = list(self.overrides["Locked"])
        for f, t in self.transition_table():
            o.append('      <LKStateTransition fromState="%s" toState="%s">' % (f, t))
            if keys:
                o.append("        <elements>")
                for tid, kp in keys:
                    o += ['          <LKStateTransitionElement key="%s" targetId="%s">' % (kp, tid),
                          "            " + self.anims.get((tid, kp), self.transition).xml(kp), "          </LKStateTransitionElement>"]
                o.append("        </elements>")
            else:
                o.append("        <elements/>")
            o.append("      </LKStateTransition>")
        o += ["    </stateTransitions>", "  </CALayer>", "</caml>"]
        return "\n".join(o) + "\n"

    def index_xml(self) -> str:
        return INDEX_XML.replace("{W}", num(self.w)).replace("{H}", num(self.h))


ASSET_MANIFEST = ('<?xml version="1.0" encoding="UTF-8"?>\n\n<caml xmlns="%s">\n  <MicaAssetManifest>\n'
                  '    <modules type="NSArray"/>\n  </MicaAssetManifest>\n</caml>\n' % NS)

_IDX = [("assetManifest", "<string>assetManifest.caml</string>"), ("documentHeight", "<real>{H}</real>"),
        ("documentResizesToView", "<false/>"), ("documentWidth", "<real>{W}</real>"),
        ("dynamicGuidesEnabled", "<true/>"), ("geometryFlipped", "<false/>"), ("guidesEnabled", "<true/>"),
        ("interactiveMouseEventsEnabled", "<true/>"), ("interactiveShowsCursor", "<true/>"),
        ("interactiveTouchEventsEnabled", "<false/>"), ("loopEnd", "<real>+infinity</real>"),
        ("loopStart", "<real>0.0</real>"), ("loopingEnabled", "<true/>"), ("multitouchDisablesMouse", "<false/>"),
        ("multitouchEnabled", "<false/>"), ("plugins", "<array/>"), ("presentationMouseEventsEnabled", "<true/>"),
        ("presentationShowsCursor", "<true/>"), ("presentationTouchEventsEnabled", "<false/>"),
        ("rootDocument", "<string>main.caml</string>"), ("savesWindowFrame", "<false/>"),
        ("scalesToFitInPlayer", "<true/>"), ("showsTouches", "<true/>"), ("snappingEnabled", "<true/>"),
        ("timelineMarkers", "<string>[(null)]</string>"), ("touchesColor", "<string>1 1 0 0.8</string>"),
        ("unitsInPixelsInPlayer", "<false/>")]
INDEX_XML = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
             '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n'
             + "".join("\t<key>%s</key>\n\t%s\n" % kv for kv in _IDX) + "</dict>\n</plist>\n")
