# tendies-builder

Write animated iOS lock-screen wallpapers (`.tendies`) in Python, and inspect, check
and preview any `.tendies` file from the command line.

[中文说明](README.zh-CN.md)

![Orbit example: Sleep → Locked → Unlock → Locked](docs/orbit.gif)

`.tendies` files are installed with [Nugget](https://github.com/leminlimez/Nugget) or
Pocket Poster. They contain Core Animation layer trees that PosterBoard renders live
and that react to the phone being locked, unlocked or asleep.

> **Status: early.** A wallpaper built with this tool using
> `wp.save(out, template=...)` (descriptor files taken from a known-good wallpaper) has
> been confirmed working on an iPhone SE (3rd gen), iOS 18.7, installed with Nugget.
> The descriptor the tool generates by itself (no `template=`) has not been confirmed
> on a device yet. If it does not load for you, build with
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
layer's image, so use two layers and cross-fade them. **Not confirmed on a device yet.**

## Command line

```
tendies inspect  file.tendies           layer tree, states, assets
tendies validate file.tendies [--strict]
tendies lint     file.tendies           texture memory, off-screen groups, oversized images
tendies preview  file.tendies -o out/   PNG per state and appearance (--clock adds a stand-in clock)
tendies preview  file.tendies --gif a.gif                    Sleep → Locked → Unlock → Locked [→ dark]
tendies unpack   file.tendies dir/      edit the CAML by hand ...
tendies pack     dir/ file.tendies      ... and zip it again
tendies new      my_wallpaper.py [--device iphone-se]
```

Without installing: `python -m tendies_builder ...`.

`inspect`, `validate`, `lint` and `preview` work on wallpapers made with other tools
too. The preview renderer draws plain layers, images, colours, states, transitions and
numeric keyframe loops; it lists what it skipped (particles, gradients, text, filters).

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

Gyro / parallax wallpapers, gradient, text, shape and replicator layers, filters,
frame-sequence video. Apple's 24-state scheme (orientation × appearance) is read by
`inspect`, `validate` and `preview` but not written.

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
