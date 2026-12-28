# 上游依据与复现边界

## 机械与控制基线

使用 [Rhoban/microban 主线 d0a128d](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd)，© 2026 Marc Duclusaud。没有混入 dev_v2。下表的路径都相对该提交。

| 核对文件 | 本仓库如何使用 |
|---|---|
| [src/constants.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/constants.py) | 对照 MOTOR_TO_ID 与 OBSERVATION_DOF_ORDER 生成 [关节表](../configs/joints.json)。保留 ID 和动作顺序，独立定义模拟角域和速率。没有复制原机电机方向、零位、增益和电流保护参数。 |
| [src/moves/walk.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/moves/walk.py) | 对照 build_observation 的顺序和历史动作。只接受明确的 63 维版本，拒绝多出的相位。原机权重只用于训练台的独立原机对照。 |
| [src/sim/mujoco_controller.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/sim/mujoco_controller.py) | 按名称查找关节位置、速度和执行器地址。分开物理步和控制周期。后端只负责采样和施加目标，故障处理由同一个控制器执行。 |
| [src/model/mjcf](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/model/mjcf) | 首次安装时按 [清单](../models/upstream.json) 获取 XML 和 STL，逐文件核验 SHA-256。保留原关节树、命名与传感器定义。外形、质量、惯量和碰撞全部由改型 CAD 生成。仅原机对照与历史背板筛查使用原网格。 |
| [src/model/urdf](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/model/urdf) 和 [cad](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad) | 独立复算变换、装配包络和双轴踝。整机 STEP 经 SHA-256 校验后提取打印件，原始总成、PCB 和厂家零件仅存本地。 |

首次执行 `make setup` 需要能访问 GitHub、PyPI 和 Python 下载源。模型缓存在 `local/assets/<提交号>/`。检查失败时先保留现场，将对应目录改名移出后再运行 setup。仅需要重新下载时也可用 `PYTHONPATH=src .venv/bin/python -m mb.assets`。更新上游时请在同一提交重新核对常量、XML、URDF 和 CAD 的对应关系，重新导出策略、复跑验收，勿直接替换单个网格。

## 本地中控台

- 界面风格参考 [Microduck Farm](https://microduckfarm.dev/)，观察了深色导航、黄条、纸色背景与描边按钮。图标标识独立绘制，机器人网格使用本仓库的 [CAD 清单](../models/cad/parts.json)。[kissqy 功能调研](console.md#2-kissqy-中控台调研与取舍)仅用于筛选操作流程。
- [前端版本锁](../web/package-lock.json)记录 React、Lucide、Tailwind CSS、Vite 和 Playwright 等依赖版本与完整性摘要。构建生成 `web/dist/licenses.txt`，列出打包的 React、React DOM、Scheduler 和 Lucide React 许可。
- [DM Sans](https://github.com/googlefonts/dm-fonts) 采用 SIL Open Font License 1.1，随包保留[原许可](../web/public/DM-Sans-OFL.txt)。本地拉丁字符字体 `dm.woff2` 的 SHA-256 为 `9fea608a947e67020c33cad9a6fe3d60c54119dfb8cff87768a8117a15ed7543`。中文由系统字体呈现。

## Microban Zero Lab 的三个参考项目

2026-12-28 在本机逐项核对了以下固定提交。[训练台](lab.md)复用本仓库中控台、飞特模型和原生 PPO。新增的 [Zero 仿真适配器](../training/lab/physics.py)、[批量采样](../training/lab/vector.py)和[原机对照](../training/lab/original.py)均在本仓库实现。未把第三方训练器、前端、权重或电机参数文件打包进项目。

1. **[Rhoban/microban](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd)** · Marc Duclusaud，控制代码文件头标注 GPL-3.0-or-later，机械许可见下文。按上表核对指令、轴序、历史动作和解码，实际读取并运行固定的 [walk.onnx](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/agents/walk.onnx)。其 SHA-256 为 `e016ba7693a4c768e91625167244a08cee1667f188472d51ebdb6024bccfea7b`，FP32 的 `obs[1,63]` 输出 `actions[1,18]`。元数据将头放在首位，其余关节按 `WALK` 排列。对照时把对应的头部参考角放到末位，使用文件自己的站姿和缩放 1.0。Zero 保持独立的中立位和标准动作缩放 0.25。
2. **[Rhoban/mjlab_microban](https://github.com/Rhoban/mjlab_microban/tree/d594a6088bb7b6600fe8098321169031fbca680c)** · [Apache-2.0](https://github.com/Rhoban/mjlab_microban/blob/d594a6088bb7b6600fe8098321169031fbca680c/LICENSE)。核对了 `robot/` 下 MJCF、网格、`microban_constants.py` 和 `tasks/` 下的 `microban_velocity_env_cfg.py`、`mdp.py`，包括传感器、非头部动作、速度奖励、扰动和控制频率。仅原机分支使用原场景及 [Rhoban/bam 的 XL330 M6](https://github.com/Rhoban/bam/blob/34936e21002e1cd85c35f1c596cff9c3c01104ac/bam/params/xl330/m6.json) 参考参数，SHA-256 为 `61c699362fb3fabdde93eeba5e1ad3bf4ef9ca2f71d03e316b1924ff005b20d3`。逐物理步计算电机力矩与摩擦，增益 125、7–8 V、限流 1.75 A、延迟 3–6 步、5 ms × 4。CPU 近似实现与完整 MjLab 训练路线分开，Zero 仍使用 2 ms × 10 和 C1。
3. **[jonathanhawkins/microduck-lab](https://github.com/jonathanhawkins/microduck-lab/tree/a5d17abc55e2aab5b5dc17cc6595508037219649)** · [Apache-2.0](https://github.com/jonathanhawkins/microduck-lab/blob/a5d17abc55e2aab5b5dc17cc6595508037219649/LICENSE)。审阅了 `microduck_local/src/microduck_local/` 的 `bam_actuator.py`、`vec_env.py`、`bench_envs.py`、`motion.py`、`behaviors/imitate.py`、`train_behavior.py`、`viz_server.py` 及 `duck-viewer/components/` 的 AnimPanel、TrainPanel、RecordPanel。参考了逐子步电机计算、环境分组、定长测速、时间轴改时、保存后训练、选定环境监看与记录对比。Mac 使用常驻 spawn 进程和每组最多一个在途批次，复用现有 React 界面。保留本仓库 19 轴、18 个策略输出和锁定的 MuJoCo，未移植 61→14 网络、fork 或其舵机常数。

`make lab-original` 只准备上述原机场景、官方权重和 XL330 对照参数，保留已有上游目录。来源清单保存在 `local/training/lab-sources/sources.json`，运行时离线验证场景文件与固定提交、权重及参数摘要。三项独立操作和实测数字见[验收报告](lab-validation.md)。审阅用的 microduck-lab 源文件不参与运行，文件摘要保存在验收机的 `runs/lab-validation/microduck-sources.txt`。

## 改型模型

[装配生成器](../src/mb/assembly.py)按原版 MJCF 关节树装入 [CAD 资产](dynamics.md)。关节轴线、连杆相对位置、质量、惯量、外形、足底和 U11 位置取自同一份 [parts.json](../models/cad/parts.json)。运行时核对网格摘要及[限位扫描](sweep.md)的几何版本。训练、导出、物理日志与回放记录模型和限位哈希。旧策略重新训练并导出。

### 舵机近似

采用[飞特 HD1910 7.4 V 候选 M6](https://gitee.com/ftservo/ftservo-bam/tree/bab3967811f0bec8b79898cb03e7f5812fe581f9) 的线性近似。控制律对照 `bam/feetech/actuator.py` 的 `HD1910Actuator`，电机参数取该提交 `bam/params/feetech_hd1910_7_4V/m6.json`，按[固定 SHA-256](../training/upstream.py)校验过本地输入。位置伺服只用以下舍入后的等效系数。

- 取电压 V = 7.4、增益 32、误差系数 0.163，按 `kt × V × 32 × 0.163 / R` 得到 kp ≈ 7.345 N·m/rad，反电动势项 `kt² / R` 对应 kv ≈ 0.10742 N·m·s/rad。
- 以 `kt × V × 0.97 / R` 估算静止时的力矩截断 ±1.3659 N·m。转子折算惯量 0.0018274 kg·m²，黏性阻尼 0.004767 N·m·s/rad，干摩擦 0.01195 N·m。
- MuJoCo 以 2 ms 步长更新，目标每 20 ms 更新一次。模型简化了饱和，未实现负载相关摩擦、内置延迟、电流保护和热效应。训练的延迟、供电等扰动单独施加。参数未经本批舵机和固件辨识，切勿当作硬件控制或额定值。[实测轨迹的比较方法](training.md)

## 相关项目

- [整机机械改型](../hardware/print/README.md)直接从 [原 STEP](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad/microban.step) 提取[对应实体](../hardware/cad/original.py)。[打印件清单](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/docs/printing.md)用来检查分件覆盖范围。以 HD-1910-C001 盘面、线束及 ZERO 3W、Pollen C1 的装配需求限定改动范围，许可及改动见[试印包说明](../hardware/cad/NOTICE.md)。

- [机械核对](hardware.md)和 [34 份上游资料清单](../hardware/sources.json)记录 Microban、MOZI 工装、OpenMicroDuck 板卡、飞特图纸和 Pollen C1 生产资料。另见 [fanhao375 的首台记录、采购表与三维接线图差异](fanhao.md)。除 Microban 授权的机械件外，未分发其它项目的 CAD、网格或生产文件。另见[舵机型号差异](servo.md)、[背板尺寸依据](mount.md)和 [HAT 板号对照](hat.md)。
- [诊断依据](diagnostics.md)记录 MOZI runtime、OpenMicroDuck、Pollen C1、Bosch BMI088 以及 FT-SCS 协议的固定版本。地址和连接器只对所查版本有效。
- [训练说明](training.md)与[版本锁定](../training/upstream.py)记录 mjlab_microban、MOZI RL 和飞特 BAM 的实际提交。独立环境读取参数并核验来源，不在默认控制包中携带原机权重。
- 根目录任务说明和 `references/` 是项目输入。生产模块、常规测试和模型生成均不依赖台架参考脚本。

## 许可和归属

本仓库新增软件按 [GPL-3.0](../LICENSE) 提供。根据 [Microban 许可说明](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/LICENSE)与 [README](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd#license--commercial-use)，基于原机械的派生几何、试装结构和对应文档按 [CC BY-NC-SA 4.0](../LICENSES/CC-BY-NC-SA-4.0.txt) 标明。零件和软件分别适用其许可。

原 robot.xml 文件头另标 Apache-2.0，根许可对 cad/ 和软件分列，README 另列 STL 与文档。原文件保留在本机，生成的 MJCF 标注原作及修改。`models/cad/` 与打印包包含沿用和改动的 Microban 几何。其他第三方资料遵循各自许可，不对未明确授权的素材另行授予分发权。涉及模型再分发、委托生产或商业使用，先向对应权利人确认。
