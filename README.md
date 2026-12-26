# microban-zero

用 Mac 或 Linux CPU 查看 19 轴双足机器人，逐轴检查、运行 [MuJoCo](https://mujoco.org/) 物理仿真，并在 IMU 冻结时复查控制器的每一次输出。基于 [Rhoban Microban](https://github.com/Rhoban/microban) 的独立改型，目标硬件为 Radxa ZERO 3W 1 GB、[Pollen RPI Robot HAT C1](docs/hat.md)（BMI088）和 19 颗飞特 HD-1910-C001。

**目前可复现 M0 离线验收，并可查看[改型装配与打印件](hardware/print/README.md)。** MuJoCo 和训练任务使用[改型 CAD](docs/dynamics.md) 的 40 个结构件和 108 个硬件及线束占位，共享[仿真限位](docs/sweep.md)。质量、惯量和舵机响应为估算值，演示策略为 `MOCK`。没有可用的行走策略，没有实机运动入口。[进度与证据](docs/progress.md) · [设计与上游版本](docs/upstream.md) · [项目目标](MVP.md)

## 在 Mac 和 Linux 上运行

需要 Git、Make 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。macOS 用 Xcode 命令行工具和 `brew install uv` 即可。Debian/Ubuntu 可安装 `git make libgl1 libglfw3` 后安装 uv。首次安装需联网，uv 会选择 Python 3.12。已在项目目录时跳过前两行。

```sh
git clone https://github.com/Jocs/microban-zero.git
cd microban-zero
make setup
make demo
make view
```

`make setup` 按 `uv.lock` 安装到项目内的 `.venv/`，按提交和 SHA-256 核对本地模型。之后 M0 命令可离线运行，无需机器人、权重、PyTorch 或 CUDA。可直接用 `./mb --help`，也可执行 `source .venv/bin/activate` 后使用 `mb`。

**无显示器的 Linux 或完整 CPU 检查**，在 setup 后依次运行

```sh
make lint
make test
make demo
make sim-smoke
make replay
make simulate
./mb replay runs/free/ticks.jsonl
```

| 命令 | 观察结果 |
|---|---|
| `make test` | pytest 检查映射、错误注入、标定、驱动、物理与策略接口。测试只用假设备。 |
| `make demo` | 50 Hz 虚拟时钟，12 秒共 600 帧，模拟总线乱序回包。输出到 `runs/demo/` 下的 `report.html`、`ticks.jsonl` 和 `summary.json`。 |
| `make sim-smoke` | 固定骨盆做 19 个小角度脉冲，另一次释放基座验证重力和双足接触。生成并回读 `runs/sim/scene.xml`，结果在 `runs/sim/summary.json`。 |
| `make replay` | 重新计算所有帧，校验状态、原因、目标和编码。另在内存中改动第 175 帧，必须检出差异。 |
| `make simulate` | 真实 CPU MuJoCo 自由基座、2 ms 步长，共 6,000 步。用仿真反馈执行相同故障脚本，输出 `runs/free/report.html`。 |

报告在运行后生成。Mac 可运行 `open runs/demo/report.html` 或 `open runs/free/report.html`，Linux 桌面使用 `xdg-open`。报告无需服务器。切换关节、拖动时间轴或点击事件，可比较目标与反馈，查看重力投影、样本年龄、状态和工作超时。再次运行会更新默认目录，可用 `./mb demo --out runs/trial` 另存。

## 三维检查

![Mac 上的 MuJoCo 窗口，右膝选中，青色为刚体高亮](docs/images/inspector.png)

*本机实际渲染。模型外形来自 Rhoban / Marc Duclusaud，配色、关节高亮和界面由本项目实现。截图按 CC BY-NC-SA 4.0 提供。*

`make view` 默认固定骨盆，青色标出当前关节所带动的连杆。左上角显示名称、舵机 ID、角度、目标、仿真限位、帧号与状态。鼠标拖动旋转，滚轮缩放。

| 操作 | 作用 |
|---|---|
| I、← / → | 进入逐轴模式，切换所选关节。回放中方向键只改变观察对象。 |
| 空格、句点、R、Esc | 暂停或继续、单步、重置当前仿真、退出。 |
| P | 先核对日志再回放控制输出。默认将模拟总线记录施加到固定骨盆模型。 |
| F | 启动无支撑的自由基座演示，观察浅蹲、指令与故障后的失稳。 |
| 1 / 2 / 3 / 4 | 依次定位到第 175、400、401、405 帧并暂停。回退时从初态重新步进。 |
| K | 键盘模拟。按住 S 浅蹲、W 请求前进、A / D 请求转向，松开停止，C 回中。 |

```sh
./mb view --mode free --at 400
./mb view --mode replay --directory runs/free
./mb run
```

第一条在失效帧暂停，按句点进入锁定。第 400 帧沿用上次目标，禁止新目标。第 401 帧连续两轮失效，锁定并在仿真中禁用执行器。第 405 帧 IMU 恢复，仍然锁定。无支撑时机器人会倒下。仿真禁用不等于实机急停，实机必须独立验证动力切断和看门狗。

`WALK` 表示已接受速度请求。MOCK 仅给出可识别的小幅关节响应。图形界面跟随物理步进，主机繁忙时播放可能变慢。虚拟时间和 Mac 工作耗时都不能作为板端性能依据。

## 3D 打印与装配

[试印包下载](https://github.com/Jocs/microban-zero/raw/main/hardware/print/microban-zero-trial.zip) · [只打印首盘量规](hardware/print/00_gauges_01.3mf) · [分件、装配与改尺寸](hardware/print/README.md) · [参数化源文件](hardware/cad)

解压后打开 `index.html` 即可查看和分解整机。全套 **40 个结构件和 3 个量规**，提供单件 STEP、STL 和分盘 3MF。以 [Microban 原装配 STEP](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad/microban.step) 为底稿，保留原头型、封闭胸壳、四肢和脚底，局部调整 HD-1910-C001 配合面与线窗。ZERO 3W 和 Pollen C1 沿用原前胸四柱竖装。先核孔，再试印单侧踝。

```sh
make cad ARGS=--gauges
make cad ARGS=--fetch
open runs/cad/index.html
```

**打印件仅供断电试装。** 装配查看器保留原范围内的碰撞反例，选带 × 的姿态可定位。MuJoCo 使用收窄后的范围，例如左右膝上限从 1.90 调为 1.24 rad。扫描未覆盖所有组合，不能将仿真角度写入实机标定。

### 从 CAD 复核物理模型

日常查看无需重建。改机械参数时，使用与打印件相同的 `--dimensions`，分别运行 `make dynamics ARGS=--fetch` 和 `make sweep ARGS=--fetch`。前者导出网格、碰撞体和惯量，后者扫描单轴及组合姿态。默认写入 `runs/`，不覆盖仓库内的[已审阅模型](models/cad)。[参数化重建和复核](docs/dynamics.md) · [扫描结果](docs/sweep.md)

要检查自由基座仿真中的实际姿态，先运行 `make simulate`，再运行 `make sweep ARGS="--fetch --feedback runs/free/ticks.jsonl"`。程序用锁定前 401 帧的关节反馈复查 CAD 干涉，结果写入 `runs/free/cad_feedback.json`。这项检查只覆盖采样姿态。

升级后请重新运行 `make demo`、`make simulate` 生成回放。旧日志、旧检查点和旧策略包与新模型不兼容。

## 采购与试装前先核对三项

完成 `make setup` 后运行。首次获取图纸、STEP 和 PCB 需要联网，以后可去掉 `--fetch`。原始文件留在 `local/mech/`。

```sh
make servo-check ARGS=--fetch
make fit-review ARGS=--fetch
make hat-step ARGS=--fetch
make cad ARGS=--fetch
open runs/servo/index.html runs/fit/index.html runs/cad/index.html
```

| 项目 | 如何判断 |
|---|---|
| [HD-1910-C001 舵机](docs/servo.md) | 以 HD 尺寸图定安装孔。STEP 内部名为 HL，24 个孔位已交叉复核。打印 A4 核对页，先量同批两颗，避免按 HL 接线或选螺钉。 |
| [主控与 HAT](docs/cad-torso.md) | 沿用前胸 58 × 23 mm 孔位。试配板间净距 10 mm、J14 预成型短弯线。先核排针插合、焊脚、插头与电池占位，重测 IMU 安装方向。`make mount` 仅复现旧背板方案。 |
| [板载 IMU](docs/hat.md) | 核对 `ASE01187-C1` 和 U11 BMI088。用 `./mb imu identify local/hat/board.json --template` 新建待填记录。D1 的 U12 需要另一驱动，当前拒绝。 |

**先买两轴台架用量。** [fanhao375 的首台记录与接线模型所用板号不同](docs/fanhao.md)。请卖家提供当批 C1 正反面和 U11 近照，核对 R33 贴装、排针高度和转接线两端针序。准备 ZERO 3W 1 GB、64 GB TF、C1 各一，同批 HD-1910-C001 两颗、限流电源和独立急停。HAT 刚性固定在躯干，暂不买独立 IMU。

**接线注意**　C1 的 J13/J14 共用一路三针 TTL，J3/J11 为四针 RS485。三针口的 +BATT 与降压输入相连，禁止经 HAT 给 19 轴分配动力。先做[断电导通和分支保护检查](docs/hardware.md#接线核查表)。供电和承力仍待实物验证。

## 从离线验证到装机

1. [机械与接线](docs/hardware.md) · `make ankle` 生成左踝试装草模，`open runs/ankle/index.html` 查看。首次需要下载独立几何依赖。缺少实物尺寸时禁止投产。
2. [板端诊断与逐机标定](docs/diagnostics.md) · `./mb doctor` 只检查软件。运行 `./mb calibrate audit configs/calibration.template.json` 应返回 2。实测记录另存到 `local/`，保留空模板。只有确认芯片、固件和引脚后再按指南进行台架检查。
3. [训练和策略导出](docs/training.md) · `make train-smoke` 检查任务，`make export` 默认生成测试网络。显式给定本项目检查点才导出 PPO。`make sim-accept` 执行 30 组完整动作验收，任何未达标工况都保留并返回非零。
4. **部署与实机验收尚未开放。** 目前 `mb run` 仅支持仿真。CPU 上的小样本优化、固定骨盆动作、影子推理均不能授权运动。必须先完成实物标定、受保护台架和独立仿真验收。

## 代码和许可

- [关节表](configs/joints.json)定义 19 轴映射、限速和扫描范围。运行时按[扫描清单](models/cad/sweep.json)收窄仿真角域。前 18 个对应策略，头部 ID 51 独立保持。内部使用 m、s、rad，躯干坐标前左上。
- [控制逻辑](src/mb/control.py)由模拟、物理和回放共享。[策略接口](src/mb/policy.py)固定 FP32、batch 1、63 输入、18 输出。[测试](tests/)和 [CPU 工作流](.github/workflows/cpu.yml)不接触硬件。
- [软件 GPL v3](LICENSE)。机械派生资料适用 CC BY-NC-SA 4.0。上游资产、第三方许可和修改范围见[来源说明](docs/upstream.md)。请勿提交私有标定、下载的模型、检查点及原始运行目录。
