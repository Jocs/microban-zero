# Microban 飞特版离线台架工具

搭配《Microban 飞特版复刻技术方案》第 5–10 节。适用于 Mac、Linux 或 ZERO 上的 Python 3.10+，仅用标准库。工具只读文件，不打开串口和 I²C，不会修改设备、生成控制指令或给舵机上力。压缩包里没有实机校准值、硬件驱动、改造后 CAD 或策略权重。

## 快速检查

解压后在本目录执行以下命令。

```bash
python3 -B -m unittest -v
python3 bench.py geometry
python3 bench.py budget 19
python3 bench.py log example.synthetic.jsonl
cp calibration.template.json my-robot.json
python3 bench.py audit my-robot.json
```

最后一行第一次运行应提示 22 组未填项，退出码 2。请保留原始空模板，逐台复制。已有同名文件时换一个副本名，避免覆盖记录。

| 文件或命令 | 用法 |
|---|---|
| `reference-geometry.json` 与 `geometry` | Microban main 原机的 19 个转动关节、24 个质量项。复算质量约 818.91 g，髋俯仰至膝、膝至踝俯仰的局部距离分别约 62.20、61.73 mm。原点在各自的父坐标系，几何角域不能当实机限位 |
| `joint-crosswalk.json` | 以 Microban 的关节名关联两个项目的硬件 ID。行走索引从 0 开始，头独立。不能据此推断方向、零点、策略输出或批量下发 ID |
| `budget N` | N 为 1–19，假定 1 Mbps 8N1、每机读 15 B 写 7 B、一次同步读写。19 轴的 5.86 ms 仅为理想传输时间。未计换向、应答间隔、调度、推理与 IMU。7.4 V 电流按规格工作点相加，不能代替实测或保护选型 |
| `audit 文件名` | 校验机型、19 轴名称与 ID、18 轴策略顺序、安装矩阵和逐轴字段，要求 `motion_enabled` 始终是 false。单腿或双轴阶段也保留全部 19 行，未装轴留空 |
| `log 文件名` | 对逐周期 JSONL 统计工作时长、实际周期和 IMU 样本年龄的 P50/P95/P99/最大值，同时计数超时、错误及旧样本。百分位为最近秩。只统计本文件中已有数据，无法恢复丢失的记录 |

## 标定字段

- 填入 HAT 版本、IMU 芯片型号、非负整数 I²C 总线号。若使用不同接口，需要调整模板和校验。旋转矩阵 `rotation_body_from_imu` 为从传感器到躯干的 3×3 正交旋转矩阵，行列式 +1。陀螺零偏 `gyro_bias_rad_s` 按传感器坐标填写三个分量。
- 每轴 `fw` 为实际固件版本字符串，`mode` 为核实后的原始模式号。本模板只覆盖 0 和 4，不要求写入或切换模式。将实际单圈零位填到 `zero_tick`（0–4095），`sign` 用 1 或 -1。按模型角填写实测安全区间 `min_deg`、`max_deg` 和正数限速 `max_rate_deg_s`。角度单位为度，速度为度每秒。只覆盖单圈 4096 刻度、无额外传动比的情形，越界拒绝回绕。
- 人工在夹具上确认该轴方向、零点、限位、速度和安全余量后才记 `commissioned` 为 true。不要用单元测试里的合成参数补齐标定。缺少部分字段时可能先报告未填全，补齐后重新检查。
- 退出码 0 表示该命令运行完成，校验时仅表示已通过当前软件检查。1 表示文件、格式或约束错误。2 在 audit 下表示存在未填或未确认项，也可表示命令行参数用法错误。软件检查无法判断实物方向、安装正确性或是否可以使能。

## 日志格式

每行一个 JSON 对象。示例文件 `example.synthetic.jsonl` 全部为合成数据，刻意包含一次工作时间超限、一次总线错误和一个未更新样本，不代表实测性能。实际文件可用 `python3 bench.py log ticks.jsonl` 检查。

| 键 | 定义 |
|---|---|
| start_ms | 单调时钟下每轮开始毫秒数，非负且严格递增 |
| work_ms | 本轮从开始到处理结束的毫秒数，含实际阻塞，不含周期末主动休眠 |
| imu_age_ms | 取观测时减去所用样本的采样时刻，使用同一时基，单位毫秒。若只有接收时刻需单独注明 |
| bus_errors | 本周期新增错误数，非负整数，非累计总数 |
| imu_fresh | 本轮是否拿到新的有效样本，布尔值 |

## 参考与署名

[Rhoban / Marc Duclusaud · Microban URDF](https://github.com/Rhoban/microban/blob/main/src/model/urdf/robot.urdf) © 2026。几何参考为提取后的局部关节参数和质量条目，已换算部分单位并省略其他字段，按 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 提供。关节对照参考 [Rhoban 的常量表](https://github.com/Rhoban/microban/blob/main/src/constants.py) 与 [智伴熊猫 MOZI 部署文档](https://github.com/ZhibanpandaRobot/mozi_runtime/blob/main/docs/en/deployment.md)，为调研时快照。若上游更新，开始装配前逐项比对。
