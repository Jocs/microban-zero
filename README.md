# Microban Zero · 19 自由度双足人形机器人

[![CPU 自动验证](https://github.com/Jocs/microban-zero/actions/workflows/cpu.yml/badge.svg?branch=main)](https://github.com/Jocs/microban-zero/actions/workflows/cpu.yml)
[复刻进度](docs/progress.md) · [本地中控台](docs/console.md) · [本地训练台](docs/lab.md) · [下载试装包](https://github.com/Jocs/microban-zero/raw/main/hardware/print/microban-zero-trial.zip) · [打印与装配](hardware/print/README.md) · [项目目标](MVP.md)

Microban Zero 是一款可 3D 打印的双足人形机器人，独立复刻自 [Rhoban Microban](https://github.com/Rhoban/microban)。我们保留原机的头型、胸壳、四肢比例和 19 条关节轴线，只为飞特 HD-1910-C001、瑞莎 ZERO 3W 和 Pollen C1 的安装与走线做局部修改。[改型 CAD](models/cad/parts.json) 零位高度约 **32.7 cm**，整机估算质量约 **892 g**。

**M0 离线演示已完成，正在准备 M1 量规试印和左踝试装。** 你可以在电脑上分解模型、逐轴检查运动、观察浅蹲和故障保护。M2 步态尚未通过仿真验收，M3 [板端诊断包](docs/deployment.md)已在未接 HAT 的 ZERO 3W 上完成首次部署。[查看各阶段已完成和待完成的工作](docs/progress.md)

| [CAD 装配查看器](hardware/print/README.md) | [MuJoCo 物理仿真](docs/dynamics.md) |
|:---:|:---:|
| <img src="hardware/print/assembly.png" width="430" alt="改型 CAD 的零位装配，可隔离零件、分解和检查干涉"> | <img src="docs/images/inspector.png" width="430" alt="Mac 上的 MuJoCo 逐轴检查，青色高亮右膝带动的连杆"> |
| 查看 40 个结构件及硬件占位 | 检查关节角、目标值与仿真限位 |

## 快速开始

**查看装配**　下载[试装包](https://github.com/Jocs/microban-zero/raw/main/hardware/print/microban-zero-trial.zip)，完整解压后用浏览器打开 `index.html`。拖动旋转，滚轮缩放，选择零件后可单独查看。无需安装 Python。

**运行仿真**　在 Mac 或 Linux 上准备 Git、Make 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。macOS 安装 Xcode 命令行工具后可用 `brew install uv`。Debian / Ubuntu 还需 `libgl1` 和 `libglfw3`。

```sh
git clone https://github.com/Jocs/microban-zero.git
cd microban-zero
make setup
make view
```

首次安装需要联网，`make setup` 会用 Python 3.12 创建 `.venv/`、安装锁定的依赖并校验模型。后续演示可离线运行，无需机器人或训练 GPU。没有图形桌面时，用下方的 `make sim-smoke` 和 `make simulate` 代替 `make view`。

### 打开本地中控台

完成 `make setup` 后，日常只需在仓库根目录运行一个命令。

```sh
make console
```

打开终端打印的地址，默认是 [http://127.0.0.1:7819/](http://127.0.0.1:7819/)。总览、台架与标定、仿真操控、[训练](http://127.0.0.1:7819/#lab)和日志回放共用这个服务。原来的 `make lab` 已合并到 `make console`。默认端口被占用时会另选空闲端口。

第一次构建需要 Node.js 20.19+（20.x）或 22.12+ 和 npm。已构建的页面可用 `./mb console` 直接离线启动。服务仅监听本机，按 `Ctrl+C` 退出。

[![中控台显示第 175 帧的 MuJoCo 浅蹲、右膝反馈和目标曲线](docs/images/console.png)](docs/console.md#3-操作者从哪里开始)

- **回看故障**　没有记录时点「生成 MuJoCo 演示」。在「日志与回放」点第 400 帧，按右方向键看第 401 帧的锁定，再点第 405 帧检查供数恢复。点「开始复算」可验证原始日志和副本中的差异。
- **试操控**　在「操控」启动固定基座仿真，依次申请控制、使能仿真，按住 `S` 浅蹲，松手停步。`W`、`A`、`D` 用于检查速度请求。演示策略为 `MOCK`，实机运动未开放。
- **准备标定**　在「台架与标定」选择左踝，查看 ID 15、16 的缺项。零位和正方向只在屏幕上展示。设备默认锁定，诊断需按次确认。实测、签核和台架访问见[逐机标定](docs/diagnostics.md#使用中控台)。

仅查看已有记录可执行 `./mb console --read-only`。有关前端开发、浏览器测试和数据目录，见[中控台使用说明](docs/console.md#3-操作者从哪里开始)。

### 没有 HAT 时试用板端诊断

```sh
make board-check
make board-sim
make console ARGS="--bench --board-sim runs/board/sim"
```

第一条命令自动验证缺板、正常回包、IMU 不符和舵机坏包。后两条启动模拟板和中控，点「读取板端状态」查看缺板原因。切换场景、读取指定舵机和导出记录见[板端诊断版指南](docs/deployment.md)。退出中控后用 `make board-stop ARGS="--sim runs/board/sim"` 停止模拟板。所有模拟记录均与实机标定分开。

### 在 Mac 上编辑和训练浅蹲

首次训练前执行一次 `make lab-setup` 安装独立的 CPU 训练环境。中控台已经打开时，可在另一个终端安装，然后在「训练」页点「重新检查」。以后只需 `make console`。未安装训练环境也可编辑、试跑和回放。

先结束实时仿真或台架任务。进入「训练」，点「打开浅蹲示例」，将第 85 帧拖到第 95 帧，点「保存新版本」和「物理试跑」。在第 75 帧查看右膝目标与反馈，再点「训练此动作」。训练结束后选「对比无修正版本」。流程与结果判读见[训练台指南](docs/lab.md)和[本机验证报告](docs/lab-validation.md)。

训练台只运行离线仿真。飞特舵机参数仍为估算，完成训练或短测不授予实机权限。切换页面或关闭浏览器会保留后台任务，点击「停止并保存」可结束训练并保存最后一轮。

### 在三维窗口里试一遍

1. **检查关节**　默认固定骨盆，按 `←` / `→` 切换关节。青色标出运动部件，左上角显示舵机 ID、反馈角和目标角。按 `I` 返回逐轴检查。
2. **观察浅蹲**　按 `F` 让机器人在重力下自由站立，按 `1` 停在第 175 帧。用鼠标拖动和滚轮观察双膝与脚底。
3. **复现 IMU 冻结**　按 `2` 跳到第 400 帧，控制器停止发送新目标。按句点单步到第 401 帧，执行器被禁用。按 `4` 查看第 405 帧，数据已恢复，故障仍锁定。按空格继续，可看到机器人失去支撑后倾倒。

| 其他按键 | 功能 |
|---|---|
| `空格` / `.` / `R` / `Esc` | 暂停或继续、单步、重置、退出 |
| `1` / `2` / `3` / `4` | 定位到浅蹲、样本过期、故障锁定、恢复供数 |
| `P` | 校验并回放日志，默认读取 `runs/demo/` |
| `K` | 键盘模拟。按住 `S` 浅蹲，`W` 请求前进，`A` / `D` 请求转向，松开停止，`C` 回中 |

`./mb run` 只启动键盘仿真，不能驱动实机。演示使用 `MOCK` 测试策略，`WALK` 表示控制器收到速度请求。[独立仿真验收](docs/progress.md#m2-步态训练与仿真验收)中，当前策略的前进和转向均未达标。

### 运行测试和回放

在仓库根目录执行。两种演示都运行 600 个控制周期，故障按预期触发才算通过。

```sh
make lint
make test
make demo
make replay
make sim-smoke
make simulate
./mb replay runs/free/ticks.jsonl
```

| 想检查什么 | 如何看结果 |
|---|---|
| 模拟总线、IMU 和控制逻辑 | `make demo` 生成 `runs/demo/report.html`。切换关节、拖动时间轴，对照目标与反馈。 |
| 关节方向、重力和接触 | `make sim-smoke` 逐轴施加小幅目标，再释放基座检查双足触地。模型和摘要在 `runs/sim/`。 |
| 自由基座物理仿真 | `make simulate` 用 MuJoCo 推进 6,000 步。打开 `runs/free/report.html`，或运行 `./mb view --mode replay --directory runs/free`。 |
| 控制输出能否复现 | `make replay` 默认重算模拟总线日志。最后一条命令重算物理日志。两次都应检出对第 175 帧的故意改动。 |

Mac 可用 `open runs/free/report.html`，Linux 桌面可用 `xdg-open runs/free/report.html`。报告可离线查看。更新模型后请重新生成日志和策略，旧版本不能混用。

## 硬件与复刻范围

[原版 Microban](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/README.md) 使用 Raspberry Pi Zero 2 W 和 Dynamixel XL330。下表是本项目的目标配置。**左踝试装先准备两颗同批舵机**，先核实尺寸、线序和固件，再决定整机采购。

| 部件 | 整机计划 | 试装前核对 |
|---|---:|---|
| [飞特 HD-1910-C001](docs/servo.md) | 19 颗 | 每腿 6 轴、每臂 3 轴、头部 1 轴。先量壳孔、双盘间距、螺钉凸高和出线空间。 |
| [Radxa ZERO 3W](docs/cad-torso.md) | 1 块 | 1 GB、已焊 40 针排针，另备 64 GB TF 卡。与 HAT 一起竖装在前胸，复核排针插合和板间净空。 |
| [Pollen RPI Robot HAT C1](docs/hat.md) | 1 块 | 确认 `ASE01187-C1` 丝印、U11 实贴 BMI088、R33 贴装和 J14 转接线。暂不另购 IMU。D1 使用不同芯片。先测 fanhao 到货板，瑞莎 RA053 X1.1 到货后再按[备选板核验计划](docs/hat.md#ra053)对比。 |
| [3D 打印结构件](hardware/print/README.md) | 40 件 | 另附 3 个量规。紧固件长度、垫片和支撑配合待实测。 |
| [供电与保护](docs/hardware.md#接线核查表) | 1 套 | 台架先用限流电源。整机计划使用受保护的 2S 电池、稳压逻辑电源、独立动力分支和硬件急停。 |

**不要从 HAT 给 19 颗舵机集中配电。** C1 的 J13/J14 共用三针 TTL 总线，J3/J11 为四针 RS-485。接线前按[板卡核验指南](docs/hat.md#核对-c1-接口)逐线检查。模拟故障锁定不能验证硬件断电。

## 从量规到整机

1. **核孔**　先下载 [00 号量规盘](https://github.com/Jocs/microban-zero/raw/main/hardware/print/00_gauges_01.3mf)，按 100% 比例试印。用实物核对舵机壳、舵盘和板孔，填写[测量记录](hardware/measurements.template.json)的本地副本。
2. **断电试装**　按[左踝与双腿](docs/cad-legs.md)、[躯干与板卡](docs/cad-torso.md)、[双臂与头部](docs/cad-upper.md)的顺序复核。试装包含装配 STEP、单件 STEP / STL、分盘 3MF 和 `BOM.md`。原充电板与颈部机构干涉，不能直接装回。
3. **检查行程**　装配查看器保留标有 × 的干涉姿态。MuJoCo 使用[收窄后的仿真限位](docs/sweep.md)，例如膝关节上限由 1.90 调为 1.24 rad。**打印件仅供试装，仿真限位不得写入实机标定。**

<details>
<summary>从参数化 CAD 重建打印件和仿真模型</summary>

机械基准为 [Microban 原装配 STEP](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad/microban.step)。[参数化源文件](hardware/cad/)只修改必要的配合面、支撑和走线。首次获取资料需要联网，缓存后可去掉 `--fetch`。

```sh
make servo-check ARGS=--fetch
make fit-review ARGS=--fetch
make hat-step ARGS=--fetch
make cad ARGS=--fetch
make dynamics ARGS=--fetch
make simulate
make sweep ARGS="--fetch --feedback runs/free/ticks.jsonl"
```

打开 `runs/cad/index.html` 查看重建结果。最后一步用锁定前 401 帧的关节反馈复查 CAD 干涉。默认输出写入 `runs/`，不会切换仿真版本。修改尺寸时按[动力学重建指南](docs/dynamics.md)统一传入 `--dimensions`，先审阅新模型和限位，再生成对应的仿真日志。

</details>

## 参与复刻

| 方向 | 从这里开始 |
|---|---|
| 软件维护 | [代码边界与回归测试](docs/architecture.md) · [中控台开发](docs/console.md#3-操作者从哪里开始) |
| 板端诊断与逐机标定 | [C1 选型依据](docs/fanhao.md) · [只读诊断](docs/diagnostics.md) · [分段标定](docs/diagnostics.md#只读舵机与分段标定)。`./mb doctor` 默认仅检查软件和系统信息。 |
| 控制与仿真 | [关节表](configs/joints.json) · [控制器](src/mb/control.py) · [策略接口](src/mb/policy.py)。步态策略采用 63 维输入、18 维输出，头部 ID 51 独立保持。 |
| 训练与部署 | [训练及 ONNX 导出](docs/training.md) · [实机验收目标](docs/progress.md#m3-板端部署与整机验收)。`make train-smoke` 可在 CPU 上检查任务。`make export` 未指定检查点时生成测试网络。 |

欢迎提交 [Issue](https://github.com/Jocs/microban-zero/issues) 或 Pull Request。请注明版本、复现步骤和测试环境。试装反馈请附尺寸、照片和干涉位置。机械改动应保留原版轮廓与轴线，并说明需要解决的具体装配问题。请勿提交逐机标定、模型权重或原始运行目录。

## 致谢与许可

原作 [Microban](https://github.com/Rhoban/microban) 由 Rhoban 团队的 Marc Duclusaud 设计，© 2026 Marc Duclusaud。本项目参考了 Rhoban 的训练任务、智伴熊猫 MOZI、OpenMicroDuck 和 fanhao375 的复刻记录。详见[上游版本与修改说明](docs/upstream.md)。

本仓库软件采用 [GPL-3.0](LICENSE)。基于 Microban 的机械设计、派生模型、相关图片和文档按 [CC BY-NC-SA 4.0](LICENSES/CC-BY-NC-SA-4.0.txt) 分享。请保留署名和修改说明，按相同许可分享派生作品。商业使用相关机械资料前请联系权利人。
