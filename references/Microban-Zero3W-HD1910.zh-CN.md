# Microban 飞特版复刻技术方案

**Radxa ZERO 3W 1 GB 带排针 · 板载六轴 IMU · 19 × HD-1910-C001**  
2026-12-26　｜　首台工程样机　｜　机械、电子、控制与强化学习

**阅读顺序**　采购前看第 3、4 节和第 11 节。设计结构和线束看第 5、6 节。写板端程序前用第 7 节对照关节表，第 8 节规定接口。第 9、10 节用于训练和验收。

## 01　先做哪些决定

**建议保留 Microban 的比例、运动链和关节命名，以 MOZI 的飞特执行器模型、标定流程和测试方法补足原项目。** 首版目标为约 30 cm、双腿各 6 轴、双臂各 3 轴、头 1 轴。能自主站稳，受控下蹲、前进、停步和原地双向转弯。板上离线运行步态，电脑只做配置、遥控和诊断。视觉、语音、起身和模仿动作分阶段加入。

| 决策 | 样机方案 | 改变选型的条件 |
|---|---|---|
| 带 IMU 的 HAT | 买成品先核对 **JoyandAI Zero Robot HAT v1.6**。希望按开源资料打板时选 **Pollen RPI Robot HAT C1，BMI088** | 成品拿不到 IMU 型号、原始数据读取方法或供电定义，就直接按 C1 打样。已有 D1 可用另一套驱动 |
| 板卡位置 | ZERO 和 HAT 通过 40 针叠装，四角刚性固定在胸腔中线或骨盆上方，随躯干运动 | 头能旋转，不能把主 IMU 固定在头上。过高、偏心或板架共振时先改位置 |
| 舵机通信 | 1 条 1 Mbps 半双工 TTL 总线，19 个唯一 ID。IMU 走板上 I²C | 满载往返不稳定时，先修供电、线束和调度，再独立分总线或加 MCU |
| 机械 | 以 Rhoban `main` 的 STEP 和 URDF 为基准，重做舵机接口、肩髋支承、躯干和电池仓 | 若轴距确实保不住，就先更新几何、惯量、逆运动学及训练模型 |
| 供电 | 先限流台架，后用带保护的 2S 成品包和匹配外充。逻辑与动力分支独立保护 | 实测包电流、最远端电压、反冲、接头温升后才定额定值。保留可独立切断动力的硬件 |
| 步态 | Microban 速度任务为主，先验证 MOZI HD1910M 与飞特 M6 两套模型，选误差较小者 | 实机回放误差大就重新辨识。用改造后整机参数训练新策略，确认兼容才尝试微调 |

**采购顺序**　空桌起步先备带排针主控、TF 卡、1 块确认有 IMU 的 HAT、2 颗同批舵机、对应舵盘与线束、限流电源和试验夹具。先完成 IMU 读取和双轴踝。再扩为单腿 6 颗、双腿 12 颗、整机 19 颗。已有同型号备用件时优先试用。若还在使用 MicroDuck，保留其系统卡和原舵机标定。

**证据边界**　以下区分项目公开事实、根据原始数据计算的结果和本方案提出的试验目标。没有找到这一整套组合跑通 Microban 行走的直接记录。本方案尚未进行改件 CAD 干涉仿真、实板测量、训练或实机试走。配套工具只检查离线数据。

## 02　从各项目取什么

| 公开资料 | 已核对的能力 | 本项目的取舍 |
|---|---|---|
| [Rhoban/microban](https://github.com/Rhoban/microban) 的 [BOM](https://github.com/Rhoban/microban/blob/main/docs/bom.md)、[装配](https://github.com/Rhoban/microban/blob/main/docs/assembly.md)、[控制](https://github.com/Rhoban/microban/blob/main/docs/usage.md) | Pi Zero 2 W、Pollen HAT、19 × XL330-M288-T、双 18650。50 Hz 调度、键盘和手柄、下蹲 IK、转头、ONNX 行走 | 取机械、命名和动作语义。替换舵机与 IMU 后端、增益、保护、板级启动和网络模型 |
| [dev_v2](https://github.com/Rhoban/microban/tree/dev_v2) · [模型](https://github.com/Rhoban/microban_model) · [仿真器](https://github.com/Rhoban/microban_sim) | 调研时开发分支短提交号 `2bf03de`，含网页面板、遥测和模拟器接口。v2 walking 模型 769.8 g，仍为 XL330。作者在 [讨论 #18](https://github.com/Rhoban/microban/discussions/18) 介绍的 Radxa 原型由外部供电 | 可参考设备发现、启动默认卸力和遥测。ROCK 3C 相关代码不能证明 ZERO 3W 镜像、支架和电池仓已适配。首版只维护一套改造后几何 |
| [Rhoban/mjlab_microban](https://github.com/Rhoban/mjlab_microban) · [BAM](https://github.com/Rhoban/bam) | 官方有速度跟踪任务、预训练检查点和 ONNX 导出，原机有实机迁移记录 | 用原版做对照，派生 HD1910 任务。BAM 用于模拟执行器响应，实机发送位置目标 |
| [智伴熊猫 MOZI](https://zhibanpanda.com/mozi) · [项目物料](https://projecthub.arduino.cc/zhibanpandarobot/mozi-desktop-embodied-ai-humanoid-robot-6d015c) | 19 × HD-1910-C001，Arduino UNO Q、扩展板、QMI8658，Linux + STM32。19 个 16×4.0 舵盘、10 个 16×22×4 轴承 | 最贴近的同舵机人形参考。优先复用验证思路、执行器模型和工装设计；轴承和螺丝按改造后的 Microban 图纸统计 |
| [OpenMicroDuck](https://github.com/JoyandAI/OpenMicroDuck) · [fanhao375](https://github.com/fanhao375/microduck-replica) · [kissqy](https://github.com/kissqy/Microduck-kissqy) | ZERO 3W 和飞特的相关电路、机械、控制经验，公开鸭子实例采用 15 个舵机 | 取 HAT、UART、连接器和机构对照。鸭子模型、15 轴检查、躯干 ID 200 与头部坐标变换均不沿用 |

**为什么从 Microban 主分支开始。** 目标是保留 Microban 本体。主分支的打印件、带电池装配和关节数据构成同一基线。`main` 的 [Makefile](https://github.com/Rhoban/microban/blob/main/Makefile) 调用 `src/sim/sim_main.py`，`dev_v2` 使用独立模拟器和另一套动作接口。若改用 v2，则从同一版重建机械、运动学、策略和模拟器，不混拼两个版本的中立位。主仓 [讨论 #11](https://github.com/Rhoban/microban/discussions/11) 有人提出用 HD-1910-C001，[#14](https://github.com/Rhoban/microban/discussions/14) 展示的是放大 1.5 倍、使用 12 V STS3215 的改型。

### MOZI 三个仓库的具体用法

1. [mozi_hardware](https://github.com/ZhibanpandaRobot/mozi_hardware) 有打印件和装配手册。[打印指南](https://github.com/ZhibanpandaRobot/mozi_hardware/blob/main/model/打印指南.md) 指向标零工装 `MOZI_99_01`、躯干后壳、轴承安装和两套 3MF。参考舵盘、支承、工装定位面，按 Microban 各轴重新建模。其 V3.0 是 UNO Q 配套转接板的装配资料，不能当成 40 针 HAT。没在所核查的根目录清单中确认可直接投板的 ZERO 3W PCB。
2. [mozi_runtime 架构](https://github.com/ZhibanpandaRobot/mozi_runtime/blob/main/docs/en/architecture.md) 把网页与 50 Hz 控制分开，STM32 负责传感器和舵机。借用离线首帧重放、时延跟踪、故障锁定和标定流程。保留 ZERO 的 Linux 直接读写方案。UNO Q 的 Linux↔MCU 内部 2 Mbps 和外部舵机 1 Mbps 是两段不同的通信。
3. [mozi_rl](https://github.com/ZhibanpandaRobot/mozi_rl) 有 [执行器参数](https://github.com/ZhibanpandaRobot/mozi_rl/blob/main/bam/hd1910M.json)、[控制律适配](https://github.com/ZhibanpandaRobot/mozi_rl/blob/main/rl/core/bam_hd1910m.py)、[行走 PPO 和验收](https://github.com/ZhibanpandaRobot/mozi_rl/blob/main/docs/zh/tasks/行走.md)。其 [V1.1 仿真模型](https://github.com/ZhibanpandaRobot/mozi_rl/blob/main/model/README.md) 为 1.111 kg，关节原点、躯干质量、脚底、控制时序均有差异。行走策略使用 18 轴，SuperMimic 全身动作另有 19 轴定义。切勿将两套策略混用。

## 03　带 IMU 的 HAT 怎么选

| HAT | 可核实的板载能力 | 装机前要解决的问题 | 适用场景 |
|---|---|---|---|
| **JoyandAI Zero Robot HAT v1.6** | [物料页](https://www.makerobots.cn/tutorial/openmicroduck/v2.0/bring-up/bom) 明列带排针 ZERO 3W 1/2 GB、2×20、板载 IMU、飞特 AMP2.0-3P。[接线页](https://www.makerobots.cn/tutorial/openmicroduck/v2.0/bring-up/assembly) 标注 J3、J11 接 HD1910 | [原应用](https://github.com/JoyandAI/OpenMicroDuck/blob/main/docs/README.md) 的头部 IMU 不进平衡环，身体另用 ID 200。需确认本批 HAT 实焊芯片、I²C 路由、驱动和数据质量 | 有实物证据就优先买一块试验，省掉转接线。项目清单参考 ¥228，未核实在售批次 |
| **Pollen RPI Robot HAT C1** | [锁定的生产文件](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production) · [元件对照](https://www.hardlabs.io/boards/pollen-robotics--elec-rpi-robot-hat) · [社区核对](https://github.com/fanhao375/microduck-replica/blob/master/docs/hardware-teardown.en.md)。U11 为 BMI088，可参考原 Microban 的同型号驱动 | 取得同提交 Gerber、BOM、坐标和原理图，检查 IMU 实贴、跳线、R33 和排母朝向。J13/J14 为 TTL 3P，需 EH2.5 转 AMP2.0。J3/J11 是另一种四针接口 | 希望自己打板、优先保证可追溯时选它。主控与 HAT 两板叠装 |
| **Pollen D1** | [官方变更记录](https://github.com/pollen-robotics/elec_RPI_Robot_HAT) 标注 LSM6DSV16XTR，可用芯片融合 | 要换驱动。先复核 [U12 焊盘工艺](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/issues/7) 和 [C8/C9、FB1、C19 物料差异](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/issues/9)，按当前生产文件和板厂工艺确认 | 已持有实板，或愿意维护 ST 驱动和处理打板审查 |
| kissqy 自制 HAT | [HAT 与独立躯干 IMU 分列](https://github.com/kissqy/Microduck-kissqy/blob/main/hardware/README.md)，[装机说明](https://kissqy.github.io/Microduck-kissqy/build/shopping.html) 另列带头部 IMU 的鸭脸板 | 所查 HAT 本身未集成平衡用 IMU。FT6 和鸭脸都另占一块板 | 只作已有舵机台架参考，不列入本机装机清单 |

**发给成品板供应方的确认内容**

> 想在 Radxa ZERO 3W 1GB 带排针版上使用 Zero Robot HAT v1.6，整块板固定在双足机器人胸腔，不装外部姿态模块。请确认这个批次是否实际焊接六轴 IMU，芯片完整型号、I²C 引脚与地址、能否从 Linux 直接读三轴角速度和加速度，是否有设备树和读取示例。还需要 J3/J11 的针脚视图、半双工换向方式、两口是否共线、2S 输入位置与允许电压、5V 输出额定电流，以及能否从外部独立给舵机配电。请提供本版本照片或原理图。

**首板验收**　先看芯片丝印和原理图，再断电查导通。只给逻辑部分上电，检查主控可启动和 IMU 身份。连续记录 60 秒，转动整个叠板做三轴检查。再接一颗舵机测试同时采样。若成品只有外接插座、无法提供原始角速度、姿态时延异常或主控反复掉电，先隔离问题，必要时换 C1。采购时不把配套 `imu_to_servo` 上的 LSM6DSV16X 误认为 v1.6 主板芯片。

## 04　采购、试制与费用

下表均按从零采购估算，人民币，价格来自项目清单快照，非实时报价。按 [JoyandAI](https://github.com/JoyandAI/OpenMicroDuck) ¥118/颗、[kissqy](https://kissqy.github.io/Microduck-kissqy/build/shopping.html) ¥123/颗计算。ZERO 3W 1 GB 带排针 ¥359、32 GB 卡 ¥39.90，成品 HAT ¥228。Pollen 打样改按实际含贴片、运费和起订量的报价替换 HAT 一行。

| 核心件进度 | 累计舵机数 | 仅舵机 | 含 ZERO、TF 和一块成品 HAT |
|---|---:|---:|---:|
| 双轴踝 | 2 | ¥236–246 | ¥863–873 |
| 单腿 | 6 | ¥708–738 | ¥1,335–1,365 |
| 双腿 | 12 | ¥1,416–1,476 | ¥2,043–2,103 |
| 全身 | 19 | ¥2,242–2,337 | **¥2,869–2,964** |

各阶段是累计数。已有主控和 TF 时扣 ¥398.90。若手头正好有 15 颗可用同批舵机，补 4 颗为 ¥472–492，拆用前备份全部 ID、偏移和参数。如果买到不同固件，先验证兼容性和响应一致性。

| 物料 | 数量或选择依据 | 规格与注意事项 |
|---|---|---|
| 舵盘、配件 | 19 个主动连接位置，背面逐轴统计，另备 1–2 套 | 先确认包装内含件、金属盘厚度和从动支撑。若需另购 19 个，按 ¥3.50/个约 ¥66.50 |
| 结构 | 1 套，优先试印踝、髋和胸腔样片 | PLA 试装，软质防滑底可选 TPU 或薄胶。可拆卸小腿线夹、散热孔、保护罩、IMU 基准面 |
| 连接件 | M2、M2.5、适配支柱、垫片、从动端支承 | 按每个孔的有效深度和设计层叠核算。先购少量试孔，勿整套套用 XL330 自攻螺钉或 MOZI 轴承数 |
| 控制与总线 | 带排针 ZERO 3W、带 IMU HAT 各 1；调试器可选 1 | 无 eMMC 用 32/64 GB 高耐久 TF。可备飞特兼容 TTL 调试板与匹配转接线，调试器和 HAT 分时独占 |
| 线束 | 19 个舵机连接位置、逻辑供电引线、各支路入口和备线 | 先按活动范围量线，再配不同长度 AMP2.0 三针。C1 加 EH 转接。连接器同为三针也需按两端针脚定义订做 |
| 配电 | 主开关、主保护、急停、分支保护、总电流测量、配电板或线束各 1 套 | 线规、铜厚、接头和开关按实测及厂家直流额定选。电池与逻辑电源分离验证，预留测试点 |
| 动力 | 1 个成品 2S 保护电池包和配套平衡充电方案 | 满电不超过 8.4 V，核准持续与脉冲放电、保护曲线、重量、尺寸及支路电压。研发期优先台架外供 |
| 台架 | 防摔吊架、软垫、带限流保护的稳压电源、万用表、电子秤、卡尺 | 推荐示波器、合适量程的电流探头或分流计、逻辑分析仪、测温工具。桌面固定，测试关节保持净空 |

**整机规划值**　额外预留电池与外充 ¥100–220，配电、保护及线束 ¥100–260，打印耗材与紧固件 ¥100–250。这三项是预算假设，尚未询价。合并核心件和可能另购的舵盘约 **¥3,170–3,760**，不含台架仪器、额外 PCB 迭代、备舵机、运费、训练和人工。作为量级参照，[MOZI 官网](https://zhibanpanda.com/mozi) 列电子套件 ¥3,500，结构件另行打印。选择本方案的收益是使用指定主控和保留 Microban 构型，成本未必低于套件。

## 05　机械改造和模型基准

### 5.1 锁定旋转轴，再调整外壳

[原版 URDF](https://github.com/Rhoban/microban/blob/main/src/model/urdf/robot.urdf) 与 [打印清单](https://github.com/Rhoban/microban/blob/main/docs/printing.md) 是本节基准。工具包 `reference-geometry.json` 记录 19 个转动关节的父子关系、局部原点、姿态、轴向、原版角域和 24 个连杆质量条目。局部原点不能直接相减求全局坐标，必须沿父子链累乘变换。

| 基准项目 | 由原始数据得到的值 | 改造时如何使用 |
|---|---:|---|
| 主仓模型总质量 | 818.91 g | 24 个质量项求和，含近零虚拟帧。分别称重后替换各连杆 |
| 左右髋 yaw 轴横向间距 | 72 mm | 腿根原点 y 为 ±36 mm，先维持髋宽 |
| 肩 pitch 原点间距 | 101 mm | y 为 ±50.5 mm，z 为 81 mm，检查摆臂与电池仓 |
| 髋 pitch 至膝原点距离 | 62.20 mm | 局部偏移长度 √(5²+62²) |
| 膝至踝 pitch 原点距离 | 61.73 mm | 局部偏移长度 √(8²+61.2131²) |
| IMU 原点 | (14.83, −2, 67.5) mm | 原机相对躯干的位置。改用新实装位置和安装方向，重测旋转矩阵 |

[XL330-M288-T](https://emanual.robotis.com/docs/en/dxl/x/xl330-m288/) 标称 18 g、20 × 34 × 26 mm。[HD-1910-C001 A/0 规格书](https://wiki.xgorobot.com/uploads/downloads/hardware/actuators/HD-1910-C001_Datasheet_v2026.09.07.pdf) 标称 21±2 g，壳体 34 × 20 × 23 mm，双盘外侧约 29 mm，轴心距近端 9.5 mm，壳孔距 30 × 16 mm，舵盘外径 16 mm、分度圆 12 mm、8 孔，25T，中心螺钉 M2.5×6。区分壳体、双盘、螺钉突出和另购金属盘。以 [飞特 STEP 与尺寸图](https://ftservo.github.io/ftservo-wiki/products/models/hd-1910-c001/main/) 和实际批次做最终配合。

只换舵机的名义质量增加 19 × (21−18) = 57 g，粗算约 876 g。该估算没计入主控、线、支架、轴承、金属盘和电池变化。原机构中电机壳可能装在近端或远端，按装配实体归属分配质量，不把增量全塞到胸腔。与 MOZI 的 1.111 kg 训练模型相差约 235 g，且分布未知。

### 5.2 打印和装配顺序

1. 从 [Microban CAD](https://github.com/Rhoban/microban/tree/main/cad) 建立原装配副本，保存零位下各关节轴线及足底坐标。导入飞特单盘/双盘子装配。可参考 [fanhao375 双舵机对照 CAD](https://github.com/fanhao375/microduck-replica-cad)，原 XL330 舵盘凹入、飞特凸出，需重做接触面。
2. **左踝先行**。只做 `ankle_dbl_block`、`spacer`、`foot`、`tibia_left` 下端。先试印局部孔规与叉架。双机块预插线，检查从动轴同心度、舵盘贴合、紧固后空载阻力、螺钉和线头包络。俯仰与侧倾要联合扫角，单轴无碰撞仍可能在对角位夹线。
3. **整条腿**。修改 `hip_dbl_block_left`、`hip`、`femur_left`、`pelvis` 和小腿全件。记录轴线相对偏移，检查屈膝、摆腿、脚尖和髋根互撞。左右件有独立走线，右侧重新检查。原仓 PLA、0.12 mm 层高、15% 填充可作试印起点，按受力方向调整壁厚和摆放。
4. **肩、臂和头**。核对 `arm_bearing_support`、`shoulder`、`humerus`、`radius`、`head` 的双侧支撑。原 `idle_horn`、`idle_cap` 及肩部 POM/钢垫片按实际受力判断保留或重做。借鉴 MOZI 标零工装，制作能同时定位关节两侧刚体的夹具。手臂下垂不必然是模型零位。
5. **胸腔和电池**。重做 `chest`、`trunk_top`、`board_spacer`。以实板及 STEP 定位支柱，按 [C1 尺寸核对](https://github.com/fanhao375/microduck-replica/blob/master/BOM.md) 可先预留 65 × 30.9 mm 的板框，再加连接器、排针、散热与装拆空间。留出 TF 取卡、USB 插拔、天线净空、硬急停和电池快拆。重件靠躯干中线，避免松动电池推着 IMU 振动。
6. **验证模型**。记录装机状态下每个模块的质量、局部质心、惯量、机械止挡、脚底尺寸和摩擦。用同一份数据生成 URDF 与 MJCF，检查左右足端正运动学、站姿、自碰撞和落地接触。建议先验收足端重复定位误差 ≤2 mm、模型与实物总质量差 ≤3%，均为工程目标。

**为什么优先控制重心。** 按 0.90 kg 等效负载、水平偏心 30 mm 粗算，静力矩约 0.265 N·m；偏心增至 45 mm 时约 0.397 N·m，已超过规格书 7.4 V 额定扭矩约 0.363 N·m。实际各关节要结合地面反力、杠杆臂和惯性重新计算。先降低重心偏移与深蹲幅度，再评估增益。不能拿 1.47 N·m 堵转值做持续承载预算。

## 06　配电与总线

### 6.1 接线拓扑

推荐的功能结构如下。图中开关和分组表示设计要求，实际插座、隔离点、导线截面和额定值须依据所选 HAT 原理图定版。

```mermaid
flowchart TB
    B["2S 电池或受保护台架电源"] --> F["主保护与总开关"]
    F --> L["逻辑支路保护"]
    F --> E["动力急停与硬件看门狗"]
    L --> H["带 IMU 的 HAT"]
    H -->|"稳定 5 V"| R["ZERO 3W"]
    R -->|"UART 与 I²C"| H
    E --> D["动力配电与电流测量"]
    D --> A["左腿 6 轴"]
    D --> C["右腿 6 轴"]
    D --> U["双臂和头 7 轴"]
    H -.->|"半双工 DATA"| T["共用信号线"]
    T -.-> A
    T -.-> C
    T -.-> U
```

- **逻辑支路**。Pollen HAT 从电机连接器取电并给主控降压，JoyandAI 需核对本版输入点。若接插件把动力正极与 HAT 输入连通，在分线处专门隔开两路正极，仅传 DATA 与参考地，HAT 单独从急停前的受保护支路供电。确认无任何旁路能重新给已断电舵机供电。若无法隔开，先改电源线束与接口设计。应急断开后还要检查信号线寄生供电，必要时关断缓冲器。
- **ZERO 供电**。[Radxa 官方](https://docs.radxa.com/zero/zero3/hardware-design/hardware-interface) 规定 USB-C 1 为 5 V 输入，建议至少 2 A。不能把 2S 电压送入 5 V 排针，也不把 USB-C 与 HAT 5 V 未隔离并联。若板上使用 [AP63205](https://www.diodes.com/part/view/AP63205)，其 2 A 芯片等级不保证整板热条件下的持续能力，带外设、Wi-Fi 和 CPU 压测后定。
- **动力支路**。优先左右腿各一组，上肢可细分为两臂与头，每组独立保护，必要时腿根及腿中段分段供电。电流不应由一只小插头或 HAT 铜箔承担。分组正极不经级联线相互跨接，电源负极按低阻路径汇回，信号共地。布线尽量短，避免长星形数据支线；波形不好时缩短支线或换独立收发器。
- **断电原则**。上电默认动力禁止，主控就绪后人工授权。掉线、控制进程卡死或主控重启时，独立看门狗应让动力使能失效。仅停止发包可能让舵机保持旧目标。失扭会摔倒，台架必须承重。硬急停切动力，逻辑保留记录；再正常停机。插拔前切断所有电源。首版用成品带保护电池包和匹配外充，不自行改焊电芯。

### 6.2 电流估算与供电验收

按 A/0 规格书 7.4 V 档，单颗额定 0.90 A、堵转 2 A，空载 113 rpm；6 V 档分别为 0.69 A、1.6 A、92 rpm。额定与堵转均为规格工作点，并非步态平均值。以下仅为 7.4 V 算术和，不含 ZERO，不能用来直接定保险、宣称续航或当作 8.4 V 峰值上限。

| 组合 | 额定点算术和 | 堵转点算术和 |
|---|---:|---:|
| 双轴踝 2 | 1.8 A | 4 A |
| 单腿 6 | 5.4 A | 12 A |
| 双臂和头 7 | 6.3 A | 14 A |
| 两腿 12 | 10.8 A | 24 A |
| 全机 19 | 17.1 A | 38 A |

1. **先做无动力检查**。断电查极性、对地电阻、急停隔离和各分支正极，按板方允许的电压限流上电，空载先检查 5 V。电机未接时反复冷启动，确认没有串口启动杂讯进入舵机。
2. **分阶段采样**。从 1、2、6、12 到 19 颗。记录电池端电流和电压、5 V、最远脚踝端电压、舵机温度、插头与降压芯片温升。对照静止、慢屈伸、起停、单腿承重和转向；不人为制造全机堵转。高频瞬态要用示波器和合适的电流探头，50 Hz 遥测看不到所有峰值。
3. **用结果选件**。按实测持续电流、脉冲宽度、最坏同时起动和保护动作时间，核对电池、BMS、总开关、线材及端子最弱环节。保险按保护对象和时间电流曲线选，额定不足先分段。满电 8.4 V 已达舵机上限，测制动回升；有超调就停止并重做吸收或稳压方案。禁止 3S 直供。续航按可用 Wh ÷ 实测平均输入 W 计算。
4. **合格标准**。全程无主控复位、无保护误跳、无接头异常升温和超规格电压。验证急停后各动力分支失电、逻辑仍记录、复位不会自动使能。电池供电必须重复台架测试。参见 [飞特供电与接线](https://ftservo.github.io/ftservo-wiki/getting-started/wiring/)。

### 6.3 接口和总线时间预算

| 信号 | 建议核对点 | 注意事项 |
|---|---|---|
| 物理 8 / 10 | UART2_M0 TX / RX，常见 `/dev/ttyS2` | 由 HAT 做电平适配与自动换向，不直接把 TX、RX 接到舵机单线。先排查 U-Boot、内核 console、调试串口和 serial-getty |
| 物理 3 / 5 | Pollen 早期板参考 I²C3_M0 SDA / SCL，400 kHz | [Pollen 设备树](https://github.com/pollen-robotics/microduck/blob/main/deploy/audio/i2c3-pihat.dts) 将控制器从 M1 切到 M0，影响 FUSB302。按实机内核适配，禁止整份照刷。JoyandAI 以其板方定义为准 |
| 物理 2 / 4 / 6 | 5 V / 5 V / 地 | 排针方向按 Pin 1 标记，信号 3.3 V。杜绝错一排和反向叠插 |
| 舵机端 AMP2.0-3P | 本批图纸为 1 TTL、2 VCC、3 GND | 黑色同色线须按插头视角做逐芯导通。Pollen TTL 的 1、3 号定义和飞特可能相反，接线只按功能名匹配 |
| 备选第二路 | 物理 18 TX / 16 RX 的 UART4_M1，或 32 TX / 33 RX 的 UART5_M1 | 核实 HAT 与系统引脚占用，增加独立三态半双工收发器。两路数据不能并接。先将双腿与上身分开，保留 50 Hz 对齐的状态快照 |

启动时在舵机动力断开下执行以下只读检查。板上按需安装 `i2c-tools`、`psmisc`，设备号由实际映射确定。

```bash
uname -m
tr -d '\0' < /proc/device-tree/model
cat /proc/cmdline
free -m
ls -l /dev/ttyS* /dev/i2c-*
i2cdetect -l
systemctl status serial-getty@ttyS2.service --no-pager
fuser -v /dev/ttyS2
```

UART2 是系统默认调试口。只有确认走该口后才处理相应的启动项、设备树和登录服务，先备份 TF 和可用的恢复渠道。`getty` 停止也不证明引导阶段没有输出，参考 [Radxa 官方说明](https://docs.radxa.com/zero/zero3/hardware-design/hardware-interface) 用逻辑分析仪验冷启动。原鸭镜像若还有 `robotd` 或标定程序占用总线，禁止同时运行。

**线时计算**　按 [FT-SCS 帧定义](https://wiki.xgorobot.com/uploads/downloads/hardware/actuators/SCS_Serial_Bus_Servo_Protocol_v2026.12.02_zh.pdf)，1 Mbps、8N1、一次读 19 个设备，每机从 56 读 15 B，按每机从 41 写 7 B 估算。仅舵机参与，板载 IMU 不占舵机 ID。

| 步骤 | 字节 | 理想线时 |
|---|---:|---:|
| Sync Read 请求 | 8 + 19 = 27 | 0.27 ms |
| 19 个反馈包 | 19 × (6 + 15) = 399 | 3.99 ms |
| Sync Write | 8 + 19 × (1 + 7) = 160 | 1.60 ms |
| 合计 | 586 | **5.86 ms** |

20 ms 周期理论剩余 14.14 ms，还要覆盖收发切换、应答间隔、I²C、帧解析、推理、调度和保护。先单设备读，再多设备同步读，确认固件支持、回复次序及最大节点数。按 ID 校验缺包、重包、错误位和校验和，禁止把后一颗的反馈错填到前一颗。超时后丢弃该轮残包、按帧边界重同步，不能无上限重试。两个并联接口不增加带宽。

### 6.4 飞特驱动容易出错的地方

[规格书、协议和内存表入口](https://wiki.xgorobot.com/kb/common-resources/res_zh_servo_hd1910) 与 [社区实机例子](https://github.com/MHDuck/microduck/blob/master/docs/design/robotd-design.md) 存在版本差异。下列地址为十进制，使用前核对实际舵机固件。**没有可安全写给所有批次的默认参数包。**

| 项目 | 核对方法 |
|---|---|
| 型号与模式 | 先单颗读取 0–4、主/副 ID、波特率、角域、偏移、分辨率、运行模式 33、启停、保护和运行增益。A/0 写默认模式 4，Wiki 和部分通用表写模式 0 或只列 0–3。支持且实测确认时优先用模式 4 纯位置 PD；只有模式 0 就按对应内部限速、滤波和限流建模 |
| 写入块 | 40 为扭矩操作，41、42、44、46 涉及加速度、目标位置、目标电流或力矩字段以及速度。通用表与部分 3.46 固件项目对 44 和速度 0 含义不同。7 B 是时间预算。先按本批内存表逐字段验证，再封装白名单配置，不能照抄 STS3215 的时间字段或固定写 0 |
| 反馈块 | 56 位置、58 速度、60 负载、62 电压、63 温度、65 状态、67 目标、69 电流。参考表为小端，部分有符号字段用方向位和绝对值编码。速度 0.732 rpm/单位，电流 6.5 mA/单位仅在该表匹配时使用。负载占空比不等于力矩，相电流之和不等于电池电流 |
| 保护 | 查 13–20、28、38、48、50–52 等实际值和掉电恢复行为。A/0 中部分保护出厂可能关闭。保留硬件保护，警报后禁止正常写位置命令自动清故障。原 Microban 的 XL330 增益 400/125、电流模型、15 A 阈值和关断寄存器全部停用 |
| 生产配置 | 一次只接一颗新舵机，备份寄存器后改 ID、贴标签、断电重启回读、记录副 ID。重号设备可能同时接受写入，单次扫描也可能不显重号。常规控制不写 EEPROM，出厂校正与软件偏置只选一套为主 |

## 07　标定、关节表和观测

### 7.1 在躯干使用板载 IMU

- **C1 / BMI088**。确认总线和实焊型号后，再按芯片手册读取两个身份寄存器。早期板的加速度计地址 0x19、陀螺仪地址 0x68，寄存器 0x00 预期分别 0x1E、0x0F。0x18 可能是音频器件。可参考 [Bosch 手册](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmi088-ds001.pdf)、[Pollen Python 库](https://github.com/pollen-robotics/pollen_BMI088_imu_library) 或 [Rust 驱动及 Madgwick 融合](https://github.com/pollen-robotics/bmi088-rs)。先用 100–200 Hz 采集和融合，[Pollen 在 ZERO 上的基准](https://github.com/pollen-robotics/microduck/blob/main/docs/project/tof-on-demand.md) 可作参考。
- **D1 / LSM6DSV16X**。按 SA0 查 0x6A/0x6B，寄存器 0x0F 应返回 0x70。可从加速度和陀螺仪 240 Hz、SFLP 120 Hz 起步，FIFO 小批量取新数据，读取真实角速度以及重力向量或四元数。偏置输出不能当角速度。参考 [ST 数据表](https://www.st.com/resource/en/datasheet/lsm6dsv16x.pdf)、[AN5763](https://www.st.com/resource/en/application_note/DM00851721.pdf)、[融合例程](https://github.com/STMicroelectronics/STMems_Standard_C_drivers/blob/master/lsm6dsv16x_STdC/examples/lsm6dsv16x_sensor_fusion.c)。
- **JoyandAI**。等实板型号确认后用相应驱动。单凭 I²C 地址无法区分 QMI8658 与 ST 等器件。每颗传感器只允许一个驱动拥有，避免两个进程重置 FIFO。不要使用鸭头外参和外置 FT6 的数据解码器。

**校准顺序**　预热后固定机身，静止记录 60 秒，求陀螺零偏与噪声。参考 [MOZI 标定说明](https://github.com/ZhibanpandaRobot/mozi_runtime/blob/main/docs/en/deployment.md)，加速度计使用六面加至少两个斜面，拟合每轴比例与偏置，建议模长 RMS 残差 ≤0.01 g。独立复测。对装好的机器人可使用稳定夹具，断开动力，避免让身体压在关节上。

**统一坐标**　躯干 x 向前、y 向左、z 向上。以 `R_BI` 表示传感器系至躯干系的旋转，必须正交且行列式为 +1。`gyro_B = R_BI × (gyro_I − bias_I)`，单位 rad/s。若 `R_WB` 表示躯干到世界，单位重力投影为 `R_WBᵀ × [0,0,−1]`。直立应接近 (0,0,−1)，前倾时 x 增大，左侧向下时 y 增大。绕竖轴缓转时主要变化应在角速度 z，重力方向基本不动。静止加速度计的比力与重力符号相反。只从六轴 IMU 得不到长期绝对航向。

每组数据携带单调时间戳、样本序号和有效位。记录采样、接收、融合输出、策略读取四个时刻。策略取最新完整快照，监测年龄、重复样本、FIFO 溢出与异常模长。采样间隔小不能证明融合延迟小，需通过实际运动测相位。

### 7.2 两项目 ID 对照

建议沿用 [Microban main 常量](https://github.com/Rhoban/microban/blob/main/src/constants.py)。[MOZI 编号](https://github.com/ZhibanpandaRobot/mozi_runtime/blob/main/docs/en/deployment.md) 只用于审查移植代码。按名称绑定，索引从零开始。例如 ID 14 在 Microban 是左膝，在 MOZI 是左踝俯仰。原始方向表也不同。

| 名称 | 本机采用 Microban ID | MOZI 参考 ID | Microban 行走索引 |
|---|---:|---:|---:|
| `left_hip_yaw` | 11 | 12 | 12 |
| `left_hip_roll` | 12 | 11 | 13 |
| `left_hip_pitch` | 13 | 10 | 14 |
| `left_knee` | 14 | 13 | 15 |
| `left_ankle_pitch` | 15 | 14 | 16 |
| `left_ankle_roll` | 16 | 15 | 17 |
| `right_hip_yaw` | 21 | 22 | 3 |
| `right_hip_roll` | 22 | 21 | 4 |
| `right_hip_pitch` | 23 | 20 | 5 |
| `right_knee` | 24 | 23 | 6 |
| `right_ankle_pitch` | 25 | 24 | 7 |
| `right_ankle_roll` | 26 | 25 | 8 |
| `left_shoulder_pitch` | 31 | 30 | 9 |
| `left_shoulder_roll` | 32 | 31 | 10 |
| `left_elbow` | 33 | 32 | 11 |
| `right_shoulder_pitch` | 41 | 40 | 0 |
| `right_shoulder_roll` | 42 | 41 | 1 |
| `right_elbow` | 43 | 42 | 2 |
| `head` | 51 | 50 | 独立 |

### 7.3 每个关节独立标定

1. 断电时用夹具对到已知几何姿态。确认上电不会使能或运动后，在扭矩关闭的只读状态下记录参考角 `q_ref_fixture` 和编码器值 `t_fixture`。若夹具对应 0°，该读数即 `zero_tick`。选最接近居中的舵盘齿位，复核背轴支撑。
2. 断开动力，在安全范围手动小角度改变一个关节。重新固定后按上一步只读回测，比较两次读数并对照模型正方向确认 `sign`。再做悬挂、限速、小幅单轴验证。禁止从另一侧直接镜像符号。原版髋 yaw 关节范围不对称，先在一个连续单圈窗口内使用行走子范围。
3. 若本机单圈 4096 刻度且无额外比例，`q = sign × (tick − zero_tick) × 2π/4096`，反算 `tick = round(zero_tick + sign × q × 4096/2π)`。方向对位置和速度一致生效。读到单圈外位置应标记越界，禁止取模跳转。夹具非零时从参考角反算零位。
4. 逐渐扩展安全角域，在碰撞、压线和机械硬止挡前留裕量，并限制相邻周期变化。分别保存机械零点、站立中立角、策略参考角和原始编码器偏移。MOZI 的肩部偏移、原版 Microban 的方向表与中立角不能直接写入本机。

## 08　ZERO 3W 1 GB 的软件设计

### 8.1 决定哪些进程放在板上

[ZERO 3W](https://docs.radxa.com/zero/zero3) 的 RK3566 有四核 Cortex-A55。建议从无桌面 ARM64 系统开始，优先用已适配所选 HAT 的干净 Radxa OS 或 Debian 系统。用独立 TF 卡，记录内核、设备树、板号和应用提交号。先离线测试再开启服务。不要直接烧 Pi 镜像或执行 UNO Q 的 App Lab 部署脚本。

| 层 | 首版实现 | 关键约束 |
|---|---|---|
| 设备层 | `FeetechBus` 负责读写、参数快照、超时与统计，`TrunkImu` 负责 I²C、融合和时间戳 | 一个进程独占串口。首版可 Python 验证，抖动明显时将收发和采样移入 Rust 或 C++ |
| 状态层 | `JointMap`、`Calibration`、`Observer`，按名称拼出 19 轴状态和躯干姿态 | 上层只用 rad、rad/s、m/s、秒及统一机身坐标，保留原始包供诊断 |
| 控制层 | 50 Hz 本地调度，安全状态机、限位、行走、手臂/头、下蹲 IK | 一个关节每周期只能有一个命令来源。首版行走与下蹲互斥，步态控制双臂，头独立保持 |
| 推理 | ONNX Runtime CPU，batch 1，首测 intra/inter 各 1 线程，预热后复用数组 | 先用 FP32，量化和 NPU 暂缓。实际测试 1/2 线程 P99、RSS、温度和降频 |
| 诊断与 UI | SSH 或局域网 API，浏览器端 React/TypeScript 静态页面，5–10 Hz 状态推送 | Web 不得直接写总线。只接受有时限的速度或模式请求。遥控独占、认证、命令去重；禁止公网无鉴权控制 |
| 开发机与云 | Mac 做 CAD、日志回放、界面和原生 MuJoCo 检查；Linux NVIDIA 主机运行训练 | 模型训练、视频推理和打包构建与板上关键循环分离 |

**改造文件清单**　从 [主仓依赖](https://github.com/Rhoban/microban/blob/main/pyproject.toml) 开始拆分板端依赖与仿真依赖。上游为 Python ≥3.12、ONNX Runtime ≥1.26、Placo、Pollen BMI088 库和 rustypot。先确认 aarch64 可安装的 wheel、glibc 和可用内存。若 Placo 在板上难部署，验证过的慢蹲轨迹可以由电脑离线求解后在板端限速回放，改几何后重算。

| 文件或模块 | 要做的改动 |
|---|---|
| [src/main.py](https://github.com/Rhoban/microban/blob/main/src/main.py) | 移除原启动即使能、设 XL330 增益和回中的行为。先加载配置、模型、干跑输入与安全检查，再由操作者明确进入标定或站立 |
| `src/controller.py`、`src/robot_controller.py` | 保留控制接口，新增飞特后端和本地回放后端。把动作请求的逻辑增益映射到逐关节、经验证的配置。XL330 专属写寄存器方法不透传 |
| `src/imu.py`、`src/imu_reader.py`、`src/observer.py` | 根据 HAT 选择驱动、安装变换和实测延迟。反馈统一加有效性标记，不用零向量补离线关节 |
| [src/constants.py](https://github.com/Rhoban/microban/blob/main/src/constants.py) | 拆出只读模型定义、硬件版本配置、逐机标定和策略清单。替换 XL330 电流代理、增益和电压阈值 |
| [src/moves/walk.py](https://github.com/Rhoban/microban/blob/main/src/moves/walk.py) · [squat.py](https://github.com/Rhoban/microban/blob/main/src/moves/squat.py) | 明确输入顺序、相位和输出缩放，替换启动与停止时写 Kp 的调用。IK 改用更新后的 URDF |
| `src/scheduler.py`、`stop.py`、`voltage.py`、后台服务 | 加入超时、退出卸力和断电处理，替换旧诊断路径，避免新旧服务竞争。用 systemd 运行，重启后永远停在未使能 |

**建议性能验收**　在 1 GB 实板用真实 ONNX 和 19 轴回包连续跑至少 10 分钟，含遥测连接和日志轮转。记录每轮开始间隔和有效工作时间，建议工作 P99 <15 ms，推理 P99 <4 ms，所有 ≥20 ms 周期必须留档。观察 `MemAvailable` 最低值，目标 >150 MiB，无 OOM、持续换页或热降频。先关闭可选服务、移出可视化、预分配内存与限量日志，再考虑搬迁底层。上述值是验收预算，尚无本组合跑分。

### 8.2 状态管理和保护

- 启动完成仅允许读取。检查舵机身份、固件、ID、方向、零点、限位、IMU、急停和策略清单。任何必需条件缺失时显示具体原因。
- 标定模式逐个关节授权，先读取当前位置并按已验证的固件顺序设置无跳变目标，再低负荷保持。确认无突跳、模式可退出、掉线能释放后再扩大到整组。预置目标若不被该固件保留，先在夹具内找出安全使能顺序。
- 正常运行由未使能进入保持，再平滑到中立位，才开放站立与行走。每个周期按绝对时间调度，读完整关节快照、取最新 IMU、计算、推理、复查新鲜度及限位、同步写入、异步记录。超时不能快速补跑多帧。
- 操纵端心跳中断，若反馈仍可信则将速度收敛为零、停稳。IMU 过期、关节掉线、持续越界、过热、异常电流或严重倾倒，立即退出步态并按风险卸力/硬切动力，锁定故障。先在承重防摔架验证。起始的软件试验阈值可取数据年龄警告 30 ms、超过 40 ms 或连续两轮无有效反馈触发故障，最终按实际融合延迟、控制稳定性和故障注入定标。传感器自身滤波相位滞后另算。
- 把最近 5–10 秒放内存环形缓冲，故障后保存原始包、目标和反馈、温度、电流、总电压、姿态、分阶段用时、策略版本和出错原因。日志写满不可阻塞控制。看门狗、急停和欠压故障恢复后都需重新人工使能。

### 8.3 策略输入和动作输出

按主仓 `main` 的 `WalkMove.build_observation`，18 关节次序为右臂、右腿、左臂、左腿。与总线 ID、MuJoCo 关节树和 URDF 排序分别处理。以下索引从 0 开始。

| 范围 | 值 | 维度 |
|---|---|---:|
| 0–2 | 躯干角速度，rad/s | 3 |
| 3–5 | 躯干坐标下单位重力方向 | 3 |
| 6–23 | 相对策略参考姿态的关节角 | 18 |
| 24–41 | 关节角速度 | 18 |
| 42–59 | 上一帧原始网络动作，初始化按训练定义 | 18 |
| 60–62 | 前进、侧向、偏航速度指令 | 3 |
| 63–64 | 仅有相位的模型追加 cos、sin | 2，可选 |

基础布局 63 维，带相位为 65 维，主仓实现中相位周期 20 个控制步。明确声明模型类型，禁止将任意大于 63 的输入自动当成相位。导入器读 `joint_names` 和 `default_joint_pos`，依名称恢复参考位，核对训练实际输出次序。目标为 `q_target = q_default + action_scale × action`，在模型层完成训练约定的裁剪，再执行机械限位、限速和标定转换。上次动作是否为裁剪前值要与训练一致。头部不进入这 18 个输出。

[MOZI 策略格式](https://github.com/ZhibanpandaRobot/mozi_runtime/blob/main/docs/en/policy-format.md) 的 walk-only 也是 63→18，但参考姿态、硬件、惯性、步态域、动作界限和延迟各不相同。默认的 walkgetup 与独立 walk 文件也要区分。换模型时先在离线环境给每个关节单独一个小扰动，逐项验证动作名称、ID、单位、符号、上下限与回读方向。禁止维度对得上就上电。

## 09　从实测到训练

### 9.1 两个基线，分别跑通

目标是先证明训练和回放环境正确，随后只维护一条 Microban 飞特版训练链。正式训练优先选 Linux x86-64、NVIDIA CUDA 机器，建议租 24 GB 显存级单卡、32 GB 以上内存、足够的本地 SSD 空间存检查点，先小规模测吞吐和显存；这是开发配置建议。Mac 可做几何、日志、CPU MuJoCo 和 ONNX 检查；[MjLab](https://github.com/mujocolab/mjlab) 规定训练用 NVIDIA GPU。不要先在 ZERO 上搭训练环境。

**A. Rhoban 原版。** 先单独克隆 [mjlab_microban](https://github.com/Rhoban/mjlab_microban)。其 [pyproject.toml](https://github.com/Rhoban/mjlab_microban/blob/main/pyproject.toml) 约束 Python 3.12–3.13、MjLab 1.3.0、Warp 1.12.0，BAM 指向 SSH 的 `doc` 分支。先确认能取到对应提交，必要时改用相同仓库、相同提交的 HTTPS 源。保存仓库 SHA、依赖锁、GPU 驱动和命令。

```bash
git clone https://github.com/Rhoban/mjlab_microban.git
cd mjlab_microban
git rev-parse HEAD
uv sync --python 3.12
uv run play Mjlab-Velocity-Microban --checkpoint-file src/mjlab_microban/agents/velocity.pt
uv run play Mjlab-Velocity-Microban --agent zero
```

在 GPU 环境确认原模型能编译、站立或根据输入动作、传感器和速度方向正确。下列为原任务的训练与指定检查点导出入口，先核对所用版本的 CLI。正式训练须换成新注册的飞特任务名并让导出脚本加载同一任务配置。

```bash
uv run train Mjlab-Velocity-Microban --env.scene.num-envs 4096
uv run python src/mjlab_microban/scripts/export_onnx.py --checkpoint "$CHECKPOINT"
```

**B. 智伴熊猫 MOZI。** 在另一个环境按 [中文工具手册](https://github.com/ZhibanpandaRobot/mozi_rl/blob/main/docs/zh/工具手册.md) 安装并固定 BAM `62bd8ce12154340be97e06f7f41a0ca8f116d967`。以下在其 `mozi_rl` 根目录执行，用于验证原机和了解报告格式。加载权重前确认来源可信。

```bash
python -m rl.scripts.doctor --require-bam
python -m pytest -q rl/tasks/walk/tests/test_contract.py
WALK_INPUTS="$PWD/rl/runs/walk_inputs"
OUT="$PWD/rl/exports/walk_$(date +%Y%m%d_%H%M%S)"
python -m rl.scripts.train --task walk --checkpoint "$WALK_INPUTS/walk.pt" \
  --reference-onnx "$WALK_INPUTS/walk.onnx" --export-dir "$OUT"
python tools/sim2sim.py --policy "$OUT/policy.json" --recipe walk \
  --headless --steps 600 --command 0.1 0 0 --report "$OUT/replay.json"
python -m rl.tasks.walk.accept "$WALK_INPUTS/walk.onnx" --out "$OUT/accept" --workers 8
```

关键限制有三项。[MOZI 行走文档](https://github.com/ZhibanpandaRobot/mozi_rl/blob/main/docs/en/tasks/walk.md) 说明旧 walk.onnx 缺少新版回放元数据，需要先从 walk.pt 导出。工具手册说明 walk/standup 的 XML、BAM 和 Kp 由任务内部配置决定，通用回放入口的 `--xml`、`--bam-json`、`--kp-legs` 等不会替换这些值，`--stress` 仅适用于 SuperMimic。MOZI 的总模型检查可显示 19 个动作自由度，专用步行策略的验收仍按 18 个输出。

### 9.2 机械与执行器模型

在 Rhoban 训练工程保留原任务，新增独立任务，例如 `Mjlab-Velocity-Microban-HD1910`。这个名字需自行注册。每次创建环境都输出模型标识、总质量、19 个关节名、18 个受控名、参考姿态、脚底几何、IMU 位姿、BAM 文件及增益、物理步长和策略周期。与目标版本不符则停止，包含 CPU 回放在内。

| 修改点 | 必须同步的内容 |
|---|---|
| 机器人资源和 `microban_constants.py` | 新 MJCF、碰撞体、质心与惯量、关节轴和范围、脚底材质、舵机反射惯量、阻尼和执行器延迟。统一单位，避免 MJCF 和 BAM 重复计算摩擦 |
| `src/mjlab_microban/tasks/microban_velocity_env_cfg.py` | 头部排除规则、动作缩放、参考姿态、命令范围、观测延迟、噪声、站立奖励、足底接触和终止条件。速度任务中有原机倾角与抬脚高度假设，按新模型调整 |
| 原生 MuJoCo 与 GPU 后端 | 同一目标轨迹、控制模式、初始状态、摩擦、限流、反电动势、压降与增益，比较单轴和整机响应。多个环境独立 reset 时清空动作历史、延迟队列及滤波器 |
| 导出与回放 | 生成策略描述及固定观测样例，导出后对比 PyTorch 与 ONNX，再用实机同一份观测构造和限幅逻辑驱动 CPU 仿真。不能只替换部署目录里的 ONNX |

**执行器候选按以下顺序比较。**

1. **MOZI 的 HD1910M M6**。优先做同类 19 轴人形对照。一起使用 [参数文件和注册说明](https://github.com/ZhibanpandaRobot/mozi_rl/blob/main/bam/README.md) 以及 `rl/core/bam_hd1910m.py`。它按 7.4 V、Kp 32、误差系数 0.166、PWM 上限 0.97 匹配实现；这些是仿真控制律条件，不能作为写入本机的默认寄存器。文件中的 `command_delay` 约 0.978 ms，只描述该模型中的一段延迟。
2. **[飞特 ftservo-bam](https://gitee.com/ftservo/ftservo-bam)**。取 `bam/params/feetech_hd1910_7_4V/m6.json` 和对应 `HD1910Actuator`。核实版本、注册名大小写、P/D、速度和饱和定义。不要仅复制 JSON 后退回 XL330 类。
3. **[陆吾 XGO-Duck](https://github.com/LuwuDynamics/xgoduck_rl)** 的 `1910_m6.json` 作为第三个对照。[版本差异分析](https://github.com/fanhao375/microduck-replica/blob/master/docs/HD-1910-M6参数来源.md) 指出不同模型采用的控制器实现不同。即使文件中出现 `sts3215` 也应查它选中的控制律。舵机丝印、固件、增益与历代参数文件逐项对应，仅凭 HD1910M 这个名字无法保证一致。

### 9.3 辨识和延迟测量

采用 [Microban 作者的飞特改型答复](https://github.com/Rhoban/microban/discussions/6) 与 [BAM 延迟定义](https://bam.readthedocs.io/en/latest/identification/actuator_modeling.html)。按如下试验推进。

1. **带已知负载的摆臂**。夹具固定舵机，称量摆杆和砝码，记录质量、质心距、惯量及零位。先低速无负载看方向，再进行有负载辨识。运行模式、P/D、限流、限速、电压、温度和固件与未来实机对应。可先测小幅 ±5°、0.5 Hz 正弦，再逐步增加频率和幅度，覆盖真实膝踝工作区；禁止撞限位、长时间堵转或硬推带力关节。
2. **独立验证集**。用一组阶跃、正弦和负载拟合，另一组频率、负载和反向运动验证，至少覆盖两颗样机和两个实际工作电压点。比较 q/dq 平均绝对误差、峰值误差、相位、超调、反向死区和热漂。单独测经过舵盘和叉架的回差。两套模型在相同时间轴上比较，不能平移曲线掩盖延迟。误差仍大再用 BAM 重新拟合；保留测试集独立性。
3. **整机重测**。在实装 19 轴负载下打点总线请求、单机回包、观测快照、推理起止和写包结束。用逻辑分析仪配合外部角度参考或高速视频分离目标发送至实动、实动至反馈、IMU 采集与滤波延迟。头部正弦可测关节链，板载 IMU 固定在躯干，测 IMU 需让整个躯干随可控夹具转动。
4. **注入训练环境**。将整机新增的排队和通信延迟与模型内延迟逐项对账，保证总延迟只算一次。把执行器延迟、位置/速度反馈延迟、陀螺仪及重力估计延迟分别建模。Rhoban v2 参考模拟器为物理 2 ms、控制 20 ms，标注目标 10 ms、速度 20 ms、陀螺和加速度 60 ms、姿态 80 ms。该时间表不适用于新板。主仓训练配置所查物理步长为 5 ms，需打印并验证实际 decimation，例如 5 ms × 4 = 20 ms。区分每个延迟参数究竟按物理步还是控制步计数。
5. **随机化围绕实测分布**。包括电压及下垂、足底摩擦、质心、零点、电机增益、反向回差、反馈噪声、动作时延和轻微外力。先把标称模型调通，再逐项加扰动。不确定性明显大于实测分布时先查传感器和结构，不用无边界随机化掩盖错误。

### 9.4 训练课程和发布

**先完成确定性动作。** 头部、手臂、悬挂屈伸、有支撑站立与慢蹲均可先用位置插值或逆运动学，不依赖步态训练。双腿阶段用等质量且接近实际质心和惯量的配重验证承重。正式策略对应完整 19 轴装机状态。

| 阶段 | 训练内容 | 用什么判断进展 |
|---|---|---|
| 0　环境自检 | 单环境零动作、随机动作、关节逐个驱动；64–256 环境短跑后逐步扩大 | 自碰撞、地面接触、单关节方向、速度单位与重置正确。固定随机种子，无 NaN |
| 1　站稳与起停 | 零速、轻微初始姿态扰动、微幅转移重心 | 身体直立、双脚稳定，自发踏步和输出抖动减少 |
| 2　慢前进 | 先 0.03–0.10 m/s，逐步增加启动与停止比例 | 跟踪前进速度、抬脚与落脚，惩罚打滑、拖脚、过猛动作和超电流代理值 |
| 3　转向及倒退 | 低速原地转向、组合曲线、倒退，再加侧移 | 左右性能接近，停步无持续漂移，动作平滑 |
| 4　鲁棒性 | 加实测时延、附加载荷、脚底摩擦、推扰、回差和电量区间 | 多种子、多地面和低电压下通过独立回放测试，保留失败案例 |
| 5　扩展技能 | 用 MOZI SuperMimic 的方法把有权使用的参考动作重定向到自己的骨架。起身按不同倒姿单独训练 | 每个技能独立限位、首帧过渡、终止状态、跌倒保护和回归测试。后空翻、跳跃不在首版验收内 |

首版在新任务上从头训练一个可复现的 PPO 基线。若 63 维输入顺序、输出关节、动作定义、参考位、网络结构和归一化一致，可在仿真中比较原版检查点微调。按相同采样预算和独立测试场景选择。ONNX 是推理产物，继续训练优先用兼容的训练检查点。先跑小规模迭代估算实际步吞吐和时长，避免按其他机器人训练耗时采购 GPU。

**每个发布包**包含模型、描述文件、校准版本、关节映射、固件参数快照、质量及资产摘要、控制频率、观测与动作布局、参考角、缩放、上下界、期望 IMU 外参、代码与训练提交号、测试输入输出和验收报告。载入前校验文件哈希、模型身份、各字段和有限值。用同一批实际记录和边界输入逐项比较训练器、CPU ONNX、板上推理和最终 tick。建议 FP32 动作最大绝对差 <10⁻⁴，目标位置反算相差 ≤1 tick。推理错误和无效输出禁止下发。保存上一版可回滚包，只有未使能状态允许切换。

## 10　实机验收与排障

下列门槛为保守的首轮工程目标，按现场测量调整。先在支架上完成所有故障注入。无支撑的遥控行走放在最后。

| 阶段 | 具体试验与建议门槛 | 失败时先检查 |
|---|---|---|
| P0　主控和 HAT | 仅逻辑供电，10 次冷启动。IMU 可识别、静态和六面方向正确，持续读数，无旧服务占口 | 排针方向、I²C 映射、跳线、降压、串口控制台 |
| P1　双轴踝 | 两颗逐一验证后联动，100 轮小幅往复，无夹线、脱扣或明显零漂。留下带载响应曲线 | 双盘凸出、背轴预紧、供电压降、运动模式 |
| P2　单腿 | 6 轴按名称小幅屈伸、跟踪参考足端、重新上电不跳变。模拟反馈超时和急停 | 标定与方向、反馈单位、副 ID、头尾包错位 |
| P3　双腿 | 12 轴加代表性上身配重，支架下站立、浅蹲 5 次、左右重心移动 | 髋宽、足底接触、供电、持续力矩和温升 |
| P4　完整上身 | 19 轴加板载 IMU，50 Hz 连跑 10 分钟约 30,000 周期。无失控、重启和未解释的丢包。统计 P99 和最坏周期 | 先做总线单测，再叠加 IMU、推理、日志、网页，定位瓶颈 |
| P5　仿真发布 | 推荐至少 3 个时延档 × 2 个回差档 × 5 个随机种子；包含静止、起停、慢走、倒退、转向。硬限位冲击或跌倒为失败 | 最终加载的 MJCF 是否仍为原版，检查关节顺序、BAM、摩擦和延迟 |
| P6　影子运行 | 主控实时读数并推理，只记录不写目标。再悬挂做小幅逐轴验证，拒绝完整闭环在双脚腾空时追求步行 | 网络首帧、重力投影、无效数据、零点和裁剪比例 |
| P7　防摔落地 | 在软质防护区内用松弛吊带，站 30 秒，慢走 1 米并在约 2 秒内稳停，左右各转 45°。连续 3 轮后更换地面和电量复测 | 启动相位、步态零速度切换、左右摩擦差、脚踝回差、重心与欠压 |

**离线压力测试**　复用 MOZI 的 `rl/tasks/walk/accept/suite.py` 思路，分别回放实测延迟轨迹和固定延迟，给左右踝不同间隙，记录速度误差、停步耗时、姿态峰值、脚滑、跌倒、饱和和越界。其原机有 20 类评分工况和完整 552 案例套件。新的测试应使用 Microban 的真实边界。站立时零速不能通过跟踪一个偏移速度来虚报成功，停止后的残余运动单独评分。

**常见故障的最短检查路径**

- 一使能就猛跳。先断动力，查缓存目标、使能时序、标定是否重复、关节索引和编码器回绕。禁止反复试错。
- 仿真稳、落地立刻倒。先回放第一帧和单轴扰动，再核对躯干重力符号、肩部零位、动作参考位、位置与速度符号。最后查延迟和执行器模型。
- 空载通信正常、屈膝时掉线。同步量最远端电压、5 V 轨和数据波形。先隔离载流、接触和接地问题，再评估第二路总线。
- 走几分钟后抖动。对齐温度、时钟、线程延迟、写盘、供电和回差。单独关闭遥测和非必要外设复测，避免先靠增加增益补偿。
- 需要更确定的故障响应。若供电和软件优化后仍频繁错过 20 ms，参考 MOZI 将采样、同步读写和心跳保护下沉到同板 MCU。重做 HAT 时集成 IMU、MCU 与半双工收发器，定义只有一个总线主控，Linux 保留策略和 UI。该路线需要另行画板和验证。

## 11　首轮工作清单

- [ ] 确认 HAT 的实装芯片、针脚、电源输入和驱动。按版本保存图片、原理图及接线表。完成只读启动，备份系统。
- [ ] 确认两颗 HD-1910-C001 的模式、固件、舵盘、线序。制作踝部样件与可复测的负载夹具。
- [ ] 在 Mac 上建立改造装配体和模型差异表，在 Linux 环境跑通原版训练/回放。两个基线各自锁版。
- [ ] 输出单腿标定、带载波形、实测质量及关节原点。满足 P2 后再采购另一条腿和上身。
- [ ] 完成整机压降、通信和时延记录。确定实际电池规格和保护方案，冻结硬件版本后正式训练。
- [ ] 导出、交叉回放、故障注入、影子运行、悬挂验证、慢速实机验收，保存首个可回滚的发布包。

**配套工具**　台架包包含原版几何参考、19 轴标定模板、与 MOZI 的 ID 对照、离线检查代码和说明。模板保留空测量项，检查工具不能给舵机上力。本文中的模块名和新任务名是建议开发接口，原仓命令只用于各自的参考基线。

**资料使用**　[Microban](https://github.com/Rhoban/microban#license--commercial-use) 分别标注硬件文档 CC BY-NC-SA 4.0、代码 GPLv3。[MOZI 硬件库](https://github.com/ZhibanpandaRobot/mozi_hardware#参与和许可) 对原创模型有非商业和委托付费打印限制。本方案按个人原型规划，未打包原 CAD、权重或媒体。公开派生件、委托制造或商业化前分别核查相应资产许可。
