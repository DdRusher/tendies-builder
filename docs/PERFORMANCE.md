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
