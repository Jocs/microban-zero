# 从打印装配生成 MuJoCo 连杆参数

[模型清单](../models/cad/parts.json)包含 40 个打印件、108 个硬件与线束占位、20 个刚体、19 条关节轴线。几何取自当前试装 CAD。**质量、质心和惯量均为估算，尚无实机辨识结果。** 仿真运动范围见[关节扫描](sweep.md)。

## 复现与修改

初次运行先在仓库根目录执行 `make setup`。以下命令使用与[打印试装包](../hardware/print/)一致的 CadQuery 环境，首次加 `--fetch` 下载并校验原装配 STEP 和 URDF。已缓存时可离线执行。

```sh
make dynamics ARGS=--fetch
MB_CAD_DIR=runs/dynamics .venv/bin/python -m pytest -q tests/test_dynamics_assets.py tests/test_cad_sim.py
make sweep ARGS=--fetch
MB_SWEEP_PATH=runs/sweep.json .venv/bin/python -m pytest -q tests/test_sweep.py
```

`runs/dynamics/meshes/*.stl` 保留整机零位坐标，单位 mm，包含硬件占位。**请勿用作打印文件。** `make view` 和仿真默认读取经过审阅的 `models/cad/`。上面命令只在 `runs/` 重建，不会切换运行版本。CAD 重新三角化时面片顺序可能随平台变化，按尺寸、体积和惯量验证，运行时按各自清单校验 STL 的 SHA-256。

修改安装尺寸时，三个命令应使用同一个 `--dimensions` 文件。仅改质量时可沿用同一几何的扫描。下面是参数敏感性示例，数字没有实测依据。

```sh
mkdir -p local
printf '%s\n' '{"interface":{"pass_hole":2.25},"upper":{"gap":0.15}}' > local/fit-v2.json
printf '%s\n' '{"battery_g":105,"servo_g":22}' > local/mass-v2.json
make cad ARGS="--dimensions local/fit-v2.json --out runs/fit-v2"
make dynamics ARGS="--dimensions local/fit-v2.json --mass local/mass-v2.json --out runs/dynamics-v2"
make sweep ARGS="--dimensions local/fit-v2.json --out runs/sweep-v2.json"
```

`parts.json` 与 `sweep.json` 的 `geometry_id` 绑定尺寸、上游版本、STEP 和 URDF 校验值及几何源代码。审阅几何和限位后，开发者可将对应生成命令的 `--out` 改为 `models/cad` 和 `models/cad/sweep.json`。重新启动进程，复跑 `make test`、`make sim-smoke` 和 `make simulate`。默认回归测试会对照同版本试装包，改变机械基线时一并复核打印包、质量假设和策略绑定。

## 质量和惯量依据

[生成器](../hardware/cad/dynamics.py)按零件实际所属连杆分配质量。倒装舵机的壳与盘跟随不同连杆。逐件用封闭三角网格积分，按假设质量缩放，再用平行轴定理合并到各连杆质心。每个占位只计算一次。以下默认值可通过 `--mass` 局部覆盖。

| 字段 | 默认值 | 计算方式 |
|---|---:|---|
| `print_density_g_cm3` | 0.9 g/cm³ | 假设含外壁与填充的整体有效密度，乘实体体积，约 332.38 g |
| `servo_g`、`disc_g` | 21 g、0.5 g | 单颗总重取[资料详表候选值](hardware.md)，每面盘暂分 0.5 g，余 20 g 归壳，19 颗合计 399 g |
| `zero_g`、`c1_g` | 20 g、16 g | 各板总重含元件，分别按同组板材和器件占位体积分配 |
| `battery_g`、`bms_g`、`switch_g` | 95 g、5 g、3 g | 分别放在后仓电池、保护板和开关占位 |
| `board_screws_g`、`wires_g` | 2 g、20 g | 全部板螺钉、全部线束分别按同组占位体积分配 |

整机名义总质量约 **892.38 g**，零位质心相对躯干原点约为 **(2.90, 0.03, 0.14) mm**。所有零件内部都假定均匀分布。线束随对应连杆刚性移动，仅表示近端占位。未单列其它紧固件、轴承、胶、配电改件和软线弯曲。收货后应先称裸件、带盘舵机、板叠和成组线束，再称完整连杆并测质心，检查是否漏计或重复计重。

## 坐标与校验

- 躯干坐标 X 向前、Y 向左、Z 向上。所有 `origin_m` 和 `com_m` 使用零位躯干坐标。加载时将子连杆原点减去父连杆原点，部件质心减去所属连杆原点。各轴符号按原 URDF，轴线取装配 CAD。
- `inertia_kg_m2` 为绕各自质心、沿躯干零位坐标轴表达的惯量张量，依次为 xx、yy、zz、xy、xz、yz。整机 `assembly` 只描述零位。测试独立积分 STL 四面体，复算各零件惯量、连杆与整机的平行轴关系。
- `imu_m` 取前胸 C1 上 U11 包络中心 (13.425, 2.5, 50) mm。传感器的安装旋转、敏感点与偏差需按实物标定。`sole_outline_m` 为足底最低面八个顶点，中心 (19, ±36, −167.613) mm，避开后叉外伸导致的包围盒中心偏差。
- 质量积分使用完整装配网格。MuJoCo 的接触近似与 [CAD 实体干涉检查](sweep.md)独立，不能依据物理引擎未报告接触推断装配无干涉。

## 从装配到接触

运行 `make sim-smoke`，在 `runs/sim/` 查看 `summary.json` 与 `scene.xml`。后者是实际回读并完成落地检查的自由基座模型，保留对仓库 `models/cad/meshes/` 的相对路径。单独复制 XML 会缺少网格。交互控制和失效保护由 `make view` 运行，单独加载 XML 不含控制器。

- 148 个网格分配到 20 个刚体。板卡、线束占位、舵盘及小五金参与外观和质量估算。线束夹挤用 CAD 求交检查。模拟 IMU 在 U11 位置输出躯干坐标系下的角速度，重力方向由仿真姿态获得，未模拟传感器融合延迟。
- [MuJoCo 网格接触](https://mujoco.readthedocs.io/en/3.7.0/computation/index.html#collision-detection)使用凸近似。将左右髋叉、股骨、小腿和脚每侧分别分为 5、6、6、3 个凸体，避免一个大凸包填满叉内空隙。其余打印件与舵机壳按件接触。相邻父子刚体按引擎规则过滤，固定骨盆时对躯干与直属子连杆显式应用同一规则。
- 双肩横滚在零位时支架紧贴舵机壳。对这两个关节设置 `margin="0.002"`，让软限位提前 0.002 rad 起作用，减少受力时越过零位的情况。这个经验值只用于求解器。第 99 帧目标为零，左右反馈约为 ±0.00173 rad。[逐帧复核](sweep.md#用仿真反馈复查干涉)直接检查反馈角。
- [回归测试](../tests/test_cad_sim.py)核对编译后的网格位置、轴线、惯量张量、质心和传感器。在固定骨盆下直接摆放端点姿态，只复查几何。11 组调整前的组合干涉仍能触发接触。收窄后的单轴、双轴及镜像端点没有自接触。重力、伺服响应、浅蹲和故障保护另用推进物理时间的测试验证。

## 上游和许可

基于 © 2026 Marc Duclusaud 的 [Rhoban Microban d0a128d](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad)，保留原轴线和轮廓，局部适配 HD-1910-C001、Radxa ZERO 3W 与 Pollen C1。改型网格与机械数据遵循 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)，保留署名和同许可，商业用途需另获许可。舵机、板卡均使用自建占位，未分发原厂 CAD。[来源及变更说明](upstream.md)与[校验值](../hardware/sources.json)随仓库维护。
