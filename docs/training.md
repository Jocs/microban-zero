# M2 · 策略开发和回放

在仓库根目录先执行 `make setup`。以下命令默认不访问设备。原机、改型 CAD 动力学估算、执行器试验分别留存证据。任何当前输出均不得给实机使能或进入实机发布包。

## 开发机本地训练台

Mac 上首次用 `make lab-setup` 准备训练环境。日常执行 `make console`，打开[训练页](http://127.0.0.1:7819/#lab)。详见[操作、故障恢复与数据目录](lab.md)和[本机验证报告](lab-validation.md)。`make lab-smoke` 在空白临时目录中跑三类 PPO 短训。`make lab-bench` 比较 8 环境下串行和 2、4、8 个常驻进程。浏览器和 CLI 共用原生 MuJoCo、飞特估算动力学和 PPO 更新。独立的 PyTorch CPU 环境在 `local/training/lab/`，中控进程不导入 PyTorch。

- 站立和速度沿用 `mb.policy.v2` 的 63→18 接口。选择该次运行的检查点才能触发标准导出、零速测试或矩阵。实验记录按运行号和策略摘要关联，无默认策略回退。短矩阵仅核对 30 组 × 96 帧流程，完整矩阵需显式确认。
- 动作跟踪用 `mb.lab.track.v1` 的 100→18 残差策略，头部走独立轨道。固定版本后用相同条件比较中立保持、无学习修正和训练策略。跟踪包不能用于标准导出、影子推理或发布。
- 可单独执行 `make lab-original` 准备锁定的原机资源。训练页「模型与来源」分别运行场景自检、官方权重核对和原机独立回放。该路线使用原机模型和近似 XL330 M6 参数，不改变飞特执行器或下文 MjLab 路线。

## 原机对照和可选输入

```sh
export PYTHONPATH="$PWD/src:$PWD"
.venv/bin/python -m training fetch
.venv/bin/python -m training baseline
.venv/bin/python -m training identify
```

只有 `fetch` 需要网络。它将指定的上游文件放入被忽略的 `local/training/`，保留已有目录。缺文件时先移走不完整的对应目录再重试。`baseline` 按 Git 清单检查原始资产，用 MuJoCo 载入原版 XL330 场景并执行 100 个物理步。本机结果为 19 轴、818.90954 g、步长 2 ms。该结果只验证原版 MJCF，不包含上游策略或 MjLab 中的 BAM 动力学。

## 先在 CPU 检查

```sh
make train-smoke
make export
make sim-accept ARGS=--short
```

- `train-smoke` 检查独立任务 `Microban-Zero-HD1910-Velocity` 的模型、传动对应、3 次重置、36 帧观测与奖励。核对 19 个编译后的关节及执行器限位与控制器一致，63 维 FP32 观测输入，18 维动作输出，头独立保持。MuJoCo 中按名称查询地址。
- `export` 未给检查点时只生成 `MOCK` 网络。导出先在临时目录比较输出，全部通过后一次性写入新目录。验证失败时不会留下可加载的候选包。每个策略包包含 `manifest.json`、`policy.onnx`、`verification.json` 和 `vectors.npz`。核对关节、场景、参数与网络哈希，固定 batch 为 1。NumPy 和 ORT 对照 255 个输入，包括零向量和每个分量的正负脉冲。给定本项目 PPO 检查点时再比较训练器保存的同批观测与动作，FP32 最大绝对误差必须小于 1e-4。
- `sim-accept` 默认读取 `runs/training/last-export.txt` 记录的最新导出路径。未导出过时在本次目录生成 MOCK。可用 `ARGS="--policy 路径"` 指定完整包。`--short` 运行 30 组、每组 96 帧，检查是否跑完以及是否有故障、倾倒、碰撞或越限，不能据此通过动作指标。

上述命令每次运行生成独立的 `runs/training/<命令>-<UTC时间>/summary.json`。查看 `model` 下的原机路径、改型资产路径、质量、执行器参数和 `joint_limits_rad`。原生 PPO、MjLab、导出与回放共用以下模型标识。

| 字段 | 核验内容 |
|---|---|
| `asset_sha256` | 锁定的上游关节树和原机资产清单 |
| `cad_sha256` | [改型零件与惯量清单](../models/cad/parts.json)，包含每件网格的哈希 |
| `joint_sha256` | 关节表与 [CAD 扫描结果](../models/cad/sweep.json)，模型采用扫描收窄后的仿真限位 |
| `xml_sha256` | 可移植的自由基座 MuJoCo 场景 |

改动几何、质量预算、限位或场景后重新训练并导出。旧模型的 `actor.npz`、`mb.policy.v1` 策略包及其他机器人策略会被拒绝。不要修改旧清单或重贴模型标签。若 `last-export.txt` 仍指向旧包，运行 `make export` 生成当前模型的 MOCK 测试包。

## 小规模 PPO 和导出

PyTorch 单独安装。以下命令在 macOS 使用 CPU，训练数据取自自由基座物理仿真。保留根环境不变。

```sh
uv venv --python 3.12 local/training/torch
uv pip install --native-tls --python local/training/torch/bin/python torch==2.9.1
PYTHONPATH=src:local/training/torch/lib/python3.12/site-packages \
  .venv/bin/python -m training train --device cpu --iterations 2 --envs 2 --seed 7
```

使用本次报告打印的目录替换下方 `RUN`。每轮采集 24 帧，保存奖励、损失、网络、优化器和模拟条件。导出只读本地的数值型 `actor.npz`，不反序列化外部 Python 检查点。

```sh
RUN=runs/training/train-实际时间
make export ARGS="--checkpoint $RUN/actor.npz --seed 7"
make sim-accept ARGS="--workers 2"
```

上述 CPU 试跑共 2 环境 × 24 步 × 2 轮，取最后一轮 48 个输入和 255 个固定输入核对。96 个样本只用于检查优化、保存和导出，未覆盖训练课程中的行走阶段。

`make train` 默认要求独立的 Linux NVIDIA 训练环境和可用 CUDA 版 PyTorch。可先用 `UV_PROJECT_ENVIRONMENT=local/training/cuda uv sync --frozen` 创建独立环境，再按驱动安装 PyTorch，指定 `make train PYTHON=local/training/cuda/bin/python ARGS="--iterations 100 --envs 4"`。原生任务中仅神经网络使用 CUDA，物理仍在 CPU。训练器逐步从站立切换到起停、0.03–0.10 m/s 前进和原地双向转弯，具体阶段按迭代百分比安排。奖励考虑速度跟踪、直立、静止双足接触，扣除滑动、碰撞、动作跳变、限位、饱和与跌倒。先核验任务、奖励曲线与吞吐，再决定是否扩大训练。

## 独立仿真验收

完整 `make sim-accept` 包含 3 个额外目标延迟（0、20、40 ms）、2 个回差全宽（0、0.012 rad）、5 个固定种子（0–4）。每例自由基座无支撑，用 `mb.control.Controller` 处理模拟授权、带有效期的命令、反馈与 IMU，按底层输出施加延迟及回差。以 2 ms 物理步、20 ms 控制周期执行 2435 帧。碰撞、限位和饱和按控制周期末采样，可能漏掉物理子步内的瞬态。双足滑动量只累计前后两帧均接地的足底参考点水平位移。

矩阵的站立段使用控制器 STOP 中立保持，未调用零速策略。另运行以下命令，先保持 25 帧，再用 WALK 模式连续 1500 次推理，检查全部指令为零、漂移小于 5 cm 且没有故障、跌倒、碰撞和越限。查看单独报告和逐帧输入输出 `vectors.npz`。

```sh
PYTHONPATH=src .venv/bin/python -m training zero-speed --policy "$(cat runs/training/last-export.txt)" --seed 7
```

完整矩阵各段依次为站立 30 秒、起步、前进、停车、左转、暂停、右转和收尾。检查站立漂移 <5 cm、前进 1±0.15 m、停步 2 秒内速度稳定至 0.02 m/s 且偏航速度不高于 0.08 rad/s、左右各 45±10°。倾倒、碰撞、越限、控制器故障、缺段或动作不达标均失败。失败保留 `cases.jsonl`，退出码 1。若发生 `feedback_limit`，查看 `limit_feedback` 中的轴名、反馈角、仿真限位和容差。即使目标已经限幅，关节仍可能因惯性或读数偏差越界。零动作也能满足低速条件，必须同时看前进与转向结果。

原生训练与独立回放使用同一套[改型 CAD 动力学模型](dynamics.md)，读取同一躯干坐标系下的模拟 C1 陀螺仪。质量与惯量在每次重置时从 CAD 名义值同步缩放，位置伺服参数仍为估算。质量、地面摩擦、命令延迟、供电、回差、零偏和陀螺噪声的扰动是敏感性试验。电压只按比例调整增益与扭矩上限。更换为实测分布和辨识模型时应替换估算传动，扣除模型已包含的延迟及摩擦。

结果见[验收记录](progress.md)。原版几何代理模型的历史回放数据不适用于本次改型。

## 轴端负载对照

`identify` 默认使用 400 条明确标注的合成正弦数据。用 `--trace local/validation.json` 输入独立试验。JSON 需包含 `firmware`、`voltage`、`kp`、`load_kg`、`com_m`、`load_inertia_kg_m2`（绕轴）、`vertical_rad`（悬垂零点），及每行格式为 `[t_s,target_rad,q_rad,dq_rad_s]` 的 `samples` 数组。保留批号、模式、供电测量位置、温度和训练/验证划分。传入统一的实际轴角，避免重复叠加辨识时的零位偏差。

两种 M6 配置的力矩常数、电阻、反射惯量、摩擦参数和约 0.978 ms 命令延迟相同。MOZI 的注册常数为 7.4 V、Kp 32、误差增益 0.166、PWM 上限 0.97、内部目标限速 100 rad/s。其任务配置另有 Kp 5、7.7 V 假设。飞特 `hd1910` 增益 0.163，使用直接位置误差。以上均为建模条件，不能当实机寄存器默认值。

程序对同一已知负载，用含反电动势和摩擦的单摆方程积分。输出位置/速度平均绝对误差、位置峰值、互相关滞后样本数、低速残差范围和 PWM 饱和比例。评分不平移曲线。相关峰不能直接分离通信和机械延迟，低速残差范围也不能代替实测回差。待两颗同批舵机、至少两个实测电压、独立频率和负载的往复数据到齐后再选型。

## 上游来源

- [Rhoban/mjlab_microban](https://github.com/Rhoban/mjlab_microban/tree/d594a6088bb7b6600fe8098321169031fbca680c)（Marc Duclusaud，Apache-2.0）。采用速度任务的观测顺序、无头动作、奖励思路及 PPO 的 24 步、γ=0.99、λ=0.95、clip=0.2。原生实现将网络缩为单层 64 个 tanh 隐单元，并共享板端映射。
- [MOZI RL](https://github.com/ZhibanpandaRobot/mozi_rl/tree/db66e771ed8fef0f0d43f0baf0d59b09a45539a8)（代码 GPL-3.0）。核对 `rl/core/bam_hd1910m.py`、`rl/core/hd1910m.py`、`bam/hd1910M.json` 及 `docs/en/licenses.md`。参数分发权限需单独核实，本项目只记录校验值。
- [Rhoban/bam](https://github.com/Rhoban/bam/tree/62bd8ce12154340be97e06f7f41a0ca8f116d967)（Marc Duclusaud、Grégoire Passault，Apache-2.0）。核对 MOZI 指定版本的 M6 方程、控制律和限速。另核对了 [main 快照](https://github.com/Rhoban/bam/tree/a3d02daa3d97c0af5736bc9f47b3209537db7141) 的 API 变化。
- [FTServo/ftservo-bam](https://gitee.com/ftservo/ftservo-bam/tree/bab3967811f0bec8b79898cb03e7f5812fe581f9)（Apache-2.0）。核对 `bam/params/feetech_hd1910_7_4V/m6.json` 与 `bam/feetech/actuator.py` 中 HD1910Actuator 的控制器。无原始模型、权重或调整过的上游源文件随本仓库分发。

## 可选 MjLab 派生任务

由 `training/mjlab_task.py` 在原版 `Mjlab-Velocity-Microban` 之外注册 `Mjlab-Velocity-Microban-HD1910`。使用前先执行上面的 `fetch`。上游 `pyproject.toml` 依赖 SSH 的 BAM `doc` 分支，本轮查询远端已没有该分支。这里锁定 [BAM 34936e21002e1cd85c35f1c596cff9c3c01104ac](https://github.com/Rhoban/bam/tree/34936e21002e1cd85c35f1c596cff9c3c01104ac)，该版同时接受原版构造器的 `vin_drop_gain_range` 和 `max_current`。这是兼容性选择，未确认与已删除分支完全相同。

```sh
uv venv --python 3.12 local/training/mjlab-venv
uv pip install --native-tls --python local/training/mjlab-venv/bin/python -r training/mjlab-requirements.txt
export PYTHONPATH="$PWD/src:$PWD"
local/training/mjlab-venv/bin/python -m training.mjlab_task
```

上面最后一行仅注册任务并打印模型摘要。追加 `--cpu-compare` 依次在 Warp CPU 运行原版 XL330 BAM 和派生任务，`--cpu-smoke` 则只跑派生任务。每个任务重置 1 个环境，检查 3 帧的动作、观测和奖励，首次编译内核可能需要数分钟。初次运行发现 Warp 默认容量会溢出，已将每个环境的接触和约束容量调至 256 和 1024。冒烟检查逐物理步核对峰值，超出即报错。

以下命令用可选的 MjLab 和 RSL-RL 跑一轮 CPU PPO，不依赖上面的原生 PPO。请先确认 `PYTHONPATH` 为绝对路径，启动器将在本地日志目录中运行。

```sh
export OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
local/training/mjlab-venv/bin/python -m training.mjlab_task --cpu-compare
local/training/mjlab-venv/bin/python -m training.mjlab_task --gpu-ids None \
  --env.scene.num-envs 2 --agent.seed 7 --agent.max-iterations 1
```

原版 XL330 BAM M6 使用 5 ms 物理步，派生任务使用 2 ms。两者均以 20 ms 周期检查 63 维观测、18 维动作和动作历史。派生任务另测试正负饱和输入，将每个周期的处理结果和原生控制器逐项比对。命令完成后，将下方时间替换为本次日志目录名即可导出。

```sh
R=runs/training/mjlab/logs/rsl_rl/microban_zero_hd1910_cad/实际时间
make export ARGS="--out runs/training/mjlab --checkpoint $R/model_0.npz --seed 7"
```

导出检查 255 个固定输入和 175 个训练器输入（127 个零或单分量脉冲，48 个来自本次采样）。用独立的原生 MuJoCo 做短回放时，指定这次导出的目录，避免读到其他策略。

```sh
P=$(cat runs/training/mjlab/last-export.txt)
make sim-accept ARGS="--short --policy $P --workers 2 --out runs/training/mjlab"
```

具备 Linux CUDA 环境后先做一轮 4 环境短跑，复查任务 ID、动作次序与数值，再扩大规模。

```sh
local/training/mjlab-venv/bin/python -m training.mjlab_task --env.scene.num-envs 4 --agent.max-iterations 1
```

MjLab 负责地面，适配器从同一改型场景读取机器人的 MJCF、初始位置和限位，保留上游所需的 `trunk` 和 `left_foot`、`right_foot` 名称。按关节树顺序排除头部并逐项比对。动作和观测顺序、网络、参考位、2 ms 物理步和 10 倍抽样与原生训练器对齐。MjLab 使用独立的奖励、指令采样和观测噪声，采用 XML 位置伺服，训练时额外指令延迟 0–10 个物理步。动作缩放后按各轴角域裁剪，并在每个控制周期执行与原生训练器一致的目标变化速率限制。仍需用独立控制器检验反馈、故障保护与动作结果。使用本地 TensorBoard，日志放在 `runs/training/mjlab/`。恢复训练前核对检查点内的模型标识，缺失或不一致时拒绝载入。保存检查点时额外输出相邻的数值型 `model_*.npz`，交给 `make export ARGS="--checkpoint 路径"`，不要直接使用上游自动生成的 ONNX。
