# HAT 板载 IMU 核验

**JoyandAI Zero Robot HAT v1.6 的 U11 型号仍待确认。** 官方接线图显示 U11 位置已装芯片，物料页写有板载 IMU。现有依据支持先核查 BMI088，但不能据此直接初始化。采购前索取当前批次的 U11 料号、顶标近照、I²C 选址和 40 针走线。供应商无法提供时，可选下述有生产文件的 Pollen C1。

## 区分版本和传感器

| 证据 | 能确认的内容 |
| --- | --- |
| [JoyandAI v2.0 装配教程](https://www.makerobots.cn/tutorial/openmicroduck/v2.0/bring-up/assembly)及[接线原图](https://makerobots.oss-cn-shenzhen.aliyuncs.com/images/guides/1796466331370-baxv4t.webp) | 同图可见 JoyandAI、`Zero_Robot_HAT v1.6`、J15 风扇口和 U11。原图 1510×979，以左上角为原点，U11 在约 (695, 341) px，顶标不可辨。按相邻排针间距 2.54 mm 粗估，封装约 4.7×3.2 mm，尺寸不能用于定型。 |
| [物料页](https://www.makerobots.cn/tutorial/openmicroduck/v2.0/bring-up/bom)与[硬件页](https://www.makerobots.cn/product/openmicroduck/hardware) | HAT 的 IMU 用于鸭子头部，另有机身 IMU 供电转接板。ID 200 的 LSM6DSV16X 属于后者。物料表中的 [HAT 缩图](https://www.makerobots.cn/images/openmd/bom/ZeroRobotHAT.png) 丝印为 v1.4。 |
| [OpenMicroDuck 硬件目录](https://github.com/JoyandAI/OpenMicroDuck/tree/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/hardware_spec/hardware)和[架构推测](https://github.com/JoyandAI/OpenMicroDuck/blob/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/docs/architecture.md#L223-L241) | 核查 8 个公开分支，找到的 Zero Robot HAT KiCad 设计为 v1.4，U11 为 BMI088。架构文档讨论原版 Microduck，不能替代 v1.6 生产 BOM。 |
| JoyandAI 运行时的[设备树](https://github.com/JoyandAI/microduck/blob/b74bfde80cd6fd02607234d1d20ebaa34ecd90b8/deploy/audio/i2c3-pihat.dts#L5-L36)、[默认配置](https://github.com/JoyandAI/microduck/blob/b74bfde80cd6fd02607234d1d20ebaa34ecd90b8/deploy/robotd.toml#L15-L48)和[I²C 驱动](https://github.com/JoyandAI/microduck/blob/b74bfde80cd6fd02607234d1d20ebaa34ecd90b8/duck-control/src/imui2c.rs#L1-L12) | I²C3 M0 注释提到休眠的 BMI088。默认读舵机总线 ID 200，另有 I²C4、0x6A 的 LSM6DSV16X 路径。均未限定 v1.6 U11。[镜像发布说明](https://github.com/JoyandAI/openmicroduck_radxa_img/releases/tag/v0.1)也未指明该料号，本项目未刷写镜像。 |

接线原图 SHA-256 为 `b372c97eb3e229ff2c9c3948926e11d53d0538eac5505bc769ac3fdcdf6b5246`。可下载至 `local/` 用 `shasum -a 256` 复核。上游图片和板图未再分发。

## 备选 Pollen C1

[Pollen 生产 BOM 第 39 行](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_BOM.csv#L39)列 U11 为 BMI088，料号 C194919，数量 1。[贴片坐标第 110 行](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_POS.csv#L110)有 U11 顶层 90°。[原理图第 5 页](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_SCH.pdf)标出 0x19、0x68。[PCB](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/elec_RPI_Robot_HAT.kicad_pcb)中 U11.8、.9 分别接 J4.5、.3，R14 拉高 SDO1，R15 拉低 SDO2。生产文件表明设计要求贴装，采购时仍须逐板确认。

**不能按 JoyandAI 图直连飞特。** C1 的 J3/J11 为四针 RS-485，J13/J14 为三针 JST EH 2.50 mm TTL。按[上游说明](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9#readme)与原理图第 4 页另核转接线、极性、半双工方向控制和防回灌。19 轴动力单独分支保护。两款板装入本项目后均须刚性固定在胸腔，重测 IMU 到机身的旋转。

## 逐板采证

1. 运行 `./mb imu identify local/hat/board.json --template`。每块板单独建目录，填写 `unit`、`operator` 和 `board`。板名只接受 `JoyandAI Zero_Robot_HAT v1.6` 或 `Pollen RPI_Robot_HAT C1`。把本机板照、U11 微距图和对应 BOM 放入该目录，在 `board_photo`、`u11_photo`、`bom_file` 填相对路径。照片用 PNG、JPEG 或 WebP。C1 使用固定版本的[原始 CSV](https://raw.githubusercontent.com/pollen-robotics/elec_RPI_Robot_HAT/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_BOM.csv)，保持字节不变。JoyandAI 须人工核对当前批次的厂方文件，不能用旧版或 C1 的 BOM 代替。
2. 照实填写 `bom_u11` 和 `u11_first_line`。[Bosch BMI088 手册 1.9 第 57 页](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmi088-ds001.pdf#page=57)表 16 的量产件首行为 `365`，其后是日期码和批次信息。顶标不清、工程样片、料号非 `BMI088` 或与 BOM 不符均停止。
3. 断电核对 SDA、SCL、片选及地址绑位，记录 `route`、Linux 实际 `bus` 并确认 `routing_verified`。核对[瑞莎接口](https://docs.radxa.com/zero/zero3/hardware-design/hardware-interface)和运行中的设备树，注意 I²C3 M0 可能与 FUSB302 的 M1 冲突。隔离外接 IMU，仅逻辑供电，确认 `external_imus_disconnected` 和 `logic_only`。不扫描、不切换设备树。

以下 `/dev/i2c-3` 仅为示例。第一条在 Linux 逐板采证，第二条可在 Mac 离线复核。只有现场确认板卡未更换且证据匹配后才执行第三条，它会重新双读并初始化易失寄存器。

```sh
./mb imu identify local/hat/board.json --bus /dev/i2c-3 --output local/hat/id.json
./mb imu identify local/hat/board.json --evidence local/hat/id.json
./mb imu bench --driver bmi088 --bus /dev/i2c-3 --seconds 60 \
  --board local/hat/board.json --evidence local/hat/id.json
```

`identify` 单独给板卡记录只校验附件，未读设备时显示 `NOT_RUN`。采证只读 0x19 和 0x68 的 0x00，应分别为 0x1E、0x0F（手册第 26、37 页）。任一 NACK 或值不符均保存实际结果，返回非零，禁止改用其他地址或驱动。原始读数、UTC 时间、逐板记录和附件 SHA-256 保存在新文件，拒绝覆盖。`MATCH` 仅表示该份记录与双读一致。程序不能鉴别照片内容、厂方文件真伪或人员签名，无法证明整批板型、安装方向、频率或运动安全。换板、改线或换系统后重新采证。

## 复算板框和插座避让

运行 `make fit-review ARGS="--fetch --c1"`，打开 `runs/fit/index.html` 第 04 图。原始数值在 `summary.json` 的 `hat_v16_photo` 和 `pollen_c1`。省略 `--c1` 仅复核 JoyandAI。上游 PCB 与生产数据保存在 `local/mech/`，来源见[哈希清单](../hardware/sources.json)。

- **v1.6 照片估位**　[标注点](../hardware/hat_review.py)取自上述原图。假定四孔距 58 × 23 mm，用四点透视变换将原图右、下映射到板孔中心坐标的 +Y、+Z。按 19 个间隔反算排针节距约 2.52 mm，可粗查比例。器件有高度，投影边界存在视差，不能确认封装或制造尺寸。J13 靠近孔位且超出板边，J15 紧挨 J3。已调整[背板方案](mount.md)的支柱和线束。
- **C1 生产设计**　锁定的 KiCad 文件中，板框、四孔尺寸和 U11 平面位置与 v1.4 一致。按 F.Fab 插座本体投影，J13、J14 距最近的 Ø5 螺钉头边缘只有 0.555、1.239 mm。该角由下方支承。C1 不能沿用 v1.6 的出线点，三针 TTL 插头与线束、四针插座避让和转接线须独立核实，当前不作装机放行。
