# Keeping a wallpaper cheap

A wallpaper is rendered by PosterBoard all the time the screen is on, including on the
home screen. Looping animations never stop, so their cost is paid continuously. None of
the advice below has been measured with Instruments on a device by this project; it is
standard Core Animation practice applied to what `tendies lint` can see in a file.

## What costs memory

Every image is decoded to `width × height × 4` bytes, whatever its file size. A
1170×2532 PNG is 11.8 MB in memory even if the file is 40 KB.

* **Size images for what is shown.** A layer that is 130 pt wide on a @2x phone needs
  260 px. If a state scales it by 1.9, it needs 494 px. `lint` reports images that are
  more than 1.5× larger than any state requires.
* **Blurry images can be tiny.** Glows, gradients and soft shadows contain no detail;
  the GPU's bilinear upscaling reproduces them from a quarter-resolution texture.
* **Crop to the visible part.** If only the bottom strip of an image is on screen, ship
  only that strip.
* **Frame sequences are the heaviest thing you can do.** 60 full-screen frames at @3x
  are roughly 700 MB decoded.

## What costs GPU time each frame

* **Translucent groups.** A layer with sublayers and `opacity < 1` is, by default,
  rendered into an off-screen buffer and then blended, so that overlapping children do
  not show through each other. If the children do not overlap (or you do not mind),
  `group_opacity=False` writes `allowsGroupOpacity="0"` and the extra pass disappears.
  Wrapper groups with a single child never need group opacity.
* **Large translucent layers stacked on each other** (overdraw). Each full-screen
  blended layer is another pass over every pixel.
* **Filters and masks** on content that animates underneath.
* **Particle counts.** Live particles ≈ `birthRate × lifetime`. A few dozen is plenty for
  dust or snow.

Animating `opacity`, `position` and `transform` is cheap: the layer's texture is reused
and only its placement changes. Animating `bounds` of an image layer is also fine.

## What costs nothing

* Layers with `opacity = 0` or `hidden = 1` are not drawn. Fading a group out in the
  `Unlock` state removes its drawing cost on the home screen, although its animations
  still tick.
* Fewer, longer loops look calmer and cost the same as short ones.

## Workflow

```
tendies lint my.tendies
```

prints decoded texture memory per bundle, the number of permanently running
animations, and one line for each oversized image, off-screen group, heavy emitter or
long frame sequence.

## The newer layer types

* **Gradient layers** are drawn by the GPU and need no texture at all: prefer them over
  a full-screen gradient image. Animating `colors` is cheap.
* **Shape layers** are rasterised on the CPU whenever the path or the stroke changes.
  A `strokeEnd` transition is fine; a permanently looping one on a large, complex path
  is not free.
* **Filters** force an off-screen pass for the layer and everything below it. A blur is
  the most expensive: if its radius never changes, blur the image file instead
  (`tendies lint` reports this). Animate a blur only during state transitions, and on
  as small a layer as possible.
* **Blend modes** other than normal also need the layer to be composited separately.
  One or two glows are fine; a screen full of them is not.
* **Replicators** are the cheap way to get many copies: one layer tree, drawn N times.
  `lint` warns when the number of drawn instances gets large.
* **Frame sequences** keep every frame as a decoded texture (width x height x 4 bytes
  each). 30 frames of 600 x 600 px are 43 MB. Keep sequences short and small, or use a
  loop of ordinary property animations instead.
* **Text layers** are rasterised once and then behave like an image.
* **3D** (`TransformLayer` with perspective) costs nothing extra by itself.
* **Masks** make the masked layer render off-screen first, every frame anything inside
  it or the mask moves. Keep the masked layer small, and prefer `clip=True` with
  `corner_radius` when a rounded rectangle is all the mask would be.
