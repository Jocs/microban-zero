# HAT 选型与板载 IMU 核验

**先测 fanhao 到货板，瑞莎 RA053 X1.1 到货后再对比。** 按[选型记录](fanhao.md)核对实物。fanhao 是采购来源，首台复刻机使用的 C1、采购表和三维接线图不能证明本批板型。断电拍摄正反面、丝印和 IMU 顶标，核对当批 BOM、排针和舵机线序。确认是 C1 后按下文采证。其他版本须按各自资料核验，未知板型暂停上电测试。

## 基准板 Pollen C1

首选 **Pollen RPI Robot HAT C1**，锁定 [88d51fa 的生产文件](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production)（Apache-2.0）。[fanhao375 的硬件说明](https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/硬件入门.md#L393)引用这一版原理图，[BOM](https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/BOM.md#L115-L149)列出 U11 BMI088。鸭子的软件未使用这颗 IMU。本机改为胸腔刚性安装，独立测量传感器方向、采样延迟与噪声。当前没有本机上电或 19 轴实测结果。

## 先区分 C1 和 D1

| 证据 | Pollen C1 | Pollen D1 |
| --- | --- | --- |
| 正面丝印 | [`ASE01187-C1`](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/elec_RPI_Robot_HAT.kicad_pcb#L56702) | `ASE01187-D1` |
| 生产 BOM | [U11，BMI088，C194919](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_BOM.csv#L39) | [U12，LSM6DSV16XTR，C5267406](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/4478fdfb0d6c6766110776bfed44316884e94e52/production/ASE01187-D1_elec_RPI_Robot_HAT_BOM.csv#L44) |
| 预期 I²C 地址 | [0x19、0x68](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_SCH.pdf)，第 5 页 | [0x6A](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/4478fdfb0d6c6766110776bfed44316884e94e52/production/ASE01187-D1_elec_RPI_Robot_HAT_SCH.pdf)，本项目不支持 |

[上游修订记录](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/4478fdfb0d6c6766110776bfed44316884e94e52/README.md#L16-L23)说明 D1 还改动了 RS-485 驱动和音频接线端子。D1 发布后的 `production/` 顶层是新版，不能混用。C1 原理图 PDF 的首页变更表有 C1，但六页标题栏仍标 B1。订板按同一提交的 PCB、Gerber、BOM 和[贴片坐标](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_POS.csv#L110)核对。U11 指定顶层 90°，U4 自识别 EEPROM 不贴。逐板复查实际丝印、元件和排母方向，不能让软件猜板型。

## 核对 C1 接口

- 对照 [C1 PCB](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/elec_RPI_Robot_HAT.kicad_pcb) 检查 U11.9 SDA 到 J4.3、U11.8 SCL 到 J4.5，R9 供电，R12/R13 各 10 kΩ 上拉。PS 接 3.3 V，R14 将 SDO1 接高，R15 将 SDO2 接地。R16–R19 对应 J6 选线。核对[瑞莎排针](https://docs.radxa.com/zero/zero3/hardware-design/hardware-interface)及实际设备树。[I²C3 M0 参考配置](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/deploy/audio/i2c3-pihat.dts)的 400 kHz 与音频器件共总线，可能与 FUSB302 的 M1 冲突。不要直接套用镜像。
- J13/J14 是并联的 JST EH 2.50 mm 三针 TTL，板端 1 为 GND、2 为 +BATT、3 为 DATA。飞特 HD-1910-C001 需要转接线，按功能和插头方向逐线量通断。**J3/J11 是四针 RS-485，不能接飞特 TTL。** 参照[社区排查记录](https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/tools/radxa/HAT舵机偶发超时排查-20260928.md#L35-L44)与原理图第 4 页核对 U6/U7、Q1 自动换向。R33 150 Ω、D4 钳位节点和 TH1 在 DATA 侧。TH1 不保护动力电源，四针口的 3 A 旁注也不能用于三针口。19 轴动力分支、急停、防回灌及满载波形均需独立验证。

## 逐板采证

在仓库根目录为每块板新建独立目录。以下命令仅生成待填记录并下载固定版本的公开 BOM。

```sh
./mb imu identify local/hat/board.json --template
curl -fsSL https://raw.githubusercontent.com/pollen-robotics/elec_RPI_Robot_HAT/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_BOM.csv -o local/hat/bom.csv
shasum -a 256 local/hat/bom.csv
```

1. 模板 `board` 默认 `Pollen RPI_Robot_HAT C1`。照实填 `unit`、`operator` 和 `silkscreen`。把本机板照、U11 微距图及 BOM 放在记录目录中。`board_photo` 和 `u11_photo` 填 PNG、JPEG 或 WebP 相对路径，`bom_file` 填 `bom.csv`。C1 文件 SHA-256 必须为 `329f78533e4d0cc7a066cc430cdc8605aa0ab78a279db33baf716f31bc38bbd9`。保留原始字节。
2. 填 `bom_u11` 和 `u11_first_line`。[Bosch BMI088 手册 1.9 表 16](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmi088-ds001.pdf#page=57)的量产件顶标首行为 `365`。若顶标不清、工程样片、料号非 `BMI088` 或与 BOM 不符，停止。
3. 断电核对路由，填写 `route`、物理针脚 `sda_pin`、`scl_pin` 与实际 `bus`，再确认 `routing_verified`。隔离外接 IMU，仅逻辑供电，确认 `external_imus_disconnected` 和 `logic_only`。先按[板端诊断](diagnostics.md)排除总线占用。

以下 `/dev/i2c-3` 仅为示例。第一条在 Linux 采证，第二条可在 Mac 离线复核。确认仍是同一块板且证据匹配后才执行第三条，它会重新双读并初始化易失寄存器。

```sh
./mb imu identify local/hat/board.json --bus /dev/i2c-3 --output local/hat/id.json
./mb imu identify local/hat/board.json --evidence local/hat/id.json
./mb imu bench --driver bmi088 --bus /dev/i2c-3 --seconds 60 \
  --board local/hat/board.json --evidence local/hat/id.json
```

`identify` 单独给完整板卡记录只校验附件，显示 `NOT_RUN`。采证只读 0x19 和 0x68 的 0x00，应分别为 0x1E、0x0F（手册第 26、37 页）。任一 NACK 或值不符均保存实际结果并返回非零。不扫描、不自动切换。`MATCH` 仅表示逐板记录与双读一致。软件不能鉴别照片内容、签名或厂方文件真伪。换板、改线或换系统后重新采证、标定。旧记录缺少丝印和排针信息，须按新模板重新记录。

<a id="ra053"></a>
## 备选板瑞莎 RA053 X1.1

待到货。以下依据用户提供的 [ra053_x1.1.pdf](../hardware/schematics/ra053_x1.1.pdf) 第 1–2 页。文件名标 X1.1，图框 REV 标 X10，需核实实物修订版。当前 CAD 和默认标定仍按 C1，采证工具尚不支持 RA053 的 U6，不能套用 C1 的 U11 记录。

| 项目 | 到货后核验 |
| --- | --- |
| 躯干 IMU | 核对 U6 实贴 BMI088、I²C3 物理 3/5 脚及地址 0x19、0x68。胸腔刚性安装后重新标定方向，沿用板载 IMU 方案，无需按鸭子流程轮询 ID 200。 |
| 舵机通信 | 按[ZERO 3W 引脚表](https://docs.radxa.com/zero/zero3/hardware-design/hardware-interface)核对 UART5 M1 的 32 脚 TX、33 脚 RX 和实际设备节点（预期 `/dev/ttyS5`）。图中 U5 的 B 输入只画到 TP8，先向厂商核实量产板如何保证确定电平。 |
| 线序与供电 | 图示 J13/J14 的 1、2、3 脚依次为 DATA、VX5V、GND，与 C1 的 1、3 脚相反。断电量通断，核实 VX5V 输入范围及 5 V 负载能力。19 轴动力独立配电。 |
| 安装 | 索取对应版本 STEP 或量测孔位、板间净高、插座朝向及线束净空，再判断能否沿用胸腔支架。 |

两块板分别保存证据。按各自板型完成核验后，保持运动禁用，先只读单颗舵机，再按 2、6、12、19 轴记录回包超时、丢包和周期耗时。板载 IMU 初始化须单独确认，比较有效新样本频率和样本年龄。15 轴示例不能证明 19 轴通过。

## 显式备选 JoyandAI v1.6

仅在取得当前批次厂方 BOM、可辨顶标和路由证据后，才把板型与标定版本字段 `hat_revision` 同时改为 `JoyandAI Zero_Robot_HAT v1.6`。按实物填写 `Zero_Robot_HAT v1.6` 丝印，核对自己的厂方资料，禁止用 Pollen 或 JoyandAI v1.4 的 BOM 替代。逐板审核和采样规则不变。连接器编号、支架和外参须另行核对。

| 证据 | 能确认的内容 |
| --- | --- |
| [JoyandAI v2.0 装配教程](https://www.makerobots.cn/tutorial/openmicroduck/v2.0/bring-up/assembly)及[接线原图](https://makerobots.oss-cn-shenzhen.aliyuncs.com/images/guides/1796466331370-baxv4t.webp) | 同图可见 JoyandAI、`Zero_Robot_HAT v1.6`、J15 风扇口和 U11。原图 1510×979，以左上角为原点，U11 在约 (695, 341) px，顶标不可辨。按相邻排针间距 2.54 mm 粗估，封装约 4.7×3.2 mm，尺寸不能用于定型。 |
| [物料页](https://www.makerobots.cn/tutorial/openmicroduck/v2.0/bring-up/bom)与[硬件页](https://www.makerobots.cn/product/openmicroduck/hardware) | HAT 的 IMU 用于鸭子头部，另有机身 IMU 供电转接板。ID 200 的 LSM6DSV16X 属于后者。物料表中的 [HAT 缩图](https://www.makerobots.cn/images/openmd/bom/ZeroRobotHAT.png) 丝印为 v1.4。 |
| [OpenMicroDuck 硬件目录](https://github.com/JoyandAI/OpenMicroDuck/tree/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/hardware_spec/hardware)和[架构推测](https://github.com/JoyandAI/OpenMicroDuck/blob/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/docs/architecture.md#L223-L241) | 核查 8 个公开分支，找到的 Zero Robot HAT KiCad 设计为 v1.4，U11 为 BMI088。架构文档讨论原版 Microduck，不能替代 v1.6 生产 BOM。 |
| JoyandAI 运行时的[设备树](https://github.com/JoyandAI/microduck/blob/b74bfde80cd6fd02607234d1d20ebaa34ecd90b8/deploy/audio/i2c3-pihat.dts#L5-L36)、[默认配置](https://github.com/JoyandAI/microduck/blob/b74bfde80cd6fd02607234d1d20ebaa34ecd90b8/deploy/robotd.toml#L15-L48)和[I²C 驱动](https://github.com/JoyandAI/microduck/blob/b74bfde80cd6fd02607234d1d20ebaa34ecd90b8/duck-control/src/imui2c.rs#L1-L12) | I²C3 M0 注释提到休眠的 BMI088。默认读舵机总线 ID 200，另有 I²C4、0x6A 的 LSM6DSV16X 路径。均未限定 v1.6 U11。[镜像发布说明](https://github.com/JoyandAI/openmicroduck_radxa_img/releases/tag/v0.1)也未指明该料号，本项目未刷写镜像。 |

接线原图 SHA-256 为 `b372c97eb3e229ff2c9c3948926e11d53d0538eac5505bc769ac3fdcdf6b5246`。可下载至 `local/` 用 `shasum -a 256` 复核。上游图片和板图未再分发。
