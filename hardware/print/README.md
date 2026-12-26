# Microban Zero · 3D 打印试装包

[下载完整试装包](https://github.com/Jocs/microban-zero/raw/main/hardware/print/microban-zero-trial.zip)　·　[只下载首盘 3MF 量规](https://github.com/Jocs/microban-zero/raw/main/hardware/print/00_gauges_01.3mf)　·　[参数化 CAD 源](../cad/)

**先核孔，再试印单侧踝。** 当前有 40 个结构件和 3 个量规，适用于断电试装。未做实物打印、装配、通电或承载验证。原仿真限位内有会发生实体碰撞的姿态，禁止将原限位直接下发到改型实机。

## 看模型，找文件

完整解压后打开 `index.html`。拖动旋转、滚轮缩放，可切换正背面、隐藏硬件、选件隔离、分解或检查碰撞。没有 WebGL 2 时可用 CAD 软件打开 `assembly.step`。查看器根据关节轴线摆放零件，未模拟重力或驱动力。

![Microban Zero 零位装配与硬件外形占位](assembly.png)

| 文件 | 坐标和用途 |
|---|---|
| `BOM.md`、`parts.json` | 每个文件对应一个实例，包含盘号、摆放方向和包围盒。左右件分别打印 |
| `3mf/*.3mf` | 180 × 180 mm 虚拟平台，按零件包围盒留 12 mm 间隔。核心 3MF，需自行选择打印机、材料和支撑 |
| `stl/*.stl` | 单体二进制 STL，按 mm 导入，建议打印面已置于 Z = 0 |
| `step/*.step` | 单件实体保留整机零位坐标，直接叠合。量规保留自身原点 |
| `assembly.step` | 整机带名称和彩色参考体。包含舵机、板卡等占位，请勿整机切片 |
| `dimensions.json`、`inspection.json` | 本次输入、基准提交、19 条轴线误差、各姿态弧度和相交体积 |

## 与原版的差异

底稿是 [Rhoban Microban d0a128d 的装配 STEP](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad/microban.step)。[原件索引](../cad/original.py)把每个打印件对应到同坐标的原实体。骨盆、左右肩轴承托和髋踝前端的八件轴套盘及盖原样保留。四根板间隔柱按新板叠尺寸单独生成。其余件在原实体上局部切削或补料。不要与上一版开放胸架的打印件混用。

默认参数下，头部保留原体积约 99.9%，胸壳 97.5%，前臂 96.2%，脚部 96.4%。核对 `inspection.json` 的 `original_parts`，按装配位置下两份封闭网格的交集体积 `common_mm3` 除以原件体积 `original_mm3`。该比值受三角化精度影响，不代表强度或实物配合。

## 哪些姿态会碰撞

119 个姿态中有 14 个单轴端点出现重叠。查看器的 × 标出这些姿态，红色表示冲突件。其余关节均在零位。**所列角度不能当作实机限位，也不能据此推断首次接触角。**

| 关节 | 左侧 rad | 右侧 rad | 主要重叠位置 |
|---|---:|---:|---|
| 髋偏航向内 | −0.8 | +0.8 | 左右足底 |
| 髋偏航向外 | +0.8 | −0.8 | 同侧大腿与下垂前臂 |
| 髋横滚 | −0.5 | +0.5 | 内收腿与对侧小腿、踝部 |
| 髋俯仰 | +1.2 | +1.2 | 大腿叉与髋双机座 |
| 膝 | +1.9 | +1.9 | 同侧髋、踝电机与支座 |
| 踝俯仰 | −1.1 和 +0.55 | −1.1 和 +0.55 | 8 mm 直出线束占位与小腿内侧，待实测弯线 |

## 试印顺序

1. **三件量规**　只切 `00_gauges_01.3mf`，100% 原尺寸。核对 `gauge_case` 的 30 × 16 壳孔及轴心偏置，`gauge_disc` 的 Ø12 分度圆、8 孔和 Ø6.2 中心避空，`gauge_header` 的 58 × 23 板孔。用实际量具和两个同批样本复核，记录[螺纹、孔深和盘距](../../docs/servo.md)。不得用纸样或量规推断螺纹。
2. **[左踝、单腿、另一侧](../../docs/cad-legs.md)**　每腿 12 件。先试印 `left_foot`、`left_tibia` 和 `left_ankle_*` 四件。后叉沿轴线向后延伸 2.6 mm，接地面位置不变。用两颗未供电的 HD 舵机试配隔片、薄螺母、前端独立轴套和出线窗。
3. **[躯干与板卡](../../docs/cad-torso.md)**　9 件。沿用原前胸竖装四柱，ZERO 3W 和 C1 的板间净距暂取 10 mm。J14 短弯线随板叠从下方装入。保留原后仓和开关孔，原充电板会碰颈舵机，不能直接装回。板卡版本和 IMU 方向需[逐板复核](../../docs/hat.md)。
4. **[双臂与头部](../../docs/cad-upper.md)**　7 件。保留原屏框头和锥形手臂，仅修配合面、孔与线窗。肘电机中点沿轴向外移 1 mm，两侧均需复量实际插头。先装单臂，再装头。
5. **复核整机**　以惰性配重代替电池，记录每件质量、总质心和紧固件外伸。用夹具缓慢检查单轴、相邻轴和左右镜像。记录首次干涉与夹线位置，更新实测参数后重建。从未验证的几何模型无法推断安全角域。

**不要按原版螺钉长度整套采购。** 飞特双盘、从动盘、隔片和前轴套的有效啮合深度需逐项核实。核对实物孔型、批次和工具空间后再选紧固件。

## 打印设置

[原版打印说明](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/docs/printing.md)使用 PLA、0.12 mm 层高和 15% 填充。髋、骨盆、肩和前臂需留意轴承面和接触面的打印方向。

本项目用 PrusaSlicer 2.9.8 复核切片，0.4 mm 喷嘴、0.16 mm 层高、0.2 mm 首层、3 道外壁、15% 填充和支撑。逐层看清通孔、长桥及夹耳下方，确保支撑可取出。窄底和高件可单独摆盘加外沿。更换机型、板面或加外沿后重新核对间距。以上是切片检查条件，未验证材料强度。包中不提供 G-code。

默认分为一盘量规和五盘结构件。在 Mac 上安装 PrusaSlicer 后，进入解压目录执行下列命令复核。它保留盘上位置，把检查文件写到临时目录。实际打印请用自己的打印机配置重新切片。

```sh
slicer=/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer
temp_dir=$(mktemp -d)
for plate in 3mf/*.3mf; do
  "$slicer" --info "$plate" &&
  "$slicer" --export-gcode --dont-arrange --layer-height 0.16 --first-layer-height 0.2 \
    --nozzle-diameter 0.4 --filament-diameter 1.75 --fill-density 15% --perimeters 3 \
    --support-material --bed-shape '0x0,180x0,180x180,0x180' \
    --output "$temp_dir/$(basename "$plate" .3mf).gcode" "$plate" || break
done
```

## 参数化重建

在仓库根目录使用 uv 和 Make。无需 GPU。首次需联网安装独立的 CadQuery 环境、下载并校验锁定的装配 STEP 与 URDF。

```sh
make cad ARGS=--gauges
make cad ARGS=--fetch
open runs/cad/index.html
```

只改局部参数即可，单位 mm。以下示例将壳孔和盘孔通孔改为 2.25，上臂单侧配合间隙改为 0.15。不要对整件做等比缩放。

```sh
mkdir -p local
printf '%s\n' '{"interface":{"pass_hole":2.25},"upper":{"gap":0.15}}' > local/fit-v2.json
make cad ARGS="--dimensions local/fit-v2.json --out runs/fit-v2"
```

默认输出 `runs/cad/`，仅量规为 `runs/gauges/`。每次重建会替换同名已生成目录，手工记录放在 `local/`。完整输出也打包为 `trial.zip`。原装配的足底、关节轴线与孔距固定，旧踝草模的架高、足底尺寸等参数不适用。在 [interface](../ankle.py)、[legs](../cad/legs.py)、[torso](../cad/torso.py)、[upper](../cad/upper.py) 中修改参数或特征逻辑。轴线偏离原模型超过 0.01 mm、零位/浅蹲/组合姿态发生超阈重叠、非闭合实体或分盘越界会阻止生成。若改变轴线，需另行核对 URDF、MJCF 和物理标定。

重建时把原 URDF 的轴向与层级应用于 CAD 轴心，消除原文件旋转小数舍入导致的微小错位。先做包围盒筛查，再用封闭三角网格求相交体积，阈值 0.001 mm³。检查零位、浅蹲、联合偏转、左右踝镜像的 9 × 9 网格（零位只计一次），以及原配置的 36 个非零单轴端点。端点冲突会保留在报告及查看器中。角度组合、螺钉、软线及真实插头没有穷举。结果与 [M0 物理仿真](../../README.md) 独立。

[机械归属和变更](../cad/NOTICE.md) · 基于 © 2026 Marc Duclusaud 的 Rhoban Microban，改型几何及对应说明遵循 CC BY-NC-SA 4.0。
