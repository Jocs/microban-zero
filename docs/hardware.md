# M1 · 左踝试装、整机包络与台架记录

**[整机 3D 打印试装包](../hardware/print/README.md)已独立提供。** 运行 `make cad ARGS=--fetch` 生成 19 轴改型的 STEP、STL、3MF 和交互查看器。这里的 `make ankle` 保留早期简化体检查。两版均未经过试印、通电或承载试验。所有假定尺寸仅供排查干涉，不能作为实机行程、紧固或供电参数。

## 查看和复算

从仓库根目录运行。草模使用单独的 uv 脚本环境，首次下载依赖，后续可以离线运行。

```sh
make ankle
open runs/ankle/index.html
uv run --script hardware/check_fit.py -v
```

- 拖动旋转，滚轮缩放。红色为小腿，绿色为双机桥，蓝色为足部，黄色为线束占位。隐藏叉板可对照两面舵盘。两个滑块同步选择扫描姿态。
- [参数与布尔实体](../hardware/ankle.py)以毫米建模。在 `local/trial.json` 放入变化量对应的**新值**，如 `{"plate":2.6}`，运行 `make ankle ARGS="--dimensions local/trial.json --out runs/trial"`。保留每次的输入和报告。若改为 `{"sole_depth":15}`，将触发故意干涉的反例，返回 1。
- `report.json` 中三个刚体组两两检查，先比较同组的实体体积和与并集，再用相对旋转计算组间最小间隙及相交体积。每对数值分别为间隙（搜索上限 1 mm）及重叠体积（mm³）。默认俯仰、侧倾从 −20° 到 +20° 各 9 档。81 个离散姿态均未检出重叠，15 mm 反例中 54 个姿态重叠。通过只表示该网格的简化体结果。未检查连续扫掠、装配公差、螺纹、柔性线弯折、应力或寿命。
- `make ankle` 只生成本地 WebGL 预览和报告，简化模型的制造导出始终关闭。M0 物理仿真使用[整机改型 CAD](dynamics.md)。查看当前左踝请运行 `make view`，按方向键选择对应关节。

## 实际查阅的上游版本

[来源清单](../hardware/sources.json)包含精确提交和逐文件 SHA256。原文件只在 `local/mech/`。复核授权后用 `python3 hardware/compare.py --fetch` 下载缺失文件，已有文件校验失败时停止。去掉 `--fetch` 只读离线校验。可选 `uv run --script hardware/compare.py --measure` 使用独立 OpenCascade 环境复算包络，首次下载和解析整机 STEP 较慢。此步骤独立于运行时。

| 来源 | 复核结果和使用范围 |
|---|---|
| [Rhoban Microban](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad) | 读取整机及四件 STEP、URDF 和双机块装配说明。CAD © 2026 Marc Duclusaud，[CC BY-NC-SA 4.0](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad/LICENSE)。试装包从装配 STEP 提取原件并按硬件接口局部修改，原件和改型件均沿用该许可。 |
| [MOZI](https://github.com/ZhibanpandaRobot/mozi_hardware/tree/a4439da75f5d3114f2dd53a987037bfb080383bc/model) | 查阅 3MF 对象、前后支撑、转轴、脚底和标零工装 STL。原脚底外包络约 101.35 × 41.5 × 50 mm，整件工装约 230 × 47 × 298 mm。只参考分件与双侧定位。模型[另有许可](https://github.com/ZhibanpandaRobot/mozi_hardware/blob/a4439da75f5d3114f2dd53a987037bfb080383bc/model/LICENSE.md)，未授权不得商用或付费代打。 |
| [OpenMicroDuck](https://github.com/JoyandAI/OpenMicroDuck/tree/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc) | 对照 XL330 STEP、V2 左踝 STL、飞特规格书和 v1.4 PCB。CAD 按 [CC BY-NC-SA 4.0](https://github.com/JoyandAI/OpenMicroDuck/blob/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/LICENSE)。不分发设计文件，未移植鸭子的单轴踝或 ID 200。 |
| [Pollen RPI Robot HAT C1](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9) | 锁定 ASE01187-C1 的 PCB、BOM、POS 和 STEP 压缩包。按[选型记录](fanhao.md)区别 C1、D1 与复刻板。仅引用测量值。 |
| [飞特 HD-1910-C001](https://github.com/ftservo/ftservo-wiki/tree/5637b7985bffb9baa3cda9d0f266be9c1714eb84/docs/products/models/hd-1910-c001) | 检查厂商 STEP、尺寸图和规格页。仅作尺寸比对，未确认再分发许可。 |

### 舵机安装基准

以[飞特 HD 尺寸图](https://ftservo.github.io/ftservo-wiki/products/models/hd-1910-c001/main/)为准。`make servo-check ARGS=--fetch` 可复核 STEP 的 24 个孔位，打印 [A4 核对页并录入实测值](servo.md)。STEP 内部型号为 HL，保留为装配对照，暂不作为加工和电气依据。摘要质量 22.5±2 g、详表 21±2 g，按实际安装状态称重。

| 核对项 | 原版基准（mm） | 左踝草模与待核项（mm） |
|---|---|---|
| 整机 / 轴线 | 装配 STEP 包络 98.6 × 177.8 × 326.563。URDF 零位髋距 72，髋至膝约 62.20，膝至踝约 61.73 | 按父子链累乘，左踝两轴交点相对躯干约 (15.5, 36, −144.613)。以此为草模原点，俯仰绕 +Y，侧倾绕随动 +X。 |
| 舵机与端面 | 独立 XL330 STEP 为 20 × 34 × 26，装配内左踝俯仰总成横向占 29 | 飞特壳体 20 × 34 × 23，双盘外端 29。STEP 含中心螺钉总宽 30.2。盘面 z 为 −22.5 和 +6.5，中心螺钉额外凸出约 0.4 / 0.8，须分别留孔。 |
| 双机块与隔片 | 原 STEP 局部包络 27 × 52 × 36、19.6 × 4.7 × 3.6 | 新双机桥连接两壳顶端，侧倾电机中心沿 −X 偏 31.5。原隔片改由夹耳定位。出线净长暂设 9。须量插拔、线夹和最小弯曲半径。 |
| 小腿与紧固 | 原左胫 STEP 局部包络 41 × 38.5 × 50.713 | 仅做下段叉板。轴心距近端 9.5，壳孔矩形 30 × 16，盘 Ø16、8 孔 PCD12。叉板厚 2.4，过孔 Ø2.2，中心避空 Ø6.2，四个斜向螺钉头和夹耳沉头均为占位。 |
| 足部 | 足件 STEP 局部包络 45 × 90 × 32，零位足底帧 (19, 36, −167.613) | 保留 90 × 45 的名义脚底，轴至底面 23。悬空后桥支撑后侧叉板。实测盘厚、轴向游隙、鞋底厚度和受力变形后复核。 |

## 整机正运动学与装机审查

先完成 `make setup`，再运行下面的命令。首次获取锁定的 URDF、C1 PCB、生产 BOM 与 POS。已有缓存时去掉 `--fetch`。

```sh
make fit-review ARGS=--fetch
open runs/fit/index.html
make mount
open runs/mount/index.html
```

[审查程序](../hardware/fit_review.py)在零位、浅蹲和联合偏转三种静态姿态，独立累乘 URDF 变换并对照 `mb.sim.load_model(False)`。直接设置仿真关节位置仅用于正运动学。检查 19 条轴线和双足位置与朝向。新旧轴心可沿轴向错开，比较时投影回原 URDF 锚点所在截面，轴向差单列在 `cad_center_to_urdf_along_axis_mm`。模拟 IMU 核对 C1 U11 占位中心，假定输出已转换到躯干坐标，原 URDF 安装点仅供对照。真实外参未知。详见 `runs/fit/summary.json` 的角度、包络和误差。数值一致性阈值为位置 0.01 mm、方向差范数 5×10⁻⁵，不能据此推断实物精度。

- **单腿与镜像**　零位左足底为 (19, 36, −167.613)，髋俯仰 −0.19、膝 0.38、踝俯仰 −0.19 rad 时为 (19.203, 36, −162.941)。左右两侧按 Y 反射，侧倾及偏航反号。髋俯仰、膝和踝俯仰的原始锚点沿各自轴线错开 29 mm，故比较轴线的垂直距离。三姿态最大位置偏差小于 0.00066 mm，最大镜像偏差小于 0.00045 mm。零位足内缘间距约 27 mm。仍需实测鞋底与膝踝在联动极限下的净空。
- **板框**　[Radxa ZERO 3W 机械图](https://dl.radxa.com/zero3/docs/hw/3w/radxa_zero_3w_product_brief_Revision_1.8.pdf#page=6)为 65 × 30，四孔 Ø2.8。C1 厚 1，Edge.Cuts 为 65 × 30.9，J4 四个安装孔为 58 × 23、Ø2.7。U11 中心相对板框中心为 (−9.005, −2.045)，按 KiCad 的右、下方向计。背板以四孔中心为原点，U11 在该坐标下为 (−9, −2.5)。竖放图仅用于排查旧胸腔的尺寸限制。
- **肩、髋与颈部**　按原网格正投影，肩内侧横向相距 49，髋顶到颈下缘为 74。假设固定外端，让飞特 30.2 总宽相对原无盘 26 的增量全向内侧延伸，窗口缩至 40.6 × 65.6。板叠竖放宽高总余量分别为 9.7、0.6，横放宽度差 24.4。优先量颈底和髋顶之间的真实深度截面，核对前后错层可否避让，保留 TF、USB、线束、散热及装拆空间。
- **电池与胸腔**　原电池最前端至胸件最前外表面相差约 43。该值包含壳壁和内部机构，无法直接当作可用板叠厚度。先量电池包及保护板、支柱、连接器和折弯包络，再确定前后位置和质心。投影不判定实体干涉，`envelope.fit` 保持 `BLOCKED`。

**当前改型**　[前胸竖装](cad-torso.md)使用原四个安装柱，ZERO 3W 与 C1 的板间净距暂定 10 mm。仅在断电状态下试配短弯线和电池。旧[后置方案](mount.md)及 `make mount` 的数字仅属于旧包络检查。

`make fit-review` 默认逐项比对 C1 生产资料、[网络与尺寸检查](../hardware/hat_review.py)和旧筛查背板。POS 以辅助原点和焊盘排中心定位，JST 封装原点为 1 脚。报告的 `pollen_c1.nets` 列出已核对的焊盘，`sockets` 给出四个插座包络。仅需历史对比时用 `make fit-review ARGS="--fetch --compare-joy"`，结果另存于同一报告的 `joy_comparison`，不切换板型。

## 试制前准备

1. 先备 Radxa ZERO 3W 1 GB、64 GB 耐久 TF 卡、确认 U11 实贴的 Pollen C1 各一，核对 10 mm 净距下排针和排母的有效插合、JST EH 3P 至飞特的转接线，另备同批 HD-1910-C001 两颗、配套主从盘与原线、限流电源、独立急停、夹具、卡尺、秤、万用表。电流探头、示波器、测温及逻辑分析仪用于带载前核查。先暂缓电池选型和剩余舵机采购。
2. 每个样本单独复制 [空测量记录](../hardware/measurements.template.json) 至 `local/`，保留批次、照片、仪表、固件和复核人。独立记录正反面螺纹、有效深度、紧固件叠厚、从动轴承配合与预紧。夹耳沉头凸高和内侧工具可达性需先确认。实测后按孔规、双机桥、小腿下叉、脚底及后桥各一件的顺序试制，保存打印参数及版本。
3. 先断电预插线，再装双机块与从动支承。以小腿和足底两个基准面定位零位，检查轴线同心、回差、线束拉扯与对角极限位置。实测机械止挡单独保留余量。右腿重新核查镜像后左右限位和出线。
4. 再处理单腿髋架、骨盆与配重。板叠固定在胸腔中线，留 TF 抽取、USB 插拔、天线、散热与电池快拆空间。记录 IMU 外参及各件质量、质心、惯量，更新模型后再设计肩臂和头。

## 接线核查表

依据[锁定的 C1 PCB](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9)及[逐板核验流程](hat.md)。**板上焊盘编号不代表插头正视方向。拿到复刻板先逐芯导通，禁止按 JoyandAI 或 D1 接线。**

| 部位 | 核查依据与停止条件 |
|---|---|
| 排针与逻辑供电 | [Radxa 官方接口](https://docs.radxa.com/zero/zero3/hardware-design/hardware-interface)注明 USB-C 1 仅 5 V，建议至少 2 A。物理 2/4 为 5 V，6 为 GND，GPIO 为 3.3 V。确认 Pin 1 方向，禁止 2S 直入或未隔离双路 5 V 并联。 |
| IMU | U11 的 SDA/SCL 经 IO_02/03 至 J4 的 3/5。R14 和 R15 的选址对应 0x19、0x68。I²C3 M0 为候选，先查引脚复用及 USB-C 控制器冲突，再读两颗芯片 ID。 |
| 串口 | 物理 8/10 是 UART2_M0 TX/RX，同时为默认调试口。查 U-Boot、console、getty 和其他总线进程，冷启动抓波形验证无杂讯。需匹配的半双工收发与换向，禁止将 TX/RX 直接短接到 DATA。 |
| 插头 | C1 J14 和 J13 为同一 TTL 总线，板端 JST EH 2.50 mm 的 1/2/3 为 GND、+BATT、DATA。飞特 HD A/0 §6-7 对应编号为 Signal、Vcc、GND。按实物两端插接面和功能核线，禁止按编号直通。J3/J11 是四针 RS485。 |
| 控制支路 | U9 AP63205 输入与四个电机口的 2 脚共用 +BATT。R33 与 TH1 位于 TTL 数据通路。检查 R33 是否漏贴，另设动力过流保护。候选分叉线由独立保护的逻辑支路向 J14 的 +BATT 供电。J14 到动力分线板仅规划信号和共地，禁止跨接急停后的动力正极。核实板端额定值、导线回流与防回灌后再带载。 |
| 动力 | 依据[厂商接线说明](https://ftservo.github.io/ftservo-wiki/getting-started/wiring/)，先用受保护限流台架。主保护后分逻辑稳压支路与独立急停、硬件看门狗控制的动力支路。左右腿、上肢分支各自保护，信号共地，避免动力正极经级联线或 HAT 回灌。 |

**停电检查**　拔除全部电源并确认无残压。查正负极、对地短路、降压输入与输出、急停隔离、各分支正极及数据线寄生供电路径。HAT 取电和动力未能可靠隔离时暂停。不得让整机动力电流经过 HAT 小插座。

**逐级放行，均未实测**　先只给逻辑供电做 10 次冷启动，验证 IMU 身份、60 秒静态、六面与斜面。固定夹具后按单颗、左踝 2 轴、单腿 6 轴、双腿 12 轴加配重、整机 19 轴推进。左踝须 100 次小幅往复，双腿有支撑浅蹲 5 次。每一级复测复位、急停、独立看门狗与断电防回灌。记录主控 5 V 最低值、最远端压降、制动回升、脉冲电流及持续时间、接头温升和总线错误。额定选型依据实测波形、接头限值与保护曲线，不能按舵机电流简单求和。发现意外上力、温升异常、过压、掉电或保护失效即停，复核前不升级。
