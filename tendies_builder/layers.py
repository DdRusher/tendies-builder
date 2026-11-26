"""Layer types beyond the plain image/colour :class:`~tendies_builder.model.Layer`.

The attribute vocabulary follows what CAPlayground exports and what real wallpapers
contain; see docs/FORMAT.md. The preview renderer draws all of them, text only
approximately (it has no access to the iOS fonts).
"""
from __future__ import annotations

import math

from .model import Layer, _esc, color_attrs, num


class Gradient(Layer):
    """A CAGradientLayer.

    ``colors`` are ``"r g b"`` / ``"r g b a"`` strings. ``start`` and ``end`` are in the
    layer's unit space: (0, 0) is the top-left corner, (1, 1) the bottom-right one.
    ``kind`` is ``"axial"``, ``"radial"`` (``start`` is the centre, ``end`` a corner of
    the ellipse's bounding box) or ``"conic"``. ``locations`` (0..1, one per colour)
    is optional. Animate it with ``layer.loop("colors", [[...], [...]], duration)``.
    """

    tag = "CAGradientLayer"

    def __init__(self, name, size, pos, colors, start=(0.5, 0.0), end=(0.5, 1.0), kind="axial", locations=None, **kw):
        super().__init__(name, size, pos, **kw)
        if len(colors) < 2:
            raise ValueError("a gradient needs at least two colours")
        if kind not in ("axial", "radial", "conic"):
            raise ValueError("gradient kind must be axial, radial or conic")
        if locations is not None and (len(locations) != len(colors) or sorted(locations) != list(locations)):
            raise ValueError("locations must be non-decreasing and match colors in length")
        [color_attrs(c) for c in colors]
        self.colors, self.start, self.end, self.kind, self.locations = list(colors), tuple(start), tuple(end), kind, locations

    def loop(self, key_path, values, duration, **kw):
        if key_path == "colors" and any(len(v) != len(self.colors) for v in values):
            raise ValueError("every keyframe of a colors loop needs %d colours" % len(self.colors))
        return super().loop(key_path, values, duration, **kw)

    def _extra_attrs(self):
        return ['endPoint="%s %s"' % (num(self.end[0]), num(self.end[1])),
                'startPoint="%s %s"' % (num(self.start[0]), num(self.start[1]))]

    def _extra_xml(self, pad):
        o = [pad + "<colors>"] + [pad + "  <CGColor %s/>" % color_attrs(c) for c in self.colors] + [pad + "</colors>"]
        if self.locations is not None:
            o += [pad + "<locations>"] + [pad + '  <real value="%s"/>' % num(x) for x in self.locations] + [pad + "</locations>"]
        if self.kind != "axial":
            o.append(pad + '<type value="%s"/>' % self.kind)
        return o


class Text(Layer):
    """A CATextLayer. ``font`` is a PostScript font name available on iOS, e.g.
    ``SFProText-Regular``, ``SFProDisplay-Bold``, ``Helvetica-Bold``, ``Menlo-Regular``.
    ``align`` is left, center, right or justified. The text is static: it cannot show
    the time or any other live value.
    """

    tag = "CATextLayer"
    contents_format = "AutomaticAppKit"

    def __init__(self, name, size, pos, text, font_size=17, font="SFProText-Regular", text_color="1 1 1",
                 align="center", wrapped=True, **kw):
        super().__init__(name, size, pos, **kw)
        if align not in ("left", "center", "right", "justified"):
            raise ValueError("align must be left, center, right or justified")
        color_attrs(text_color)
        self.text, self.font_size, self.font, self.text_color, self.align, self.wrapped = text, font_size, font, text_color, align, wrapped

    def _extra_attrs(self):
        return ['alignmentMode="%s"' % self.align, 'fontSize="%s"' % num(self.font_size),
                'foregroundColor="%s"' % " ".join(self.text_color.split()[:3]), 'resizingMode="auto"',
                'wrapped="%d"' % (1 if self.wrapped else 0)]

    def _extra_xml(self, pad):
        return [pad + '<font type="string" value="%s"/>' % _esc(self.font),
                pad + '<string type="string" value="%s"/>' % _esc(self.text).replace("\n", "&#10;")]


class Path:
    """A vector outline for :class:`Shape`, in the shape layer's own coordinates
    (points, origin top-left like everything else).

        Path().move(0, 0).line(100, 0).curve(120, 0, 120, 40, 100, 40).close()
    """

    def __init__(self):
        self.ops = []          # ("m", x, y) | ("l", x, y) | ("c", x1, y1, x2, y2, x, y) | ("h",)

    def move(self, x, y):
        self.ops.append(("m", x, y))
        return self

    def line(self, x, y):
        self.ops.append(("l", x, y))
        return self

    def curve(self, c1x, c1y, c2x, c2y, x, y):
        """Cubic Bezier to (x, y) with control points c1 and c2."""
        self.ops.append(("c", c1x, c1y, c2x, c2y, x, y))
        return self

    def close(self):
        self.ops.append(("h",))
        return self

    # -- ready-made outlines
    @classmethod
    def rect(cls, x, y, w, h):
        return cls().move(x, y).line(x + w, y).line(x + w, y + h).line(x, y + h).close()

    @classmethod
    def polygon(cls, points, closed=True):
        p = cls().move(*points[0])
        for pt in points[1:]:
            p.line(*pt)
        return p.close() if closed else p

    @classmethod
    def ellipse(cls, cx, cy, rx, ry=None):
        ry = rx if ry is None else ry
        k = 0.5522847498                       # four cubic segments approximate a circle
        p = cls().move(cx + rx, cy)
        p.curve(cx + rx, cy + k * ry, cx + k * rx, cy + ry, cx, cy + ry)
        p.curve(cx - k * rx, cy + ry, cx - rx, cy + k * ry, cx - rx, cy)
        p.curve(cx - rx, cy - k * ry, cx - k * rx, cy - ry, cx, cy - ry)
        p.curve(cx + k * rx, cy - ry, cx + rx, cy - k * ry, cx + rx, cy)
        return p.close()

    @classmethod
    def arc(cls, cx, cy, r, start_deg, end_deg):
        """An open circular arc, angles measured clockwise from the positive x axis."""
        p, n = cls(), max(1, int(math.ceil(abs(end_deg - start_deg) / 90.0)))
        step = math.radians(end_deg - start_deg) / n
        k = 4.0 / 3.0 * math.tan(step / 4.0)
        a = math.radians(start_deg)
        p.move(cx + r * math.cos(a), cy + r * math.sin(a))
        for _ in range(n):
            b = a + step
            p.curve(cx + r * (math.cos(a) - k * math.sin(a)), cy + r * (math.sin(a) + k * math.cos(a)),
                    cx + r * (math.cos(b) + k * math.sin(b)), cy + r * (math.sin(b) - k * math.cos(b)),
                    cx + r * math.cos(b), cy + r * math.sin(b))
            a = b
        return p

    def caml(self) -> str:
        """The postfix notation CAML uses: ``x y m x y l ... h``."""
        return " ".join(" ".join(num(round(v, 3)) for v in op[1:]) + (" " if len(op) > 1 else "") + op[0] for op in self.ops)


class Shape(Layer):
    """A CAShapeLayer: a :class:`Path` with a fill and/or a stroke.

    ``stroke_start`` / ``stroke_end`` (0..1) draw only part of the outline; looping or
    state-switching ``strokeEnd`` gives the classic "line draws itself" effect.
    """

    tag = "CAShapeLayer"

    def __init__(self, name, size, pos, path, fill=None, stroke=None, line_width=1.0, line_cap="butt",
                 stroke_start=0.0, stroke_end=1.0, **kw):
        super().__init__(name, size, pos, **kw)
        if not isinstance(path, Path) or not path.ops or path.ops[0][0] != "m":
            raise ValueError("path must be a Path that starts with move()")
        if line_cap not in ("butt", "round", "square"):
            raise ValueError("line_cap must be butt, round or square")
        for c in (fill, stroke):
            if c:
                color_attrs(c)
        self.path, self.fill, self.stroke, self.line_width, self.line_cap = path, fill, stroke, line_width, line_cap
        self.stroke_start, self.stroke_end = stroke_start, stroke_end

    def _extra_attrs(self):
        a = ['lineCap="%s"' % self.line_cap, 'lineWidth="%s"' % num(self.line_width), 'path="%s"' % self.path.caml()]
        if self.stroke_end != 1.0:
            a.append('strokeEnd="%s"' % num(self.stroke_end))
        if self.stroke_start:
            a.append('strokeStart="%s"' % num(self.stroke_start))
        return a

    def _extra_xml(self, pad):
        # a shape layer fills with opaque black unless told otherwise, so the fill is always written
        return [pad + "<fillColor %s/>" % (color_attrs(self.fill) if self.fill else 'opacity="0" value="0 0 0"'),
                pad + "<strokeColor %s/>" % (color_attrs(self.stroke) if self.stroke else 'opacity="0" value="0 0 0"')]


class Replicator(Layer):
    """A CAReplicatorLayer: draws its children ``count`` times.

    Each copy is moved by ``offset`` (points) and turned by ``rotation`` (degrees)
    relative to the previous one, fades by ``alpha_offset`` and starts its animations
    ``delay`` seconds later - one animated child becomes a wave of them for the cost
    of a single layer tree.
    """

    tag = "CAReplicatorLayer"

    def __init__(self, name, size, pos, count, offset=(0.0, 0.0), rotation_step=0.0, delay=0.0, alpha_offset=0.0, **kw):
        super().__init__(name, size, pos, **kw)
        if count < 1:
            raise ValueError("count must be at least 1")
        self.count, self.offset, self.rotation_step, self.delay, self.alpha_offset = int(count), tuple(offset), rotation_step, delay, alpha_offset

    def _extra_attrs(self):
        a = []
        if self.alpha_offset:
            a.append('instanceAlphaOffset="%s"' % num(self.alpha_offset))
        a += ['instanceColor="1 1 1"', 'instanceCount="%d"' % self.count, 'instanceDelay="%s"' % num(self.delay)]
        tr = []
        if self.offset != (0.0, 0.0):
            tr.append("translate(%s, %s, 0)" % (num(self.offset[0]), num(self.offset[1])))
        if self.rotation_step:
            tr.append("rotate(%sdeg)" % num(self.rotation_step))
        if tr:
            a.append('instanceTransform="%s"' % " ".join(tr))
        return a


class TransformLayer(Layer):
    """A CATransformLayer: a container that keeps its children in real 3D space
    instead of flattening them. It draws nothing itself. ``perspective`` (e.g. 600;
    smaller is more dramatic) makes ``rotation_x`` / ``rotation_y`` of the children
    look three-dimensional.
    """

    tag = "CATransformLayer"

    def __init__(self, name, size, pos, perspective=None, **kw):
        super().__init__(name, size, pos, **kw)
        self.perspective = perspective

    def _extra_attrs(self):
        return ['sublayerTransform="perspective(%s)"' % num(self.perspective)] if self.perspective else []


class LiquidGlass(Layer):
    """A "liquid glass" panel: a CABackdropLayer that refracts whatever is drawn
    behind it, written the way CAPlayground exports it (a ``displacementMap`` filter
    driven by a CASDFLayer with a CASDFGlassDisplacementEffect).

    ``refraction`` is the displacement strength (CAPlayground uses -80), ``depth``
    the height of the bevel in points (CAPlayground uses 40). The glass shape is the
    layer's bounds rounded by ``corner_radius``.

    The classes involved only exist on iOS 26 and later; older systems ignore the
    layer or fail to load the wallpaper. Move or fade the glass with states and loops
    freely, but do not animate its size or corner radius: the inner shape layers
    would not follow. It cannot have children or other filters.
    """

    tag = "CABackdropLayer"

    def __init__(self, name, size, pos, corner_radius=24.0, refraction=-80.0, depth=40.0, **kw):
        super().__init__(name, size, pos, corner_radius=corner_radius, **kw)
        self.refraction, self.depth = refraction, depth

    def add(self, *layers):
        raise ValueError("a LiquidGlass layer cannot have children; put them next to it")

    def filter(self, kind, value):
        raise ValueError("a LiquidGlass layer cannot take other filters")

    def _extra_attrs(self):
        return ['caplayKind="liquidGlass"']

    def _extra_xml(self, pad):
        w, h = self.size
        geo = 'allowsEdgeAntialiasing="1" allowsGroupOpacity="1" bounds="0 0 %s %s" contentsFormat="RGBA8"' % (num(w), num(h))
        pos = 'position="%s %s"' % (num(w / 2), num(h / 2))
        ids = ('id="%s_sdfLayer" ' % self.id, 'id="%s_elementLayer" ' % self.id) if self.id else ("", "")
        radius = min(self.corner_radius, w / 2, h / 2)
        return [pad + "<filters>",
                pad + '  <CAFilter filter="displacementMap" name="displacementMap" inputSourceSublayerName="sdfLayer" '
                      'inputOffset="0 0" inputAmount="%s"/>' % num(self.refraction),
                pad + "</filters>",
                pad + "<sublayers>",
                pad + '  <CASDFLayer %s%s cornerCurve="circular" name="sdfLayer" %s>' % (ids[0], geo, pos),
                pad + '    <effect type="CASDFGlassDisplacementEffect" height="%s" maskOffset="0"/>' % num(self.depth),
                pad + "    <sublayers>",
                pad + '      <CASDFElementLayer %s%s cornerCurve="continuous" cornerRadius="%s" name="elementLayer" %s/>'
                      % (ids[1], geo, num(radius), pos),
                pad + "    </sublayers>",
                pad + "  </CASDFLayer>",
                pad + "</sublayers>"]
