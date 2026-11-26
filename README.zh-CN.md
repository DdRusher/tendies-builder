# tendies-builder

用 Python 代码编写 iOS 动态锁屏壁纸（`.tendies`），并提供命令行工具来查看、校验、
预览任意 `.tendies` 文件。

[English](README.md)

![Orbit 示例：息屏 → 锁屏 → 主屏 → 锁屏](docs/orbit.gif)

`.tendies` 文件通过 [Nugget](https://github.com/leminlimez/Nugget) 或 Pocket Poster
导入手机。里面是 Core Animation 图层树，由系统的 PosterBoard 实时渲染，并会随锁屏、
解锁、息屏三种状态切换。

> **当前状态：早期版本。** 用 `wp.save(out, template=...)`（描述文件取自一个确定
> 能用的壁纸）构建的壁纸，已在 iPhone SE 3、iOS 18.7 上通过 Nugget 导入并确认可用。
> 工具自己生成的描述文件（不带 `template=`）还没有在真机上确认过。如果导入后不显示，
> 请改用 `wp.save(out, template="一个确定能用的壁纸.tendies")` 构建，并欢迎提 issue。

## 安装

```
pip install git+https://github.com/DdRusher/tendies-builder
pip install pillow numpy        # 只有预览和示例需要
```

需要 Python 3.9+。核心功能（构建、校验、性能检查）没有任何依赖。

## 20 行写一张壁纸

```python
from tendies_builder import Layer, Spring, Wallpaper, validate

wp = Wallpaper("Hello", device="iphone", bg="0.02 0.02 0.05")   # 390x844 点
W, H = wp.width, wp.height
bg = wp.background                                              # 画在时钟下面
bg.transition = Spring.critical(stiffness=160)                  # 不回弹

orb = Layer("orb", (160, 160), (W / 2, H * 0.55),
            image=bg.asset("orb.png", open("orb.png", "rb").read()))
orb.loop("opacity", [0.75, 1, 0.75], duration=6)                # 一直呼吸

group = Layer("group", (W, H), (W / 2, H / 2), group_opacity=False).add(orb)
bg.add(group)

#                属性                    锁屏    主屏    息屏
bg.state(group, "transform.scale.xy",   1.0,    1.6,    0.8)
bg.state(group, "opacity",              1.0,    0.35,   0.0)

wp.save("hello.tendies")
print(validate("hello.tendies", strict=True).text())
```

`tendies new my_wallpaper.py` 会生成一份可以直接运行的入门脚本；
[`examples/orbit.py`](examples/orbit.py) 是一张完全用代码画出来的完整壁纸。

## 深色 / 浅色外观

某个值在深色模式下要不一样，就加上 `dark=(锁屏, 主屏, 息屏)`；前面三个位置参数这时
表示浅色模式的值。

```python
#                             锁屏   主屏   息屏         锁屏   主屏   息屏
bg.state(day_sky,   "opacity", 1.0,  0.85,  0.0,  dark=(0.0,   0.0,   0.0))
bg.state(night_sky, "opacity", 0.0,  0.0,   0.0,  dark=(1.0,   0.85,  0.0))
bg.state(scene, "transform.scale.xy", 1.0, 1.5, 0.7)      # 两种外观相同
```

![昼夜示例：先浅色，再切到深色](docs/daynight.gif)

完整脚本见 [`examples/daynight.py`](examples/daynight.py)。这样的文档会写成六个状态
`Locked Light` … `Sleep Dark`，即 CAPlayground 导出的写法（需要 iOS 17+）。
`tendies preview` 会把两种外观都渲染出来。状态不能更换图层的图片，需要两个图层交叉
淡入淡出。已在 iPhone SE 3、iOS 18.7 上确认可以随外观切换。

## 不只是图片

![Showcase 示例](docs/showcase.gif)

```python
from tendies_builder import Gradient, Shape, Path, Text, Replicator, TransformLayer

sky = Gradient("sky", (W, H), (W / 2, H / 2), ["0.03 0.04 0.12", "0.32 0.14 0.33"])
sky.loop("colors", [night, dusk, night], 24)                       # 颜色缓慢变化

ring = Shape("ring", (200, 200), (W / 2, H / 2), Path.arc(100, 100, 98, -90, 270),
             stroke="1 0.86 0.7", line_width=1.6, line_cap="round")
bg.state(ring, "strokeEnd", 1, 1, 0)                               # 亮屏时线条自己画出来

wave = Replicator("wave", (W, 20), (W / 2, 600), count=13, offset=(26, 0), delay=0.14)
wave.add(dot)                                                      # 一个会动的点变成一排波浪

card = Layer("card", (270, 84), (W / 2, 60), color="1 1 1 0.06", corner_radius=18,
             border_width=1, border_color="1 0.86 0.7 0.55", clip=True, blend="screen")
card.filter("gaussianBlur", 0)
bg.state(card, "filters.gaussianBlur.inputRadius", 0, 9, 0)        # 回到主屏时变模糊
card.add(Text("title", (270, 26), (135, 34), "Hello", font_size=19))

spinner = Layer("spinner", (28, 28), (W / 2, 740)).frames(frame_names, fps=8)   # 序列帧
```

| | |
| --- | --- |
| `Gradient` | 线性 / 径向 / 锥形渐变，可设 `locations`，颜色可做循环动画 |
| `Shape` + `Path` | 填充和描边的矢量形状；`Path.rect`、`.ellipse`、`.arc`、`.polygon` 或 `move/line/curve` |
| `Text` | 静态文字，使用 iOS 自带字体 |
| `Replicator` | 把子图层重复多份，每份可以有位移、旋转、渐隐和时间延迟 |
| `TransformLayer` | 让子图层保持在 3D 空间里；配合 `perspective=`，子图层的 `rotation_x` / `rotation_y` 才有立体感 |
| `LiquidGlass` | 会折射背后内容的玻璃面板（**仅 iOS 26+，实验性**；见 [`examples/glass.py`](examples/glass.py)） |
| `layer.filter(种类, 数值)` | `gaussianBlur`、`colorSaturate`、`colorContrast`、`colorBrightness`、`colorHueRotate`；用 `filters.<种类>.<参数>` 做动画。另有 `CISepiaTone`（只能是固定值） |
| `layer.mask(另一个图层)` | 蒙版：只在另一个图层（`Shape`、`Gradient` 或图片图层）不透明的地方显示本图层；蒙版本身可以做动画 |
| `color_matrix(r, g, b, bias, alpha)` | 生成 `layer.filter("colorMatrix", ...)` 用的数字：灰度、染色、通道互换（只能是固定值） |
| `blend=` | `"add"`、`"screen"`、`"multiply"`、`"overlay"` 等（见 `BLEND_MODES`） |
| `border_width=`、`border_color=`、`clip=` | 描边，以及按（圆角）边界裁剪子图层 |
| `layer.frames(图片列表, fps=)` | 循环播放的序列帧 |
| 状态和循环里的颜色 | `bg.state(l, "backgroundColor", "1 0 0", "0 0 1", "0 0 0")`、`l.loop("backgroundColor", [...], 6)` |

[`examples/showcase.py`](examples/showcase.py) 把它们全用了一遍。这些写法来自
CAPlayground 的导出逻辑和社区壁纸里的实例，预览也能画出来。在 iPhone SE 3、iOS 18.7
上，这个示例的全部内容都正常显示：渐变、形状、文字、复制图层、序列帧、叠加混合、描边、
圆角、模糊动画和 3D 倾斜的卡片。[`examples/mask.py`](examples/mask.py) 在同一台手机上
确认了蒙版和颜色矩阵可用。`CISepiaTone` 没有在真机上试过。

有一点预览体现不出来：用 `rotation_x` / `rotation_y` 倾斜的图层是真的向后倒的，它靠后
的一半会被深度为 0 的图层挡住。给 `TransformLayer` 设一个大于这段深度的 `z=` 即可，
示例里就是这样做的。

`LiquidGlass` 需要 iOS 26。在 iOS 18.7 上壁纸仍能导入，其余内容照常显示，只是玻璃面板
不出现；本项目还没有人在 iOS 26 上验证过它。

## 陀螺仪壁纸（实验性）

`GyroWallpaper` 生成会随手机倾斜而动的那种壁纸：只有一棵图层树，分 `background` 和
`floating` 两组；`tilt()` 把倾斜角度映射到图层属性上，`state()` 给属性在三个状态下各
设一个值。

```python
from tendies_builder import GyroWallpaper

wp = GyroWallpaper("Depths", device="iphone")
wp.floating.add(plane)
wp.tilt(plane, "x", "position.x", W / 2 - 40, W / 2 + 40)      # 左右倾斜时横向滑动
wp.state(plane, "opacity", 1.0, 0.6, 0.0)                      # 锁屏、主屏、息屏
wp.save("depths.tendies")                                      # 或 template="某个陀螺仪壁纸.tendies"
```

`tendies preview --tilt 0.5,-0.3` 可以渲染倾斜后的画面，GIF 会自动摆动倾斜角度。完整
例子见 [`examples/gyro.py`](examples/gyro.py)。参考的样本都是为较新的 iPhone 制作的。
在 iPhone SE 3、iOS 18.7 上，这个例子能导入并显示画面，但倾斜手机没有反应，所以倾斜
效果仍算未确认。

## 命令行

```
tendies inspect  file.tendies           查看图层树、状态、素材
tendies validate file.tendies [--strict]  校验结构
tendies lint     file.tendies           性能检查：贴图内存、离屏渲染、过大的图片
tendies preview  file.tendies -o out/   每个状态、每种外观渲染一张 PNG（--clock 加一个示意时钟）
tendies preview  file.tendies --gif a.gif   渲染动图：息屏 → 锁屏 → 主屏 → 锁屏（有深色状态时接着演示深色）
tendies preview  file.tendies --tilt 0.5,-0.3   陀螺仪壁纸：指定手机倾斜角度
tendies unpack   file.tendies dir/      解包，手动改 CAML
tendies pack     dir/ file.tendies      重新打包
tendies new      my_wallpaper.py [--device iphone-se]
```

不安装也能用：`python -m tendies_builder ...`。

`inspect`、`validate`、`lint`、`preview` 对其他工具做的壁纸同样有效。预览渲染器支持
图片、纯色、渐变、形状、文字、复制图层、描边、裁剪、常用滤镜和混合模式、状态、过渡、
循环动画、序列帧和陀螺仪倾斜。它只是近似（文字用替代字体，3D 没有透视），没画出来的
东西（例如粒子、颜色矩阵滤镜）会在输出里列出。

## 基本概念

| | |
| --- | --- |
| `Wallpaper` | 包含三个 `Document`：`background`（时钟下方）、`floating`（时钟上方）、`foreground` |
| `Layer` | 一个 `CALayer`：尺寸和位置以点为单位，可带图片、颜色、缩放、旋转 |
| `layer.loop(属性, 数值列表, 时长)` | 无限循环的关键帧动画 |
| `doc.state(layer, 属性, 锁屏值, 主屏值, 息屏值)` | 随状态变化的属性，切换时自动过渡 |
| `doc.state(..., dark=(锁屏值, 主屏值, 息屏值))` | 深色外观下使用另一组值 |
| `Spring`、`Spring.critical()`、`Basic` | 过渡动画的方式；`delay=` 可以让元素错开启动 |
| `Emitter` | 粒子（实验性，预览不绘制） |
| `Wallpaper(states="apple")` | 改用苹果的状态命名（`Lock PortraitUp Light` 等），而不是 CAPlayground 的 |

库会强制执行的几条格式规则：

* 状态属性必须在三个状态里都给值
* 同一图层的同一属性，只能由循环动画或状态二者之一控制；需要两者时，把循环动画放在
  子图层上
* 循环动画的相位偏移（`offset=`）是通过改写关键帧实现的，不使用 `timeOffset`

屏幕尺寸：`iphone-se` 375×667、`iphone` 390×844、`iphone-pro` 393×852、
`iphone-max` 430×932 等，见 `tendies_builder.DEVICES`；也可以传 `size=(w, h)`。

## 文档

* [docs/FORMAT.md](docs/FORMAT.md)：`.tendies` 文件内部结构（英文）
* [docs/PERFORMANCE.md](docs/PERFORMANCE.md)：怎样让壁纸更省电省内存（英文）

## 暂不支持

翻页特效（目前不知道有任何实现机制）、网格变形（没有可参照的样本）、显示实时数据的文字，以及直接导入视频文件（请先用 ffmpeg 等工具拆成
图片帧）。

## 开发

```
pip install pytest pillow numpy
pytest
```

## 致谢与许可

MIT 许可。格式知识来自 [Nugget](https://github.com/leminlimez/Nugget)（AGPL-3.0）、
[CAPlayground](https://github.com/CAPlayground/CAPlayground)（CC BY-NC-SA 4.0）和苹果
Core Animation 文档；本仓库不包含这些项目的任何代码或文件。想要可视化编辑器请用
CAPlayground。

请只发布你有权分享其素材的壁纸。
