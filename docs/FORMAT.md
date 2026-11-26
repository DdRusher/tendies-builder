# The .tendies format

Notes on what a `.tendies` wallpaper contains and which CAML constructs are safe to
use. Nothing here is official: it was worked out by reading the open-source tools
that produce and install these files and by surveying about 130 community
wallpapers. Counts such as "seen in 55 files" refer to that survey.

## 1. Archive layout

A `.tendies` file is a zip. Installers (Nugget, Pocket Poster) look for a folder whose
name contains `descriptor` and copy its children into PosterBoard's data store under
the `com.apple.WallpaperKit.CollectionsPoster` extension.

```
descriptors/
  <UUID>/
    com.apple.posterkit.provider.descriptor.identifier   text: the wallpaper number, e.g. 7400
    com.apple.posterkit.role.identifier                  text: PRPosterRoleLockScreen
    providerInfo.plist                                   NSKeyedArchiver: { kConfigurationLastUseDateKey: NSDate }
    versions/1/contents/
      com.apple.posterkit.provider.contents.userInfo     binary plist, see below
      <N>.<Name>-<screenClass>.wallpaper/
        Wallpaper.plist
        <N>.<Name>_Background-<screenClass>.ca/   main.caml  index.xml  assetManifest.caml  assets/
        <N>.<Name>_Floating-<screenClass>.ca/     ...
        <N>.<Name>_Foreground-<screenClass>.ca/   ... (optional)
```

`userInfo`:

| key | value |
| --- | --- |
| `wallpaperRepresentingIdentifier` | the same number as the descriptor identifier |
| `wallpaperRepresentingFileName` | the name of the `.wallpaper` folder |
| `posterEnvironmentOverrides` | data, `{}` |

`Wallpaper.plist`:

```
identifier          <N>
name / family       display strings
logicalScreenClass  e.g. 390w-844h@3x~iphone
appearanceAware     false
version             1
assets.lockAndHome.default
    type                          LayeredAnimation
    identifier / name
    backgroundAnimationFileName   name of the Background .ca
    floatingAnimationFileNameKey  name of the Floating .ca
    foregroundAnimationFileName   name of the Foreground .ca (optional)
```

Things worth knowing:

* Nugget replaces the UUID folder name and the number `<N>` (in the identifier file,
  `userInfo` and `Wallpaper.plist`) with random values when it installs a wallpaper,
  so collisions between wallpapers are not a concern there.
* Nugget skips files whose name starts with `.` and the `__MACOSX` folder.
* Many wallpapers carry extra plists (title style, complication layout, home-screen
  configuration, snapshots). The video template bundled with Nugget has none of them,
  which is why this project writes only the files listed above.
* The `logicalScreenClass` in file names is not matched against the device: most
  wallpapers in the wild are named `390w-844h@3x~iphone` or `810w-1080h@2x~ipad` and
  are installed on every model. Designing for the real size of the target device is
  still the safest choice, because how other aspect ratios are fitted is not documented.
* A different family of archives has a top-level `container` folder; those are whole
  PosterBoard backups and are out of scope here. Gyro ("parallax") wallpapers use
  `type = ParameterizedCA` with a single `wallpaper.ca`; this project can read but not
  write them.

## 2. The three bundles

| bundle | drawn | typical use |
| --- | --- | --- |
| Background | below the clock | most of the wallpaper |
| Floating | above the clock | elements that may overlap the time |
| Foreground | above everything | rarely used; often empty |

Each `.ca` folder holds `main.caml` (the layer tree), `index.xml` (a plist whose only
essential key is `rootDocument = main.caml`), `assetManifest.caml` and `assets/`.

## 3. main.caml

```xml
<caml xmlns="http://www.apple.com/CoreAnimation/1.0">
  <CALayer bounds="0 0 390 844" position="195 422" geometryFlipped="1" name="Root Layer" ...>
    <sublayers> ... </sublayers>
    <states> ... </states>
    <stateTransitions> ... </stateTransitions>
  </CALayer>
</caml>
```

### Coordinates

* `bounds` are in points; `position` is where the layer's `anchorPoint` (default
  `0.5 0.5`) sits in its parent.
* An unflipped root measures y **upwards** from the bottom edge. With
  `geometryFlipped="1"` on the root, y grows **downwards** from the top-left corner.
  A nested layer with `geometryFlipped="1"` toggles the direction for its sublayers.
  The flag changes geometry only; image content is never mirrored.
* This project always writes a flipped root, so coordinates read like UIKit's.

### Layers

```xml
<CALayer id="#3" name="logo" bounds="0 0 130 157" position="187.5 300"
         allowsEdgeAntialiasing="1" allowsGroupOpacity="1" contentsFormat="RGBA8"
         cornerCurve="circular" hidden="0" opacity="0.8"
         transform="rotate(30deg) scale(1.2, 1.2, 1)">
  <contents type="CGImage" src="assets/logo.png"/>
  <backgroundColor value="0.1 0.1 0.1"/>
</CALayer>
```

* `id` is only needed on layers that states refer to. Mica writes `#1`, `#2`, ...
* `src` is URL-encoded and relative to the `.ca` folder. PNG and JPEG are both common.
* `transform` accepts `scale(x, y, z)`, `rotate(Ndeg)` and the two combined in that
  order. 3-D forms exist but are rare.
* Other layer classes seen in the wild: `CAEmitterLayer` (frequent), `CAShapeLayer`,
  `CAGradientLayer`, `CATextLayer`, `CAReplicatorLayer`, `CATransformLayer`.

### Layer types

| element | extra attributes and children |
| --- | --- |
| `CAGradientLayer` | `startPoint`, `endPoint` (unit space); `<colors>` of `<CGColor value="r g b" [opacity="a"]/>`; optional `<locations>` of `<real>`; `<type value="radial"/>` or `conic` (axial when absent) |
| `CAShapeLayer` | `path` in postfix notation — `x y m`, `x y l`, `x1 y1 x2 y2 x y c`, `h`; `lineWidth`, `lineCap`, `strokeStart`, `strokeEnd`; `<fillColor>`, `<strokeColor>` (the fill is opaque black when absent) |
| `CATextLayer` | `fontSize`, `foregroundColor`, `alignmentMode`, `wrapped`, `resizingMode="auto"`, `contentsFormat="AutomaticAppKit"`; `<font type="string" value="SFProText-Regular"/>`, `<string type="string" value="..."/>` |
| `CAReplicatorLayer` | `instanceCount`, `instanceDelay`, `instanceTransform="translate(x, y, 0) rotate(Ndeg)"`, `instanceAlphaOffset`, `instanceColor="1 1 1"` |
| `CATransformLayer` | a 3D container; `sublayerTransform="perspective(500)"` |
| `CABackdropLayer` | "liquid glass" as CAPlayground writes it, iOS 26+: a `displacementMap` filter with `inputSourceSublayerName="sdfLayer"`, and a `CASDFLayer` sublayer of that name holding `<effect type="CASDFGlassDisplacementEffect" height="40" maskOffset="0"/>` and a `CASDFElementLayer` whose bounds and `cornerRadius` are the glass shape |
| `CAEmitterLayer` | `emitterPosition`, `emitterSize`, `emitterShape`, `<emitterCells>` of `CAEmitterCell` |

Any layer can also carry:

```xml
<CALayer borderWidth="1" masksToBounds="1" transform="rotate(10deg) rotate(-10deg, 0, 1, 0) rotate(20deg, 1, 0, 0)" ...>
  <backgroundColor value="1 1 1" opacity="0.06"/>
  <borderColor value="1 0.86 0.7" opacity="0.55"/>
  <compositingFilter type="CAFilter" filter="screenBlendMode" name="screenBlendMode"/>
  <filters>
    <CAFilter filter="gaussianBlur" name="gaussianBlur" inputRadius="9" inputQuality="default" inputHardEdges="0"/>
    <CAFilter filter="colorSaturate" name="colorSaturate" inputAmount="1.5"/>
  </filters>
</CALayer>
```

* A mask is a child element `<mask type="CAShapeLayer" ...>` carrying the attributes and
  children of a layer of that class, placed before `<sublayers>`. It lives in the
  masked layer's coordinate space and only its alpha counts. (Seen with
  `CAShapeLayer`; other classes are written the same way by this tool but have no
  sample behind them.)
* Colours are `value="r g b"` plus an optional `opacity`, either as an attribute pair
  on a child element (as above) or, without alpha, as a plain attribute.
* Blend modes seen in the wild: `plusL` (additive), `screenBlendMode`,
  `overlayBlendMode`, `colorBlendMode`, `lightenBlendMode`, `linearBurnBlendMode`,
  `sourceAtop`. CAPlayground offers the full CSS-like list (`multiplyBlendMode`, ...).
* Filters seen in the wild: `gaussianBlur` (`inputRadius`), `colorSaturate`,
  `colorContrast`, `colorBrightness` (`inputAmount`), `colorHueRotate` (`inputAngle`,
  radians), `colorMatrix` (`inputColorMatrix="matrix(20 numbers)"`: four rows, for
  the new red, green, blue and alpha, each `r g b a bias`; the identity is
  `matrix(1 0 0 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 1 0)`). CAPlayground also writes a sepia tone as
  `<CIFilter filter="CISepiaTone" ...><inputIntensity type="real" value="0.6"/></CIFilter>`. A filter input is addressed as
  `filters.<name>.<input>` in states and animations.

### Looping animations

```xml
<animations>
  <animation type="CAKeyframeAnimation" keyPath="opacity" beginTime="1e-100" duration="7"
             fillMode="both" removedOnCompletion="0" repeatCount="inf">
    <keyTimes><integer value="0"/><real value="0.5"/><integer value="1"/></keyTimes>
    <values><real value="0.45"/><integer value="1"/><real value="0.45"/></values>
  </animation>
  <p key="animation-1" type="CAKeyframeAnimation" keyPath="position.y" ...> ... </p>
</animations>
```

* `<animations>` is a dictionary. The first entry is written as `<animation>`, every
  further one as `<p key="animation-N">`; two unkeyed entries would share one key.
* `beginTime="1e-100"` and `repeatCount="inf"` are what virtually every wallpaper uses.
* For linear keyframes the first key time must be 0, the last 1, and there must be as
  many key times as values (Apple's `CAKeyframeAnimation.keyTimes` documentation).
  Two equal key times express a jump.
* `timeOffset` on these entries is rare, so this project shifts the phase of a loop by
  rewriting its keyframes instead.
* `keyPath="contents"` with `<CGImage src=.../>` values plays image sequences. This is
  how CAPlayground exports a video: one image per frame, `calculationMode="linear"`,
  no keyTimes.
* `keyPath="backgroundColor"` takes `<CGColor/>` values; `keyPath="colors"` on a
  gradient takes one `<NSArray>` of `<CGColor/>` per keyframe.

### States

```xml
<states>
  <LKState name="Locked"><elements>
    <LKStateSetValue targetId="#3" keyPath="opacity"><value type="integer" value="1"/></LKStateSetValue>
  </elements></LKState>
  <LKState name="Unlock"> ... </LKState>
  <LKState name="Sleep"> ... </LKState>
</states>
```

| state | when |
| --- | --- |
| `Locked` | lock screen |
| `Unlock` | home screen |
| `Sleep` | display off / always-on |

* Values are typed: `integer`, `real`, and for colours `CGColor`.
* Frequently used key paths: `position.x/.y`, `opacity`, `transform.scale.xy`,
  `transform.rotation.z` (radians), `transform.translation.x/.y`,
  `bounds.size.width/.height`, `hidden`.
* Give a property a value in **all three** states. CAPlayground's exporter fills in
  the missing ones for exactly this reason: otherwise the transition does not animate.
* Do not drive the same property of the same layer from a loop and from states. Put the
  loop on a child and the state on its parent.

### Light and dark appearance

A bundle can carry separate values for the two system appearances by doubling its
states. Two naming schemes exist in the wild:

| scheme | state names | seen in |
| --- | --- | --- |
| CAPlayground ("Light/Dark per state") | `Locked Light`, `Unlock Light`, `Sleep Light`, `Locked Dark`, `Unlock Dark`, `Sleep Dark` | CAPlayground exports |
| Apple | `Lock`/`Home`/`Sleep` × `PortraitUp`/`PortraitDown`/`LandscapeLeft`/`LandscapeRight` × `Light`/`Dark` (24 states) | Apple's own wallpapers and files derived from them; their `Wallpaper.plist` has `appearanceAware = true` |

This project writes the first scheme and reads both:

```xml
<states>
  <LKState name="Locked Light"> ... </LKState>
  <LKState name="Unlock Light"> ... </LKState>
  <LKState name="Sleep Light">  ... </LKState>
  <LKState name="Locked Dark">  ... </LKState>
  <LKState name="Unlock Dark">  ... </LKState>
  <LKState name="Sleep Dark">   ... </LKState>
</states>
<stateTransitions>
  *→Unlock Light, Unlock Light→*, ... twelve entries, the usual six per appearance
</stateTransitions>
```

* The plain names `Locked`/`Unlock`/`Sleep` are **not** kept next to the suffixed ones.
* Every state still lists every overridden property; a property that does not depend on
  the appearance simply has the same value in both.
* The split is per bundle: a wallpaper may have a six-state Background and a
  three-state Floating.
* CAPlayground's editor warns that this makes a wallpaper unusable on iOS 16, so treat
  it as iOS 17+.
* A layer's image cannot be switched by a state here. Use two layers and cross-fade
  their `opacity`.

### Transitions

```xml
<stateTransitions>
  <LKStateTransition fromState="*" toState="Unlock"><elements>
    <LKStateTransitionElement key="opacity" targetId="#3">
      <animation type="CASpringAnimation" damping="50" mass="2" stiffness="300" velocity="0"
                 mica_autorecalculatesDuration="1" keyPath="opacity" duration="0.8" fillMode="backwards"/>
    </LKStateTransitionElement>
  </elements></LKStateTransition>
  ... Unlock→*, *→Locked, Locked→*, *→Sleep, Sleep→*
</stateTransitions>
```

* A property without an element switches instantly.
* The spring above (damping 50, mass 2, stiffness 300, 0.8 s) is by far the most common
  choice. `CABasicAnimation` with `duration` and `fillMode="backwards"` is the second.
* Adding `beginTime="0.15"` to a spring delays it, which gives staggered transitions.
* `duration` is how long the animation runs, not how long the spring needs. A spring
  that has not settled by then is cut off. Critical damping is `2·√(stiffness·mass)`.

## 4. Gyro wallpapers ("ParameterizedCA")

A second wallpaper type reacts to tilting the device. It differs in three places.

`Wallpaper.plist`:

```
assets.lockAndHome.default = { assetFileName = "wallpaper.ca"; type = "ParameterizedCA"; identifier; name }
logicalScreenClass = "any"; wantsDeviceMotion = true; contentVersion = 1.07; version = 6
preferredProminentColor = { default = "#FFFFFF" }; preferredTitleColor = ( "#FFFFFF02" )
```

One bundle instead of three, and (in the samples) `versions/0/` instead of `versions/1/`.

`main.caml`: the root is **not** flipped (y points up) and measured in device pixels.
It has no states. Its children are the groups `BACKGROUND` and `FLOATING`
(`CATransformLayer`), and a `<style>` dictionary replaces states and transitions:

```xml
<style>
  <wallpaperBackgroundAssetNames type="NSArray"/>
  <wallpaperFloatingAssetNames type="NSArray"/>
  <wallpaperParallaxGroups type="NSArray">
    <NSDictionary>                       <!-- device tilt -> a layer property -->
      <axis type="string" value="x"/>    <!-- x: left/right, y: up/down -->
      <image type="string" value="null"/>
      <keyPath type="string" value="position.x"/>
      <layerName type="string" value="plane"/>
      <mapMaxTo type="real" value="235"/>
      <mapMinTo type="real" value="155"/>
      <view type="string" value="Floating"/>   <!-- the group the layer lives in -->
    </NSDictionary>
  </wallpaperParallaxGroups>
  <wallpaperPropertyGroups type="NSArray">
    <NSDictionary>                       <!-- one value per state -->
      <image type="null"/>
      <keyPath type="string" value="opacity"/>
      <layerName type="string" value="plane"/>
      <v_home type="real" value="0.6"/> <v_lock type="integer" value="1"/> <v_sleep type="integer" value="0"/>
      <view type="string" value="Floating"/>
    </NSDictionary>
  </wallpaperPropertyGroups>
</style>
```

* Layers are addressed by **name**, so names must be unique.
* Tilt key paths CAPlayground offers: `position.x/.y`, `transform.translation.x/.y`,
  `transform.rotation.x/.y/.z`, `opacity`.
* This project puts one ordinary layer inside each group that restores points and a
  top-left origin (`geometryFlipped="1"`, `transform="scale(3, 3, 1)"`), so the same
  coordinates work in both wallpaper types.
* Which iOS versions accept the type is not known to this project.

## 5. Sources

* Nugget (`src/tweaks/posterboard`), AGPL-3.0 — how archives are installed
* CAPlayground (`apps/web/lib/ca`, editor canvas code, docs), CC BY-NC-SA 4.0 — export
  logic, state rules, coordinate handling
* Apple developer documentation for `CALayer`, `CAKeyframeAnimation`,
  `CASpringAnimation`, `CAMediaTiming`, `CAEmitterLayer`

No code or files from those projects are included in this repository.
