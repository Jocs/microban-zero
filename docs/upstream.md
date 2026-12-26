# 上游依据与复现边界

## 机械与控制基线

使用 [Rhoban/microban 主线 d0a128d](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd)，© 2026 Marc Duclusaud。没有混入 dev_v2。下表的路径都相对该提交。

| 核对文件 | 本仓库如何使用 |
|---|---|
| [src/constants.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/constants.py) | 对照 MOTOR_TO_ID 与 OBSERVATION_DOF_ORDER 生成 [关节表](../configs/joints.json)。保留 ID 和动作顺序，独立定义模拟角域和速率。没有复制原机电机方向、零位、增益和电流保护参数。 |
| [src/moves/walk.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/moves/walk.py) | 对照 build_observation 的顺序和历史动作。只接受明确的 63 维版本，拒绝多出的相位。没有使用原机权重。 |
| [src/sim/mujoco_controller.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/sim/mujoco_controller.py) | 按名称查找关节位置、速度和执行器地址。分开物理步和控制周期。后端只负责采样和施加目标，故障处理由同一个控制器执行。 |
| [src/model/mjcf](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/model/mjcf) | 首次安装时按 [清单](../models/upstream.json) 获取 XML 和 STL，逐文件核验 SHA-256。使用原始关节树、部件外观、质量、惯量和碰撞体。只在内存构造改型场景。 |
| [src/model/urdf](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/model/urdf) 和 [cad](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad) | 独立复算变换、装配包络和双轴踝。整机 STEP 经 SHA-256 校验后提取打印件，原始总成、PCB 和厂家零件仅存本地。 |

首次执行 `make setup` 需要能访问 GitHub、PyPI 和 Python 下载源。模型缓存在 `local/assets/<提交号>/`。检查失败时先保留现场，将对应目录改名移出后再运行 setup。仅需要重新下载时也可用 `PYTHONPATH=src .venv/bin/python -m mb.assets`。更新上游时请在同一提交重新核对常量、XML、URDF 和 CAD 的对应关系，重新导出策略、复跑验收，勿直接替换单个网格。

## 改型模型

[生成器](../src/mb/sim.py)统计每个连杆中舵机壳网格的数量。每颗暂加 3 g，按质量比例放大该连杆惯量，局部质心沿用原值。总质量由原版 818.90954 g 变成估算的 875.90954 g。计算未覆盖新支架、线束、电池、主控、加固件及 HAT 的质量差。新版舵机的外观和碰撞网格也没有实测替换。

位置伺服估算使用 kp 8、kv 0.13、输出力矩上限 ±0.85 N·m、armature 0.0004、阻尼 0.015、摩擦损失 0.003，积分步长 2 ms。这些参数仅用于检查运动方向和接口。已移除原 XL330 电机配置，未采用任何候选 BAM 作为实物辨识结论。IMU 沿用原位置并假定与躯干对齐。替换模型时可先用 `load_model(free=True, path="local/measured.xml")` 编译，核对 19 个同名位置执行器、躯干 torso、两足 left_sole/right_sole 和 imu_ang_vel 传感器，再统一更新生成器。训练及导出校验上游文件、控制关节表和去掉本机路径的自由基座 XML。

## 相关项目

- [整机机械改型](../hardware/print/README.md)直接从 [原 STEP](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad/microban.step) 提取[对应实体](../hardware/cad/original.py)。[打印件清单](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/docs/printing.md)用来检查分件覆盖范围。以 HD-1910-C001 盘面、线束及 ZERO 3W、Pollen C1 的装配需求限定改动范围，许可及改动见[试印包说明](../hardware/cad/NOTICE.md)。

- [机械核对](hardware.md)和 [34 份上游资料清单](../hardware/sources.json)记录 Microban、MOZI 工装、OpenMicroDuck 板卡、飞特图纸和 Pollen C1 生产资料。另见 [fanhao375 的首台记录、采购表与三维接线图差异](fanhao.md)。除 Microban 授权的机械件外，未分发其它项目的 CAD、网格或生产文件。另见[舵机型号差异](servo.md)、[背板尺寸依据](mount.md)和 [HAT 板号对照](hat.md)。
- [诊断依据](diagnostics.md)记录 MOZI runtime、OpenMicroDuck、Pollen C1、Bosch BMI088 以及 FT-SCS 协议的固定版本。地址和连接器只对所查版本有效。
- [训练说明](training.md)与[版本锁定](../training/upstream.py)记录 mjlab_microban、MOZI RL 和飞特 BAM 的实际提交。独立环境读取参数并核验来源，不在默认控制包中携带原机权重。
- 根目录任务说明和 `references/` 是项目输入。生产模块、常规测试和模型生成均不依赖台架参考脚本。

## 许可和归属

本仓库新增软件按 [GPL-3.0](../LICENSE) 提供。根据 [Microban 许可说明](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/LICENSE)与 [README](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd#license--commercial-use)，基于原机械的派生几何、试装结构和对应文档按 [CC BY-NC-SA 4.0](../LICENSES/CC-BY-NC-SA-4.0.txt) 标明。零件和软件分别适用其许可。

原 robot.xml 文件头另标 Apache-2.0，根许可对 cad/ 和软件分列，README 另列 STL 与文档。仿真模块只提供获取及运行时变换代码，保留上游原文件声明。打印包包含沿用和改动的 Microban 结构件。其他第三方资料遵循各自许可，不对未明确授权的素材另行授予分发权。涉及模型再分发、委托生产或商业使用，先向对应权利人确认。
