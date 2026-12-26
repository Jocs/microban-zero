# Microban Zero · 3D 打印试装包

[下载完整试装包](https://github.com/Jocs/microban-zero/raw/main/hardware/print/microban-zero-trial.zip)　·　[只下载首盘 3MF 量规](https://github.com/Jocs/microban-zero/raw/main/hardware/print/00_gauges_01.3mf)　·　[参数化 CAD 源](../cad/)

**先核孔，再试印单侧踝。** 当前有 42 个结构件和 3 个量规，适用于断电试装。未做实物打印、装配、通电或承载验证。原仿真限位内有会发生实体碰撞的姿态，禁止将原限位直接下发到改型实机。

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

## 哪些姿态会碰撞

默认参数下，119 个姿态中有 8 个出现重叠。在查看器中选择带 × 的姿态，红色标出冲突件。下表按单轴检查，其余关节均在零位。**这是已知碰撞点，不能用作限位或推断首次接触角。**

| 关节 | 左侧 rad | 右侧 rad | 主要重叠位置 |
|---|---:|---:|---|
| 髋偏航 `hip_yaw` | −0.8 | +0.8 | 左右足底 |
| 髋横滚 `hip_roll` | −0.5 | +0.5 | 内收腿与对侧小腿、踝部 |
| 髋俯仰 `hip_pitch` | +1.2 | +1.2 | 膝电机与同侧髋横滚电机、髋下桥 |
| 膝 `knee` | +1.9 | +1.9 | 同侧髋与踝部电机、连接桥 |

## 试印顺序

1. **三件量规**　只切 `00_gauges_01.3mf`，100% 原尺寸。核对 `gauge_case` 的 30 × 16 壳孔及轴心偏置，`gauge_disc` 的 Ø12 分度圆、8 孔和 Ø6.2 中心避空，`gauge_header` 的 58 × 23 板孔。用实际量具和两个同批样本复核，记录[螺纹、孔深和盘距](../../docs/servo.md)。不得用纸样或量规推断螺纹。
2. **[左踝、单腿、另一侧](../../docs/cad-legs.md)**　先取 `left_ankle_block`、`left_foot`、`left_tibia`。使用夹具和未供电的两颗 HD-1910-C001 复核装入方向、盘面、出线及回差。髋踝双机桥、双侧大腿板和加高后跟共 7 件/腿。
3. **[躯干与板卡](../../docs/cad-torso.md)**　20 件。先装两髋偏航、骨盆和胸梁，再装肩座、颈座、电池托与分电支架。四角分层压条固定 ZERO 3W 与 C1。预留 13 mm 板间距和 J14 直出，后护板加深 57 mm。49 mm 侧出仍是旧包络研究。C1 实贴与排针插合需[逐板复核](../../docs/hat.md)。
4. **[双臂与头部](../../docs/cad-upper.md)**　8 件。先在外部装好单臂，再合到肩叉，最后安装头部盘座和可拆头壳。保留检修和布线通道。
5. **复核整机**　以惰性配重代替电池，记录每件质量、总质心和紧固件外伸。用夹具缓慢检查单轴、相邻轴和左右镜像。记录首次干涉与夹线位置，更新实测参数后重建。从未验证的几何模型无法推断安全角域。

每条腿设计 44 处盘孔和 24 处壳孔，每臂 16 处盘孔和 8 处壳孔，头座 4 处盘孔，躯干内五台电机另有 20 处壳孔。壳耳沉头、盘面螺钉、板角长杆和外壳固定孔的啮合深度各异，**孔数不能作为同规格螺钉采购量**。先确认厂商批次、紧固件和工具空间。

## 打印设置

[原版打印说明](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/docs/printing.md)使用 PLA、0.12 mm 层高和 15% 填充。改型重画了盘孔、支撑、夹耳和出线，原版 XL330 盘盖和隔片已由飞特双盘与一体隔台取代。不要混用两套 STL。

本项目用 PrusaSlicer 2.9.8 复核切片，0.4 mm 喷嘴、0.16 mm 层高、0.2 mm 首层、3 道外壁、15% 填充和支撑。逐层看清通孔、长桥及夹耳下方，确保支撑可取出。窄底和高件可单独摆盘加外沿。更换机型、板面或加外沿后重新核对间距。以上是切片检查条件，未验证材料强度。包中不提供 G-code。

默认分为一盘量规和六盘结构件。在 Mac 上安装 PrusaSlicer 后，进入解压目录执行下列命令复核。它保留盘上位置，把检查文件写到临时目录。实际打印请用自己的打印机配置重新切片。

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

在仓库根目录使用 uv 和 Make。无需 GPU。首次需联网安装独立的 CadQuery 环境、下载并校验锁定的 URDF。

```sh
make cad ARGS=--gauges
make cad ARGS=--fetch
open runs/cad/index.html
```

只改局部参数即可，单位 mm。以下示例将壳孔和盘孔通孔改为 2.25，并增厚头壳。不要对整件做等比缩放。

```sh
mkdir -p local
printf '%s\n' '{"interface":{"pass_hole":2.25},"upper":{"shell":1.6}}' > local/fit-v2.json
make cad ARGS="--dimensions local/fit-v2.json --out runs/fit-v2"
```

默认输出 `runs/cad/`，仅量规为 `runs/gauges/`。每次重建会替换同名已生成目录，手工记录放在 `local/`。完整输出也打包为 `trial.zip`。在 [interface](../ankle.py)、[legs](../cad/legs.py)、[torso](../cad/torso.py)、[upper](../cad/upper.py) 中修改参数或特征逻辑。轴线偏离原模型超过 0.01 mm、零位/浅蹲/组合姿态发生超阈重叠、非闭合实体或分盘越界会阻止生成。若改变轴线，需另行核对 URDF、MJCF 和物理标定。

重建时把原 URDF 的轴向与层级应用于 CAD 轴心，消除原文件旋转小数舍入导致的微小错位。先做包围盒筛查，再用封闭三角网格求相交体积，阈值 0.001 mm³。检查零位、浅蹲、联合偏转、左右踝镜像的 9 × 9 网格（零位只计一次），以及原配置的 36 个非零单轴端点。端点冲突会保留在报告及查看器中。角度组合、螺钉、软线及真实插头没有穷举。结果与 [M0 物理仿真](../../README.md) 独立。

[机械归属和变更](../cad/NOTICE.md) · 基于 © 2026 Marc Duclusaud 的 Rhoban Microban，改型几何及对应说明遵循 CC BY-NC-SA 4.0。
