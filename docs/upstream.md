# 上游依据与复现边界

## 机械与控制基线

使用 [Rhoban/microban 主线 d0a128d](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd)，© 2026 Marc Duclusaud。没有混入 dev_v2。下表的路径都相对该提交。

| 核对文件 | 本仓库如何使用 |
|---|---|
| [src/constants.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/constants.py) | 对照 MOTOR_TO_ID 与 OBSERVATION_DOF_ORDER 生成 [关节表](../configs/joints.json)。保留 ID 和动作顺序，独立定义模拟角域和速率。没有复制原机电机方向、零位、增益和电流保护参数。 |
| [src/moves/walk.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/moves/walk.py) | 对照 build_observation 的顺序和历史动作。只接受明确的 63 维版本，拒绝多出的相位。没有使用原机权重。 |
| [src/sim/mujoco_controller.py](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/sim/mujoco_controller.py) | 按名称查找关节位置、速度和执行器地址。分开物理步和控制周期。后端只负责采样和施加目标，故障处理由同一个控制器执行。 |
| [src/model/mjcf](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/model/mjcf) | 首次安装时按 [清单](../models/upstream.json) 获取 XML 和 STL，逐文件核验 SHA-256。保留原关节树、命名与传感器定义。外形、质量、惯量和碰撞全部由改型 CAD 生成。仅原机对照与历史背板筛查使用原网格。 |
| [src/model/urdf](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/model/urdf) 和 [cad](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad) | 独立复算变换、装配包络和双轴踝。整机 STEP 经 SHA-256 校验后提取打印件，原始总成、PCB 和厂家零件仅存本地。 |

首次执行 `make setup` 需要能访问 GitHub、PyPI 和 Python 下载源。模型缓存在 `local/assets/<提交号>/`。检查失败时先保留现场，将对应目录改名移出后再运行 setup。仅需要重新下载时也可用 `PYTHONPATH=src .venv/bin/python -m mb.assets`。更新上游时请在同一提交重新核对常量、XML、URDF 和 CAD 的对应关系，重新导出策略、复跑验收，勿直接替换单个网格。

## 本地中控台

- 界面风格参考 [Microduck Farm](https://microduckfarm.dev/)，观察了深色导航、黄条、纸色背景与描边按钮。图标标识独立绘制，机器人网格使用本仓库的 [CAD 清单](../models/cad/parts.json)。[kissqy 功能调研](console.md#2-kissqy-中控台调研与取舍)仅用于筛选操作流程。
- [前端版本锁](../web/package-lock.json)记录 React、Lucide、Tailwind CSS、Vite 和 Playwright 等依赖版本与完整性摘要。构建生成 `web/dist/licenses.txt`，列出打包的 React、React DOM、Scheduler 和 Lucide React 许可。
- [DM Sans](https://github.com/googlefonts/dm-fonts) 采用 SIL Open Font License 1.1，随包保留[原许可](../web/public/DM-Sans-OFL.txt)。本地拉丁字符字体 `dm.woff2` 的 SHA-256 为 `9fea608a947e67020c33cad9a6fe3d60c54119dfb8cff87768a8117a15ed7543`。中文由系统字体呈现。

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
