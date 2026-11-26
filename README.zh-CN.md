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
淡入淡出。**这一功能还没有在真机上确认过。**

## 命令行

```
tendies inspect  file.tendies           查看图层树、状态、素材
tendies validate file.tendies [--strict]  校验结构
tendies lint     file.tendies           性能检查：贴图内存、离屏渲染、过大的图片
tendies preview  file.tendies -o out/   每个状态、每种外观渲染一张 PNG（--clock 加一个示意时钟）
tendies preview  file.tendies --gif a.gif   渲染动图：息屏 → 锁屏 → 主屏 → 锁屏（有深色状态时接着演示深色）
tendies unpack   file.tendies dir/      解包，手动改 CAML
tendies pack     dir/ file.tendies      重新打包
tendies new      my_wallpaper.py [--device iphone-se]
```

不安装也能用：`python -m tendies_builder ...`。

`inspect`、`validate`、`lint`、`preview` 对其他工具做的壁纸同样有效。预览渲染器支持
普通图层、图片、纯色、状态、过渡动画和数值关键帧循环；粒子、渐变、文字、滤镜会被
跳过，并在输出里列出来。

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

陀螺仪视差壁纸、渐变/文字/形状/复制图层、滤镜、序列帧视频。苹果自带壁纸那种 24 个
状态（方向 × 外观）的写法可以被 `inspect`、`validate`、`preview` 读取，但不会写出。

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
