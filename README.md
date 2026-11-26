# tendies-builder

Write animated iOS lock-screen wallpapers (`.tendies`) in Python, and inspect, check
and preview any `.tendies` file from the command line.

[中文说明](README.zh-CN.md)

![Orbit example: Sleep → Locked → Unlock → Locked](docs/orbit.gif)

`.tendies` files are installed with [Nugget](https://github.com/leminlimez/Nugget) or
Pocket Poster. They contain Core Animation layer trees that PosterBoard renders live
and that react to the phone being locked, unlocked or asleep.

> **Status: early.** Wallpapers built with this tool have been confirmed working on
> an iPhone SE (3rd gen), iOS 18.7, installed with Nugget - both with the descriptor
> the tool generates by itself and with `wp.save(out, template=...)` (descriptor files
> taken from another wallpaper). Other devices and iOS versions are untested. If a
> wallpaper does not load for you, build it with
> `wp.save(out, template="a-wallpaper-that-works.tendies")` and please open an issue.

## Install

```
pip install git+https://github.com/DdRusher/tendies-builder
pip install pillow numpy        # only needed for previews and for the example
```

Python 3.9+. The core (building, validating, linting) has no dependencies.

## A wallpaper in 20 lines

```python
from tendies_builder import Layer, Spring, Wallpaper, validate

wp = Wallpaper("Hello", device="iphone", bg="0.02 0.02 0.05")   # 390x844 pt
W, H = wp.width, wp.height
bg = wp.background                                              # drawn below the clock
bg.transition = Spring.critical(stiffness=160)                  # no overshoot

orb = Layer("orb", (160, 160), (W / 2, H * 0.55),
            image=bg.asset("orb.png", open("orb.png", "rb").read()))
orb.loop("opacity", [0.75, 1, 0.75], duration=6)                # breathes forever

group = Layer("group", (W, H), (W / 2, H / 2), group_opacity=False).add(orb)
bg.add(group)

#                keyPath                Locked  Unlock  Sleep
bg.state(group, "transform.scale.xy",   1.0,    1.6,    0.8)
bg.state(group, "opacity",              1.0,    0.35,   0.0)

wp.save("hello.tendies")
print(validate("hello.tendies", strict=True).text())
```

`tendies new my_wallpaper.py` writes a runnable version of this, and
[`examples/orbit.py`](examples/orbit.py) is a complete wallpaper drawn entirely in code.

## Light and dark appearance

Pass `dark=(locked, unlock, sleep)` for any value that should differ while the phone is
in dark mode; the three positional values are then the light ones.

```python
#                             Locked Unlock Sleep        Locked Unlock Sleep
bg.state(day_sky,   "opacity", 1.0,  0.85,  0.0,  dark=(0.0,   0.0,   0.0))
bg.state(night_sky, "opacity", 0.0,  0.0,   0.0,  dark=(1.0,   0.85,  0.0))
bg.state(scene, "transform.scale.xy", 1.0, 1.5, 0.7)      # same in both appearances
```

![Day / Night example: light appearance, then dark](docs/daynight.gif)

[`examples/daynight.py`](examples/daynight.py) is the full script. The document is then
written with the six states `Locked Light` ... `Sleep Dark`, the scheme CAPlayground
exports (iOS 17+). `tendies preview` renders both appearances. A state cannot swap a
layer's image, so use two layers and cross-fade them. Confirmed to switch on an iPhone SE
(3rd gen), iOS 18.7.

## More than images

![Showcase example](docs/showcase.gif)

```python
from tendies_builder import Gradient, Shape, Path, Text, Replicator, TransformLayer

sky = Gradient("sky", (W, H), (W / 2, H / 2), ["0.03 0.04 0.12", "0.32 0.14 0.33"])
sky.loop("colors", [night, dusk, night], 24)                       # colours drift

ring = Shape("ring", (200, 200), (W / 2, H / 2), Path.arc(100, 100, 98, -90, 270),
             stroke="1 0.86 0.7", line_width=1.6, line_cap="round")
bg.state(ring, "strokeEnd", 1, 1, 0)                               # draws itself on wake

wave = Replicator("wave", (W, 20), (W / 2, 600), count=13, offset=(26, 0), delay=0.14)
wave.add(dot)                                                      # one animated dot -> a wave

card = Layer("card", (270, 84), (W / 2, 60), color="1 1 1 0.06", corner_radius=18,
             border_width=1, border_color="1 0.86 0.7 0.55", clip=True, blend="screen")
card.filter("gaussianBlur", 0)
bg.state(card, "filters.gaussianBlur.inputRadius", 0, 9, 0)        # blurs on the home screen
card.add(Text("title", (270, 26), (135, 34), "Hello", font_size=19))

spinner = Layer("spinner", (28, 28), (W / 2, 740)).frames(frame_names, fps=8)   # image sequence
```

| | |
| --- | --- |
| `Gradient` | axial / radial / conic, optional `locations`, animatable `colors` |
| `Shape` + `Path` | filled and stroked outlines; `Path.rect`, `.ellipse`, `.arc`, `.polygon` or `move/line/curve` |
| `Text` | static text in an iOS font |
| `Replicator` | repeats its children with an offset, rotation, fade and time delay per copy |
| `TransformLayer` | keeps children in 3D; with `perspective=` the `rotation_x` / `rotation_y` of children look real |
| `LiquidGlass` | a glass pane that refracts what is behind it (**iOS 26+ only, experimental**; see [`examples/glass.py`](examples/glass.py)) |
| `layer.filter(kind, value)` | `gaussianBlur`, `colorSaturate`, `colorContrast`, `colorBrightness`, `colorHueRotate`; animate via `filters.<kind>.<input>`. Also `CISepiaTone` (constant) |
| `layer.mask(other)` | shows the layer only where `other` (a `Shape`, `Gradient` or image layer) is opaque; the mask can be animated |
| `color_matrix(r, g, b, bias, alpha)` | the numbers for `layer.filter("colorMatrix", ...)`: greyscale, tints, channel swaps (constant) |
| `blend=` | `"add"`, `"screen"`, `"multiply"`, `"overlay"`, ... (see `BLEND_MODES`) |
| `border_width=`, `border_color=`, `clip=` | outline, and cutting children at the (rounded) bounds |
| `layer.frames(images, fps=)` | a looping image sequence |
| colours in states and loops | `bg.state(l, "backgroundColor", "1 0 0", "0 0 1", "0 0 0")`, `l.loop("backgroundColor", [...], 6)` |

[`examples/showcase.py`](examples/showcase.py) uses all of them. They follow what
CAPlayground exports and what community wallpapers contain, and the preview draws them.
On an iPhone SE (3rd gen), iOS 18.7, the showcase displayed all of it: gradient, shapes,
text, replicator, frame sequence, additive blend, border, rounded corners, animated blur
and the 3D-tilted card. [`examples/mask.py`](examples/mask.py) confirmed masks and the
colour matrix on the same phone. `CISepiaTone` has not been tried on a device.

One thing the preview does not show: a layer tilted with `rotation_x` / `rotation_y`
really leans back, and its far half disappears behind the layers at depth 0. Give the
`TransformLayer` a `z=` larger than that depth, as the showcase does.

`LiquidGlass` needs iOS 26. On iOS 18.7 the wallpaper still loads and everything else
is drawn, but the pane is simply absent; nobody has checked it on iOS 26 for this project.

## Gyro wallpapers (experimental)

`GyroWallpaper` writes the tilt-reactive wallpaper type: one layer tree with a
`background` and a `floating` group, where `tilt()` maps the device tilt onto a layer
property and `state()` gives a property one value per state.

```python
from tendies_builder import GyroWallpaper

wp = GyroWallpaper("Depths", device="iphone")
wp.floating.add(plane)
wp.tilt(plane, "x", "position.x", W / 2 - 40, W / 2 + 40)      # slides when tilted left/right
wp.state(plane, "opacity", 1.0, 0.6, 0.0)                      # Locked, Unlock, Sleep
wp.save("depths.tendies")                                      # or template="a-gyro-wallpaper.tendies"
```

`tendies preview --tilt 0.5,-0.3` renders a tilted still and the GIF sweeps the tilt.
See [`examples/gyro.py`](examples/gyro.py). The samples this is modelled on were made
for recent iPhones. On an iPhone SE (3rd gen), iOS 18.7, the example loaded and showed
its picture but did not react to tilting, so treat tilt as unconfirmed.

## Command line

```
tendies inspect  file.tendies           layer tree, states, assets
tendies validate file.tendies [--strict]
tendies lint     file.tendies           texture memory, off-screen groups, oversized images
tendies preview  file.tendies -o out/   PNG per state and appearance (--clock adds a stand-in clock)
tendies preview  file.tendies --gif a.gif                    Sleep → Locked → Unlock → Locked [→ dark]
tendies preview  file.tendies --tilt 0.5,-0.3                gyro wallpapers: tilt of the device
tendies unpack   file.tendies dir/      edit the CAML by hand ...
tendies pack     dir/ file.tendies      ... and zip it again
tendies new      my_wallpaper.py [--device iphone-se]
```

Without installing: `python -m tendies_builder ...`.

`inspect`, `validate`, `lint` and `preview` work on wallpapers made with other tools
too. The preview renderer draws image, colour, gradient, shape, text and replicator
layers, borders, clipping, the common filters and blend modes, states, transitions,
loops, frame sequences and gyro tilt. It is an approximation (fallback font for text,
no perspective) and lists what it skipped, e.g. particles and colour-matrix filters.

## Concepts

| | |
| --- | --- |
| `Wallpaper` | three `Document`s: `background` (below the clock), `floating` (above it), `foreground` |
| `Layer` | a `CALayer`: size and position in points, optional image, colour, scale, rotation |
| `layer.loop(keyPath, values, duration)` | an endless keyframe animation |
| `doc.state(layer, keyPath, locked, unlock, sleep)` | a property that differs between states; the change is animated |
| `doc.state(..., dark=(locked, unlock, sleep))` | different values in dark appearance |
| `Spring`, `Spring.critical()`, `Basic` | how a state change animates; `delay=` staggers elements |
| `Emitter` | particles (experimental; not drawn by the preview) |
| `Wallpaper(states="apple")` | write Apple's state names (`Lock PortraitUp Light`, ...) instead of CAPlayground's |

Rules the library enforces because the format requires them:

* a state property gets a value in all three states
* a property of one layer is driven either by a loop or by states, never both — put
  the loop on a child layer
* loops are phase-shifted by rewriting keyframes (`offset=`), not with `timeOffset`

Screen sizes: `iphone-se` 375×667, `iphone` 390×844, `iphone-pro` 393×852,
`iphone-max` 430×932 and others in `tendies_builder.DEVICES`, or `size=(w, h)`.

## Documentation

* [docs/FORMAT.md](docs/FORMAT.md) — what is inside a `.tendies` file
* [docs/PERFORMANCE.md](docs/PERFORMANCE.md) — keeping a wallpaper cheap to render

## Not supported (yet)

Page-swipe effects (no mechanism for them is known), mesh transforms (no sample to
learn the notation from), text that shows live data, and
importing a video file directly (convert it to frames first, e.g. with ffmpeg).

## Development

```
pip install pytest pillow numpy
pytest
```

## Credits and licence

MIT. The format was learned from [Nugget](https://github.com/leminlimez/Nugget)
(AGPL-3.0), [CAPlayground](https://github.com/CAPlayground/CAPlayground)
(CC BY-NC-SA 4.0) and Apple's Core Animation documentation; no code or files from those
projects are included. If you want a visual editor, use CAPlayground.

Only publish wallpapers whose artwork you are allowed to share.
