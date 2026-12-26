# 六轴腿与脚的断电试装

[腿部参数模型](../hardware/cad/legs.py)每侧 7 件，另需骨盆内的髋偏航舵机。结构参考 [Rhoban Microban 的装配顺序](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/docs/assembly.md)、[原 CAD](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad) 与 [URDF](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/model/urdf/robot.urdf)。© 2026 Marc Duclusaud，改型沿用 [CC BY-NC-SA 4.0](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad/LICENSE)。按 HD 双盘重建叉板、双机桥、加强肋和抬高后跟。**仅供断电试印和尺寸检查，未进行载荷、疲劳或实物运动验证。**

## 定位与参数

躯干坐标以毫米计，X 向前、Y 向左、Z 向上。左腿 Y = 36，右腿 Y = −36。髋偏航盘中心在 X = 0、Z = 0，连接叉向下。表中位置为双盘中点，俯仰主动盘朝体外。横滚轴中点沿 X 轴移位以让出紧固件，保留旋转轴线。控制正向须逐轴实测。

| 关节 | X | Z | 长端 | 主动盘 | 壳体固定位置 |
| --- | ---: | ---: | --- | --- | --- |
| 髋横滚 | −23.5 | −21.4 | −Z | +X | 髋下桥，双盘固定在偏航叉 |
| 髋俯仰 | 18.5 | −21.4 | −Z | 朝外 | 髋下桥 |
| 膝 | 23.5 | −83.4 | +Z | 朝外 | 两片大腿夹板 |
| 踝俯仰 | 15.5 | −144.6131 | +Z | 朝外 | 踝上桥，双盘固定在小腿叉 |
| 踝横滚 | −16 | −144.6131 | +Z | +X | 踝上桥 |

前后两支脚叉承接踝横滚盘。足底中心 X = 19、Z = −167.6131，外接矩形 90 × 45，左右内缘相距 27。后叉超出接地后沿 10.4，斜撑抬高，保留原名义接地范围。

先跑 `make cad ARGS=--gauges`，按[量测说明](servo.md)比对壳孔、盘面和中心帽。完整生成用 `make cad ARGS=--fetch`。量规通过后再改 `interface` 的舵机尺寸及 `legs` 的结构参数。例子把试印孔径改为 2.25，保留 3.5 的从动盘隔台。不要直接缩放 STL。

```sh
mkdir -p local
printf '%s\n' '{"interface":{"pass_hole":2.25},"legs":{"cable_lift":3.5}}' > local/leg-fit.json
make cad ARGS="--dimensions local/leg-fit.json --out runs/leg-fit"
```

## 打印、配合与装配

每侧文件名以 `left_` 或 `right_` 开头，保持对应关系。先试印一侧。检查切片中悬空面、槽边、沉头和窄壁，局部加支撑，拆除后清理盘面和孔道。底板和叉臂交界处要有连续外壁。

| 部件 | 方向与支撑 | 断电装配顺序 |
| --- | --- | --- |
| `yaw_cradle` | 偏航贴盘面朝平台。检查横孔、隔台下沿和导槽支撑 | 先从下方固定偏航盘，再从下方沿导槽推入髋横滚舵机，水平锁两盘 |
| `hip_block` | 桥底朝平台，夹耳向上 | 从下方托住横滚壳，先锁靠近俯仰电机的一侧，再由前方放入俯仰壳 |
| `femur_inner`、`femur_outer` | 两板分印，髋端叉外面朝平台。膝端有台阶，需要支撑 | 从内外两侧装到髋俯仰盘和膝壳，内板双窗对准膝插座。锁壳孔前确认窗口位置 |
| `foot`、`ankle_block` | 足底贴平台，检查斜撑和隔台。踝上桥翻面，夹耳向上 | 先把横滚舵机从上方装入脚叉并锁两盘。再装上桥固定横滚壳，然后从前方装入踝俯仰壳 |
| `tibia` | 侧放，整片上层叉板、横撑下方和隔台需要可拆支撑 | 从下往上套入膝盘，装好两侧后再从下方引入踝俯仰盘。检查两端均能对孔 |

每处盘接合用 PCD 12 的四个对角孔，通孔 Ø2.2，中心 Ø6.2 避空。偏航用单面，其他五轴均用双面。每侧共 44 个盘孔、24 个壳孔，未计骨盆内偏航壳。夹耳有 Ø3.9 的 90° 沉头，名义 2.4 厚。壳耳外面至主动叉间隙仅 0.6，螺帽不得突出。主动盘贴合厚 2.4，从动盘有一体隔台，总厚 5.9。按实际螺纹、沉头高度和允许旋入深度分别选紧固件。原中心帽保留，叉臂内侧导槽名义宽 5.45、深 1.2。若插入或对孔费力，停下复量盘距、孔相位、螺帽凸出和打印收缩，禁止用螺丝强拉校形。

## 线束与复核边界

[候选 STEP](servo.md) 两个插座分居壳宽方向 ±5.1 至 ±8.7，距轴心向长端 4.85–12.65，针尖朝从动面。实物料号待核。盘周从动叉面相对壳安装面的名义距离为 6.5，Ø16 隔台仍占据盘心。膝内夹板两处 5 × 9.2 窗口沿壳孔之间布置。插头、卡扣、导线与紧固件未全部参与碰撞检测。

接线先于封住从动侧。俯仰与膝从内侧绕开盘外缘，横滚从后侧沿两旁引线。穿过双机桥的 12 × 4.4 窗，靠 2.6 宽槽束线，跨关节处独立留活动弯。不得跨越盘面、进入叉板导槽或将线夹在桥和壳之间。量插拔行程、弯曲半径和拔线工具空间。任何位置夹线、碰帽、卡滞或盘面翘起都应停止试装。

查看生成目录的 `inspection.json`，按姿态核查相交件。双脚内旋、单腿内收、大幅髋屈伸和深屈膝均可能发生干涉。离散姿态无相交不代表连续轨迹、层间强度或通电运动安全。保留原仿真限位，实机安全角域须按试装结果另行收窄。

## 单独复查双腿

默认参数下，左右腿 10 颗舵机中点相对 URDF 轴线最大径向偏差为 0.000533 mm，另两颗髋偏航舵机由骨盆模块定位。双腿局部检查的 119 组基准姿态中有 8 组相交，左右各有髋内偏航、髋内收、髋俯仰正限和膝正限。零位、浅蹲、组合姿态和踝双轴 ±20° 每 5° 的 81 格均未检出实体相交。计数包括零位复用，腿部结果不包含躯干和手臂。

另测双膝同屈。髋、踝留零时，0.65 和 1.0 rad 未检出相交，到 1.2 rad 时同侧髋下桥与踝上桥各相交约 110 mm³。髋、踝俯仰各补偿一半时结果不同。可在完成上游资料下载后，使用与主程序相同的脚本依赖复查。

```sh
uv run --no-project --python 3.12 --with cadquery==2.6.1 --with cadquery-ocp==7.8.1.1.post1 \
  --with numpy==2.3.5 --with trimesh==4.9.0 --with manifold3d==3.3.2 python - <<'PY'
from hardware.cad import check, legs
from hardware.cad.common import Fit, Kit
from hardware.kinematics import mirrored

kit = Kit(Fit())
legs.build(kit, kit.p)
chain = check.tree()
axes = check.axes(kit, chain, partial=True)
print(max(row["radial_error_mm"] for row in axes.values()))
samples = list(check.poses())
for q in (0.45, 0.65, 0.85, 1.0, 1.2, 1.4):
    samples.append((f"knee-{q}", mirrored({"knee": q})))
    samples.append((f"squat-{q}", mirrored({"hip_pitch": -q/2, "knee": q, "ankle_pitch": -q/2})))
meshes = {name: check.mesh(part.shape, name) for name, part in kit.parts.items()}
for row in check.collisions(kit, chain, meshes, samples):
    if row["overlaps_mm3"]:
        print(row["pose"], row["overlaps_mm3"])
PY
```
