# Microban Zero 板端固件还缺什么

更新于 2026-12-30 · 调研基线 [1002955](https://github.com/Jocs/microban-zero/tree/1002955586b9dfd3849e3095d35a43ae431a0f55) · [部署方案](deployment.md) · [实测进度](progress.md) · [验收标准](../MVP.md)

**第一版台架诊断包已经完成[离线验证](progress.md#2026-12-29-板端诊断版离线验证)。** 没有 HAT 可按[模拟步骤](deployment.md)演练安装、诊断、记录导出和回滚。第一块板先验证稳定启动、读取胸腔 IMU 和可靠读取一颗飞特舵机。所有入口保持运动禁用。

当前仓库和 [GitHub Releases](https://github.com/Jocs/microban-zero/releases) 未提供可刷的 Zero 整卡镜像。调研完成后，已用通用 Armbian 镜像在 [ZERO 3W 裸板上部署并验证](progress.md#2026-12-30-zero-3w-裸板记录)诊断服务。下文是对源码、上游资料和本地离线结果的核对。

| 交付物 | 当前状态 | 何时需要 |
|---|---|---|
| TF 系统镜像 | Armbian Minimal ARM64 已在裸板上通过启动、联网和一次正常重启。HAT 的设备树配置和冷启动待测 | 开发时装一次系统。首装、系统级变更或救援才需要写整卡 |
| ZERO 控制程序和运行依赖 | 已有 ARM64 离线包、只读服务和 SSH 中控。裸板已启动，实机总线待测，运动后端尚未实现 | 开发期通过 SSH 和 rsync 更新诊断版 |
| ONNX 运动策略 | 已有可加载的实验包。原生 PPO 完整步态 **0/30**，MjLab 短测 **30 组全部越限** | 单独验收、安装和回滚。当前均不得用于实机运动 |
| 逐机数据 | 已有模板、草稿、复核和分段审计。缺本机实测与现场签核 | 独立备份，升级保留，换板、改装或更换舵机后复核相关项。禁止写进公版镜像 |

## IMU 和舵机需要另刷固件吗

按 [Pollen C1 方案](hat.md)，只需给 ZERO 的 TF 卡刷系统，再向 ZERO 部署程序。到货后先核对板号和芯片，再核对 [HAT 的 I²C 和舵机接口](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/README.md)。

- **IMU**　ZERO 通过 I²C 访问板载 BMI088。板端服务只读芯片 ID。[台架驱动](../src/mb/diagnostics/imu.py)另有上电后设置采样率、量程等易失寄存器的流程，无需给传感器刷固件。kissqy 的 [FT6 固件](https://github.com/kissqy/Microduck-kissqy/blob/a24833790c35bc3aec44ceb6c1f65926bb9a4440/hardware/IMU-FIRMWARE.md)用于带 STM32 的外置 IMU 模块。
- **舵机**　ZERO 上的 [飞特协议驱动](../src/mb/diagnostics/feetech.py)通过 UART 和 C1 的半双工 TTL 收发电路，按 ID 与 [HD-1910-C001](https://ftservo.github.io/ftservo-wiki/products/models/hd-1910-c001/main/) 通信。电机驱动和位置闭环在各舵机内部。保留出厂固件，先核对版本、唯一 ID 和内存表。当前程序只读型号与反馈，尚未实现实机上力、下发目标和卸力。

## 上游有哪些做法值得沿用

| 核对对象 | 上游做法 | Zero 的取舍 |
|---|---|---|
| Rhoban Microban [main · d0a128d](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/docs/deployment.md) | Pi Zero 2 W 预装镜像，[SSH 与 rsync](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/Makefile) 同步时排除仿真资源。[启动代码](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/main.py#L76-L100) 会直接使能 XL330 并回中 | 保留增量部署、19 轴顺序和独立头部。禁止照搬启动上力、XL330 增益和[过期 IMU 只告警的处理](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/scheduler.py#L94-L112) |
| Rhoban [dev_v2 · 2bf03de](https://github.com/Rhoban/microban/blob/2bf03de04bb39eb4bc47e3588e11c429c627e93c/README.md) | ROCK 3C 上的 [Debian 12 镜像](https://github.com/Rhoban/microban/blob/2bf03de04bb39eb4bc47e3588e11c429c627e93c/docs/sd_image.md) 支持首启扩容、独立身份和设备发现。[服务](https://github.com/Rhoban/microban/blob/2bf03de04bb39eb4bc47e3588e11c429c627e93c/src/main.py#L69-L98) 默认卸力，[部署前备份、按需恢复](https://github.com/Rhoban/microban/blob/2bf03de04bb39eb4bc47e3588e11c429c627e93c/Makefile#L53-L89) | 借鉴服务生命周期和恢复流程。ZERO 3W 单独适配启动、Wi-Fi、UART、I²C。机械和模型继续锁主线 |
| kissqy [R3 镜像](https://github.com/kissqy/Microduck-kissqy/releases/tag/console-studio-v313) | 区分新卡和原卡升级，检查引导、文件系统、压缩前后摘要。开机连不上已保存网络时才开配网热点。缺设备仍能诊断 | 保留首启配网、缺件可查和原卡更新。独立核验分区布局。舍弃 15 轴配置、ID 200、全 ID 扫描和写中位流程 |
| kissqy [V402](https://github.com/kissqy/Microduck-kissqy/releases/tag/console-studio-v402) → [V459，12 月 28 日](https://github.com/kissqy/Microduck-kissqy/releases/tag/console-studio-v459) | R3 上的设备应用更新到 V170，已匹配的运动内核保持 V148，保留运动模型和标定。遥测过期清空待发操作，恢复后须松键再操作 | 显示系统、控制程序、策略和标定的实际版本与兼容状态。把重复、迟到、断网恢复和停止请求加入板端测试 |

V459 标签下的[打包说明](https://github.com/kissqy/Microduck-kissqy/blob/a24833790c35bc3aec44ceb6c1f65926bb9a4440/microduck-hd1910/firmware/packaging/README.zh-CN.md)仍描述 V167 / control.43。旧文可借鉴清单、文件摘要和 ARM64 检查。新版行为依据发布说明，未独立验证发布包和实机表现。下文的自动回滚来自 Zero 部署方案。

## 诊断版完成了什么

| 环节 | 已实现并离线验证 | 上板还需确认 |
|---|---|---|
| 打包 | [构建器](../board/package.py)锁定 ARM64 运行依赖。开发机用 MuJoCo 计算物理模型摘要，板端 [OnnxPolicy](../src/mb/policy.py) 读取随程序固化的摘要，校验资源和轴序。断网 ARM64 容器跑通 63 组自检输入 | 实际系统库兼容性、存储、内存和推理耗时 |
| 初始化 | [安装器](../board/install.py)区分模拟与实机。实机路径核对 ZERO 3W，记录平台信息，安装用户级 systemd 服务。设备树只生成候选文件。裸板已验证无人登录自启 | 引脚复用、设备权限、多次断电冷启动 |
| 交付和恢复 | [命令行](../board/cli.py)支持 `provision`、`deploy`、`logs`、`rollback`。裸板通过 Wi-Fi 首次部署。模拟安装验证过中断、损坏、磁盘满、启动失败与回退。逐机配置与日志独立保存 | 实板掉电恢复、连续升级和回退。`deploy-model` 和运动包审核另做 |
| 远程诊断 | [中控](../src/mb/console/board.py)向[板端服务](../src/mb/board.py)单次申请读取。缺板、正常、芯片不符和坏包均有原始记录。模拟与实机入口互斥，断线不回退至本机 | C1 逐板采证、真实总线回包、舵机固件与内存表。远程入口只开放身份和指定 ID 读取 |

## 拿到实物后按什么顺序测

沿用[原技术方案第 6–10 节](../references/Microban-Zero3W-HD1910.zh-CN.md)和 [M1 台架流程](diagnostics.md)。下列实物项目均待测。

- [ ] **只有 ZERO 3W 和 HAT 时先查启动。** 旧方案考虑 Radxa OS 或 Debian，部署稿优先试 [Armbian Minimal](https://armbian.com/boards/radxa-zero3)。记录镜像摘要、引导程序、内核和设备树。先核对 fanhao 到货板的实际版本、[C1 BOM](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_BOM.csv)、U11、R33 和 J14 线序。只给逻辑供电，做 10 次冷启动。[UART2 同时是 U-Boot 控制台](https://docs.radxa.com/zero/zero3/hardware-design/hardware-interface)，须抓完整启动波形，停掉 getty 不能证明总线干净。核对 [I²C3 M0 与 FUSB302 复用](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/deploy/audio/i2c3-pihat.dts)。[RA053 X1.1](hat.md#ra053) 的 U6、UART5 和线序另验，不能套用 C1 档案。
- [ ] **核对 IMU。** 用 `imu identify` 绑定板号、照片和加速度计、陀螺仪的 ID。C1 预期 0x19 读到 0x1E，0x68 读到 0x0F。通过后单独确认 `imu bench` 的易失寄存器初始化。测 60 秒有效新样本、温漂、重复、丢帧与时延，完成六面、两斜面及三轴旋转复核。保存胸腔安装矩阵与零偏。[板卡采证](hat.md) · [Bosch 手册](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmi088-ds001.pdf)
- [ ] **再接单颗已知 ID 的 HD-1910-C001。** 补齐外部工装逐颗编号、备份、贴标及掉电回读流程。用 `bus inspect` 留存型号代码、固件、主副 ID、模式、偏移、保护、反馈和原始包。按[飞特型号资料](https://ftservo.github.io/ftservo-wiki/products/models/hd-1910-c001/main/)逐批确认量纲、模式 0/4、地址 44 和速度为零的含义。未知批次只诊断。逐颗确认唯一 ID 后才用同步读。旧方案的 19 轴 **5.86 ms** 仅为 1 Mbps、假设每轴写 7 字节的理想线时，另测换向、应答、超时和残包恢复。
- [ ] **先验证电气保护，再逐级带载。** 按[供电与接线表](hardware.md#接线核查表)检查独立动力分支、硬急停、独立看门狗与防回灌，记录主控 5 V、远端压降、制动回升和接头温升。具备下节的受限驱动和现场授权后，以限流电源和承重夹具验证单轴，再做左踝 2 轴（ID 15、16）100 次小幅往复、单腿 6 轴、双腿 12 轴有支撑浅蹲 5 次、整机 19 轴。每级单独审核标定与机械净空，子装配不能解锁整机。

## 从只读诊断到安全运动

| 缺项 | 现有实现与下一步 | 必须验证 |
|---|---|---|
| 飞特写入和逐机换算 | [ReadBus](../src/mb/diagnostics/feetech.py) 只能读，[trace](../src/mb/diagnostics/trace.py) 只分析抓包。[控制器](../src/mb/control.py) 只接受仿真使能，固定按 `2048, +1` 编码，[限位](../src/mb/joints.py) 标为 `SIMULATION_ONLY`。在已确认的固件上另建受限写入路径，使用实测零位、方向、角域、限速及保护阈值 | 单轴无跳变保持、同步目标和卸力回读，编码往返误差 ≤1 tick。完整乱序回包按 ID 还原。拒绝策略错序、漏轴、重号、越界、过温、异常电流和过期反馈。正常运行与标定页均不写 EEPROM |
| 上电与故障处理 | 用唯一板端进程持有设备。实机显式选配置和策略，复核实测档案、防摔和急停，现场使能后才从 `DISARMED → HOLD → NEUTRAL → STAND` 进入动作。台架按范围单独授权 | 首个失效帧抑制目标，IMU 年龄 ≥40 ms 或连续两轮无新有效反馈时锁定。断总线、杀进程、重启分别验证。停发目标可能仍保持旧位置，须验证独立卸力和断电。恢复供数、复位和重启均不自动上力 |
| 采样与影子模式 | [shadow](../src/mb/diagnostics/shadow.py) 依赖之前的台架初始化，采样与推理串行。补齐冷启动时单独授权的 IMU 初始化、独立 100 Hz 采样、50 Hz 绝对截止时间调度。影子保持只读、零速度，和带载共用观测、保护与逐机编码 | 记录实际采样、接收、构造观测和控制结束时刻，检查 FIFO 丢样、超时和漏周期。用传输记录证明影子没有舵机写包。与带载记录分开 |
| CLI 与中控共同控制 | [当前实时操控](../src/mb/console/live.py)是固定基座仿真。`mb run` 保留默认仿真，实机 CLI 与网页向同一进程申请控制权，每次请求校验各自的会话、序号和有效期。区分停步、卸力、故障复位和硬急停 | 两端争抢、失焦、断网、命令重复或迟到、页面仍在线但输入中断。反馈可信时板端自行停步，反馈失效按故障处理。遥测过期不排队，保留可用的停止与卸力通道，重连不续走 |
| 现场日志和回放 | 在[异步日志](../src/mb/records.py)基础上增加环形缓冲、轮转和容量上限。保存原始包、指令、反馈、实测标定版本、策略摘要、分段延迟和故障首帧。[现有复算](../src/mb/demo.py)面向演示 | 慢客户端、磁盘满和中控退出不阻塞控制。使用相同策略和标定离线复算，检测被改动的输出。回放进程不得访问设备 |

### 影子长测还缺两项证据

- **采样年龄。** 目前日志只给出从主机收到样本到控制末尾的时间，标为 `age_source=receive`。[验收器](../src/mb/diagnostics/evidence.py)要求采样年龄，必须实测采样与滤波延迟，不能直接改标签。
- **连续时长和频率。** [中控长测](../src/mb/console/bench.py)固定 30,001 帧，首尾只有 30,000 个间隔，满足时长 ≥600 秒且平均频率 ≥50 Hz 只能恰好用时 600 秒。在合成数据里模拟采样时刻并令其他指标合格，599.9999 秒与 600.0001 秒均为 `BLOCKED`，600 秒才为 `PASS`。建议按持续时间采集并留余量，统一 CLI 和中控的统计窗口，保留所有迟到、漏周期和最差值。

## 运动版和正式镜像的放行条件

1. **训练并验收飞特步态。** [Rhoban 训练基线](https://github.com/Rhoban/mjlab_microban/tree/d594a6088bb7b6600fe8098321169031fbca680c)使用 XL330。保留 [63 维观测、18 维动作和独立头部 ID 51](../src/mb/policy.py)，用本机称重、负载轨迹、电压、时延、回差与饱和更新模型。排查原生策略不响应速度以及 MjLab 肩、髋越限，再训练零速、起停、慢走和转向。按[训练指南](training.md)复测 3 档延迟 × 2 档回差 × 5 个种子，要求完整动作 30/30。
2. **补策略发布审核与独立换包。** 本次复测中，步态 0/30 的实验包通过了 `doctor --policy` 的加载检查。[查看两份策略的复测记录](progress.md#2026-12-29-固件调研期间的离线复测)。[导出校验](../src/mb/diagnostics/acceptance.py)可将 PPO 列为影子候选，[仿真评估](../training/accept.py)仍固定输出 `release_eligible=false`。新增独立发布审核，绑定代码、模型、关节顺序、硬件兼容条件、测试向量及完整报告。板上复算 FP32 动作差 <1e-4，最终编码差 ≤1 tick。`make deploy-model` 只切换兼容包，拒绝 MOCK、动作跟踪包、错版和缺证据包。安装成功仍须现场使能。
3. **完成 M3 实测。** ZERO 3W 1 GB、19 轴、推理、日志及中控同时运行。先影子、再有支撑带载，各连续 ≥10 分钟。目标控制 50 Hz、IMU 有效新样本 100 Hz，控制工作、推理、观测时采样年龄的 P99 分别 <15、<4、<20 ms。检查丢包、重启、换页、温升和降频。最后在软垫和松弛防摔吊带下连续完成 3 轮，每轮独立站立 30 秒、浅蹲回中 5 次、前进 1 m、2 秒内停稳、左右各转 45°。保留外部量测、视频与对时日志。
4. **最后制作正式 TF 镜像。** CLI 更新和回滚通过后，再接入中控维护。打包电脑端中控与离线更新包，用同一安装器制作干净母卡，移除密钥、身份、配网、标定及日志。核对引导、分区、文件系统、解压后摘要和写卡回读。空白卡验证扩容、生成唯一身份及 SSH 主机密钥、首次配网、发现设备、重新标定、升级和回退。中控不改引导程序、内核、设备树或舵机固件。
