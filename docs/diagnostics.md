# M1 诊断与逐机标定

本阶段在 macOS 上用伪串口和伪 I²C 做离线测试。下文的设备路径是 Linux 示例。[首次裸板验证](progress.md#2026-12-30-zero-3w-裸板记录)发现 ttyS2 被控制台占用，且没有 /dev/i2c-3。默认测试不触碰设备，任何诊断结果都不能使能电机。

## 无设备复现

在仓库根目录完成 `make setup` 后，使用项目虚拟环境。

```sh
source .venv/bin/activate
python -m pytest -q tests/test_diagnostics*.py tests/test_hat.py
mb doctor
mb calibrate audit configs/calibration.template.json
```

最后一条预期退出码 2。空模板没有实测值。缺少必填参数也只显示帮助并返回 2。设备读写异常、数据错误或命令失败返回非零。定时采样和串口读取命令接受 `--output 新文件.jsonl`，默认在 `runs/diagnostics/` 保存原始记录及同名 `.summary.json`。摘要中的 `CAPTURED` 仅表示完成采集。观察串口数据时保留 `tx` 和 `rx` 十六进制包及单调时间戳，失败时检查 `valid` 和摘要中的 `reason`。

## 使用中控台

要在电脑上访问独立模拟板或 ZERO，先看[板端诊断版指南](deployment.md)。选择 `--board-sim` 或 `--board` 后，使用「ZERO 3W · 只读诊断」卡片。此时禁用同一中控里的本机设备任务，板端读取记录不自动填入标定档案。

以下步骤适用于本机台架。在根目录运行 `make console`，打开[台架与标定](http://127.0.0.1:7819/#bench)。默认可在无设备时保存草稿、复核已有附件和计算夹具偏差。训练和实时仿真期间暂停标定保存与台架任务。请在「训练」停止并保存当前实验，或在「操控」放弃控制、等待停步并结束仿真。

1. 输入本机档案名，点「新建或打开」。中控优先读 `local/<档案名>/draft.json`，否则读同目录下的 `calibration.json`。两者都不存在时显示 v2 空模板。初次保存才写草稿，已有 `calibration.json` 保持原样。档案名不能占用 `assets`、`browser`、`lab` 和 `training` 目录。板卡路径和附件应在对应的档案目录内。
2. 在「板卡与设备」保存已核对的设备节点。可生成 `hat/board.json` 空模板，按[逐板采证](hat.md#逐板采证)在本机补齐记录、板照与 BOM。设备须接在运行中控服务的主机上。预构建页面可在 Linux 主机用 `./mb console` 启动。选择诊断后核对档案、节点和具体任务，在 60 秒内确认本次操作。确认仅用一次，更改档案或参数须重新核对。舵机只读指定 ID。BMI088 静态或夹具采样会初始化易失寄存器，必须先核验 C1 和双读证据。
3. 「IMU 台架」将每次采集原件放入 `runs/diagnostics/`，成功的夹具记录另存为 `local/<档案名>/poses/<板卡绑定摘要>/<姿态>.jsonl` 供复核。中控台按总线、板号、版本、板卡文件路径及双读凭据路径和摘要区分样本。组别与下文 `imu verify` 一致。更换板卡或重装后，按新装配新建档案，重新采证，勿复用旧姿态。
4. 逐轴录入实测值，每次核对差异再保存。手工确认复核人，未签核的修改不会保留旧签名。「审计与版本」按 2、6、12、19 轴显示缺项。保存历史为 `revision-<摘要>.json`，本级通过后人工确认生成 `reviewed-<范围>-<摘要>.json`，复核版独立留存。`active-reviews.json` 记录当前生效的复核范围，恢复历史版本后须重新确认。
5. 影子采集要求整机已复核且当前附件仍通过审计、PPO 导出兼容、现场确认支撑与断扭矩。仅支持 50 帧短采集或 30,001 帧长采集。所有记录保留 `motion_enabled=false`。真实采集、时序与安全验证见[进度](progress.md#本地中控台)。

## 核对板卡，再读 IMU

1. 断电核对板号、芯片丝印、线序和逻辑电源，确认防回灌、硬件急停与承重夹具。先只给逻辑部分供电。记录 10 次冷启动，按[瑞莎引脚说明](https://docs.radxa.com/zero/zero3/hardware-design/hardware-interface)核对实际设备树。逐项排查 UART2 的引导输出、console、serial-getty 和其他总线进程。I²C3 M0 的物理 3/5 脚可能与 M1 的 FUSB302 共用控制器。不要直接套用其他镜像或设备树。
2. `mb doctor --bus /dev/i2c-3 --port /dev/ttyS2` 查看软件版本、内核命令行及指定节点权限。它不打开设备、不更改系统，仍须实测启动电平和换向。
3. 默认板型为 Pollen RPI Robot HAT C1。用 `mb imu identify local/hat/board.json --template` 生成待填记录。先按[逐板采证说明](hat.md)核对 ASE01187-C1 丝印、生产 BOM、板照、U11 顶标、针脚与路由，再用 `mb imu identify local/hat/board.json --bus /dev/i2c-3 --output local/hat/id.json` 采证。Pollen D1 使用不同传感器，禁止套用。JoyandAI v1.6 只接受显式选择及独立材料。通用命令 `mb imu probe --bus /dev/i2c-3` 只读 0x19、0x68 的 0x00，预期 0x1E、0x0F，不能替代逐板采证。
4. 证据匹配后执行 `mb imu bench --driver bmi088 --bus /dev/i2c-3 --board local/hat/board.json --evidence local/hat/id.json --seconds 60`。两个证据参数均必填。写入前重新双读，身份失配立即停止。此命令会初始化传感器易失寄存器，设置 100 Hz、±3 g、±500°/s，回读确认。静置记录零偏候选、噪声及首尾温差和角速度漂移。加速度 DRDY 和陀螺 FIFO 同时有数据才计新帧。检查 `fresh_hz`、无新样本轮询数、丢帧、溢出和间隔分位数。时间取主机读开始和接收时刻，未确定芯片实际采样与滤波延迟。错误、短读或丢帧需排查再测。

### 六面与独立复查

逐次运行上述 `bench`，用 `--output local/poses/posx.jsonl` 指定文件名，每组至少 100 个新样本。机身 x 朝前、y 朝左、z 朝上。

| 文件名（省略 .jsonl） | 对应姿态或动作 |
| --- | --- |
| posx、posy、posz、negx、negy、negz | 各轴正端或负端竖直朝上，按静止比力标记。直立为 posz |
| tiltx、tilty | 比力沿 (x+z) 或 (y+z) 的单位向量，各倾斜 45° |
| turnx、turny、turnz | 采集期间从静止开始，绕对应机身轴按右手方向缓转 +90° 并停稳 |

运行 `mb imu verify local/poses`。六面拟合偏置、比例和传感器到机身的旋转，独立检查两个斜面及三段陀螺积分。工程筛查值为矢量 RMS ≤0.01 g、每次积分误差 ≤5°。标定结果仅作人工复测候选。影子推理对重力方向做互补滤波，直立时为 (0,0,−1)，不提供绝对航向。

## 只读舵机与分段标定

确认限流、断电检查与夹具后，先单独接一颗已知 ID 的舵机。实际 ID 由实物决定，禁止猜测或扫描。若总线不支持自动换向、已被占用或仍有启动杂讯，先排除问题。

```sh
mb bus inspect --port /dev/ttyS2 --ids 15
# 分别单独复核唯一 ID 和同步读支持后，才执行多轴反馈读取
mb bus inspect --port /dev/ttyS2 --ids 15,16 --confirmed-unique
```

FT-SCS 采用 1 Mbps、8N1。仅构造 READ 和 SYNC_READ，单播读取地址 0–33、38–40、48–52，反馈块为 56–70。核对型号代码、固件、主副 ID、偏移、位置范围、模式、保护位、供电、温度和反馈。候选 HLS 小端解析中速度和电流使用位 15 表示方向，负载使用位 10。速度单位 0.732 rpm、电流单位 6.5 mA 都需逐批验证。乱序按 ID 重组，重号、缺包、残包、错误位或校验异常拒绝整轮。两台同号设备可能重叠回复，单靠软件无法证明唯一性。

离线排查换向时，使用 `mb bus trace local/analyzer.jsonl`。每行一整帧，`direction` 为主机视角 `tx` 或 `rx`，`start_us`、`end_us` 为同一时间基准的起止微秒，`hex` 为包含帧头和校验和的十六进制字符串。该输入须来自逻辑分析仪或合成测试，区别于主机的事务日志。检查 1 Mbps 下的线时、方向重叠、同步读缺轴、校验和及同步写 ID 和单圈位置，汇总方向切换间隔。它不会发送字节，也不能据此确认地址 44 的固件语义或电平质量。

将 [v2 空模板](../configs/calibration.template.json) 复制为 `local/robot.json`。`hat_revision` 默认 `Pollen RPI_Robot_HAT C1`，仅表示预选板型。按以下关系填写。旧版缺少逐板证据，须重新核对。

| 标定字段 | 取值依据 |
| --- | --- |
| `hat_unit`、`bus`、`hat_revision` | 必须分别等于 `board.json` 的 `unit`、`bus`、`board` |
| `hat_board`、`hat_evidence` | 相对于标定文件的 `hat/board.json`、`hat/id.json`，附件保留在记录目录内 |
| `hat_evidence_sha256` | `shasum -a 256 local/hat/id.json` 的 64 位小写摘要。更换双读文件后重新核对标定 |
| `imu.driver`、`imu.verified_by` | 双读通过且完成独立复测后填写 `bmi088` 与复核人 |

记录 `calibration_version` 和实测 IMU 外参。`source` 仅在取得实测值后填 `measured`。保留 19 个关节键，未装轴留空。对照 `configs/joints.json` 实测每轴 ID、`firmware` 和 `model_code` 字符串、位置模式及偏移。记录夹具零位、已知非零角 `fixture_rad` 与 `fixture_tick`、方向、安全角域和限速。只支持单圈 4096 刻度直驱，角度用 rad、限速用 rad/s，夹具换算误差 ≤1 tick。禁止取模或重复扣除固件偏移。实测内存表、同步读与人工签核字段分别确认，保持 `motion_enabled=false`。

`mb calibrate audit local/robot.json --scope left_ankle` 检查左踝。按 `left_leg`、`legs`、`all` 逐级复核。子装配通过不能解锁整机。任何阶段仍需人工确认机械限位、断电及看门狗，软件无法验证签名真实性。

## 影子推理

完整标定需显式给出 `port` 和 `bus`。先完成独立 BMI088 台架初始化并退出，保持逻辑供电。在确认整机断扭矩且受支撑、无其他进程访问设备后，才可使用通过核查的兼容 PPO 包运行 `mb shadow --profile local/robot.json --policy local/policy --frames 50`。当前没有这样的实机策略，禁止用 MOCK 替代。

在打开设备前，`doctor --profile`、`calibrate audit` 和 `shadow` 均复核板型、板号、总线、附件及双读凭据。影子模式在发送首个舵机读包前重新核对加速度计与陀螺仪 ID。程序另要求 `verification.json` 与策略文件哈希相符，包含检查点摘要与训练器、ONNX 数值误差，且误差均小于 1e-4。它只核对导出一致性，不能证明模型来自可信来源或机器人会行走。启动逐轴复核型号代码、固件、模式、偏移、分辨率、角域、扭矩状态及 IMU 配置。影子模式只读、零速请求，记录原始包、观测、实际反馈、推理耗时、限幅结果及候选 tick。缺少保护阈值、无新数据、超时、报警、电压/温度/电流超过寄存器阈值、角度越界或配置不符即退出，不发送运动、扭矩、校准或 EEPROM 写包。没有实测依据时仅保留诊断功能，不实现跨固件通用写入。

## 离线整理台架证据

用下面的命令汇总已取得的记录。每个输入都可独立使用，缺少的阶段显示 `NOT_RUN`。保留原始波形、标定版本、测试条件和人工签核。将各阶段的文件放在同一台机器对应的 `local/` 子目录。

```sh
PYTHONPATH=src python -m mb.diagnostics.evidence --source measured \
  --boots local/boots.csv --ankle local/ankle.csv --power local/power.csv \
  --shadow local/shadow.jsonl --loaded local/loaded.jsonl \
  --out runs/bench/review.json
```

输入 CSV 用 UTF-8，首行为下列表头。检查项填 1 表示通过、0 表示失败，`number` 为唯一非负编号，`errors` 为该轮新增错误数。

- 冷启动 `number,logic_only,boot_ok,imu_ok,uart_clean,errors`。逐次记录仅逻辑供电启动、IMU 识别与 UART 无干扰，至少 10 次。
- 左踝 `number,pitch_cycle_ok,roll_cycle_ok,no_pinch,no_looseness,errors`。每行对应俯仰、侧摆都完成的一轮小幅往复，至少 100 轮。
- 电气 `time_ms,logic_v,source_v,far_v,brake_peak_v,connector_before_c,connector_c,servo_c`。同一工况下记录主控电压、动力源电压、最远端电压、制动峰值、接头初温与当前温度、舵机温度。计算源端减末端、制动峰值减源端和接头温升的范围。MVP 没有给出跨批次电气合格阈值，保留 `BLOCKED` 待人工核对。

影子与支撑带载分别提供连续 JSONL。每帧包含 `frame`、`start_ms`、`work_ms`、`infer_ms`、`imu_age_ms`、`imu_fresh`、`bus_errors`、`age_source` 及 `imu.seq`。序号应按每个有效新样本递增。时长取首末帧起点之差，50 Hz 时至少 30001 帧覆盖 600 s。仅有接收时刻时保留 `age_source=receive`，不能改填 `sample`。当前影子日志属于此情况。

按 MVP §4 和 §5 统计 50/100 Hz 目标、缺帧、间隔 ≥40 ms、工作 ≥20 ms、错误和旧样本。最近秩 P99 界限为工作 <15 ms、推理 <4 ms、采样年龄 <20 ms。记录不足、频率低于目标或异常待查时保留 `BLOCKED`，已确认超限或旧样本标记 `FAIL`。任一已提供项目受阻或失败退出 2。来源默认 `unverified`，合成数据指定 `--source synthetic`。单项 `PASS` 只描述文件中的数值，工具不能证明实机运行、热降频、持续换页或独立急停是否合格，整机验收始终不予放行。

## 上游核查记录

下列版本仅用于核对接口与差异。诊断模块独立编写，未打包上游程序、板图、手册或权重。

| 固定版本 | 复核内容与许可 |
| --- | --- |
| [JoyandAI/OpenMicroDuck](https://github.com/JoyandAI/OpenMicroDuck/tree/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc) | `hardware_spec/hardware` 中 v1.4 PCB 的 U11 为 BMI088，SCL/SDA 连到 IO_03/IO_02。`docs/README.md` 的身体 IMU 为 ID 200，本机不采用。软件 Apache-2.0，硬件图纸 CC BY-NC-SA 4.0 |
| [Pollen C1](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production) 和 [设备树](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/deploy/audio/i2c3-pihat.dts) | C1 BOM 的 U11 为 BMI088，I²C3 M0 参考频率 400 kHz。两仓 Apache-2.0 |
| [Pollen BMI088 Rust](https://github.com/pollen-robotics/bmi088-rs/blob/bd113f317b14923f50f9a12a06678fe162b7fe06/src/lib.rs) | 对照默认量程及采样率。该提交未见明确许可，不复制代码 |
| [Bosch SensorAPI](https://github.com/boschsensortec/BMI08x_SensorAPI/tree/c1ed227e7bb7da1fa600bbd4e5c82d0da1eb416a) 与 [BMI088 手册 1.9](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmi088-ds001.pdf) | 代码 BSD-3-Clause，核对 `bmi08g.c` FIFO 位掩码和三轴帧格式。手册 §4.7、§4.9、§5 的 DRDY、FIFO、温度、读写等待 |
| [MOZI runtime](https://github.com/ZhibanpandaRobot/mozi_runtime/tree/3481a9da176d7b10b8ef93d1e1eb0765b8b75cde) | GPLv3。核对 `sketch/feetech_bus.h`、`servo_feedback_guard.h`、`python/mozi/imu.py` 的有界收包、连续缺轴与融合思路。不复用增益写入或机身外参 |
| [FEETECH](https://github.com/ftservo/ftservo-wiki/blob/5637b7985bffb9baa3cda9d0f266be9c1714eb84/docs/products/models/hd-1910-c001/software.md) 与 [陆吾资料](https://wiki.xgorobot.com/kb/common-resources/res_zh_servo_hd1910) | 飞特公开型号页未确认内存表版本。交叉查阅 FT-SCS 和 HLS 2026-12-02 表，手册未作为开源代码分发。A/0 提及模式 4，HLS 地址 33 枚举只到 3。44 的电流/力矩语义与其他机型存在差异，不能按候选表下发 |

下载核验 SHA-256。 [HLS](https://wiki.xgorobot.com/uploads/downloads/hardware/actuators/HLS_HD-1910_Memory_Table_v2026.12.02_zh.pdf) 为 `185ee32e38df2f5c28a314ea0f6dab539c9366f20807b20d43ee8be066ff2080`，[FT-SCS](https://wiki.xgorobot.com/uploads/downloads/hardware/actuators/SCS_Serial_Bus_Servo_Protocol_v2026.12.02_zh.pdf) 为 `a88a07f77827b2320e42f1297f2386e59d5a669b10fb380af2331b16a7c75131`。
