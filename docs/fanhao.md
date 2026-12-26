# Pollen C1 的选型依据

**首选装配版丝印为 ASE01187-C1 的板卡。** 裸板制造文件编号为 [PCB01186-C1](https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production)。先核实板载 BMI088，再将 HAT 刚性固定在躯干。可暂缓采购独立 IMU 和鸭子专用 HUB，19 轴配电仍需单独设计。以下是上游记录和图纸核对，本项目尚无实机结果。

## 复刻机、采购单与接线图

| 证据 | 可以确认的范围 |
| --- | --- |
| [第一台实机][first]与[踩坑记录][field] | 2026 年 10 月使用 ZERO 3W 2 GB、C1 和 15 颗 HD-1910。HAT 在头部，步态用外接 BNO085。不能据此验收 1 GB、19 轴或胸部 BMI088。 |
| [飞特版采购表][bom] | 11 月 2 日版写 2 GB 带排针，1 GB 也可。HAT、imu_to_dxl、HUB 分别列 ¥140、¥80、¥48。三行共用购买入口，HAT 规格栏为空。价格仅作历史参考。 |
| [板卡目录][hardware]与[新版说明][hub] | 飞特版另列自制 IMU、HUB 和电池板。换舵机座、改 R6 的是独立 IMU 板。未见该批次“飞特专版 HAT”与 C1 等同的生产证明。 |
| [三维接线图][wiring]的[实际模型][glb] | 根节点为 `ASE01187-D1_elec_RPI_Robot_HAT_STEP 1`，含 U12。[D1 生产表][d1]列 LSM6DSV16XTR。图中板型与首台记录不同。 |

## 到货前要核实什么

- **板号与选址**　[C1 生产表][c1]列 U11 BMI088、U2 音频编解码器和 U9 AP63205。[复刻者按生产文件核对][straps]，J4 的 3、5 脚对应 I²C3，音频 0x18，加速度计 0x19，陀螺仪 0x68。索取当批正反面、芯片顶标和贴装清单，收到后按[逐板流程](hat.md)核验。
- **线束与保护**　[C1 的 J13/J14][ttl] 为三针 TTL 半双工，J3/J11 为四针 RS-485。[采购清单的针序依据][hl]来自 HL-2915-C002。[HD-1910-C001 规格书][hd]第 4 页 §6-7 的 1/2/3 为信号、电源、地，与 [J13 焊盘][j13]的地、电源、数据顺序相反。断电核实两端编号与导通。[TH1][th1] 和 [R33][r33] 串在数据线上，不能当作舵机电源保护。检查 [R33 是否漏贴][shortage]。
- **供电**　[AP63205][buck] 降压后由[板上 5 V 路径][power]给主控供电。芯片的 2 A 规格不能证明整板的瞬态余量。[10 月 13 日重启前][drop]舵机曾报约 3.9 V，未同步测得主控 5 V 波形。[10 月 15 日][restart]静止时再次重启，原因未定。带载前应同步记录动力、5 V 和重启时间。

## 驱动与性能边界

[Rhoban 主线][rh]采用 Raspberry Pi Zero 2W 和 Pollen HAT。[BMI088 驱动][driver]使用相同地址，[控制器][control]请求 200 Hz，[配置][axes]使用 I²C1 和原机安装旋转。上游未指定 C1，板号、总线和安装方向均须复核。

[Pollen 的 RK3566 测试][cpu]在 ZERO 3 上停止 `tofd`，每项 10 秒、100 Hz。[两次 I²C 读取与 Madgwick 融合][fusion]的 `update_all` 占单核 3.86%，测量波动约 0.5 个百分点。该[头部数据流默认关闭][head]。本项目仍需在 1 GB 实机开启总线、推理和日志后测工作时间与样本年龄。

[first]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/HD1910-20261012-夜-IMU校准与首次迈步.md#L1-L4
[field]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/踩坑记录.md#L248-L251
[bom]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/BOM/README.md#L59-L65
[hardware]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/hardware/README.md#L3-L11
[hub]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/hardware/新版/README.md#L40-L61
[wiring]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/wiring3d/app.js#L321-L324
[glb]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/wiring3d/model/hat.glb
[d1]: https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/4478fdfb0d6c6766110776bfed44316884e94e52/production/ASE01187-D1_elec_RPI_Robot_HAT_BOM.csv#L44
[c1]: https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/production/ASE01187-C1_elec_RPI_Robot_HAT_BOM.csv#L29-L47
[straps]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/HD1910-20261012-kissqy镜像R1分析.md#L114-L142
[ttl]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/硬件方案逆向.md#L266-L271
[hl]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/电控采购清单.md#L387-L392
[hd]: https://github.com/JoyandAI/OpenMicroDuck/blob/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/hardware_spec/servo/HD-1910-C001串型规格书-20260907.pdf
[j13]: https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/elec_RPI_Robot_HAT.kicad_pcb#L15356-L15385
[th1]: https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/elec_RPI_Robot_HAT.kicad_pcb#L35414-L35431
[r33]: https://github.com/pollen-robotics/elec_RPI_Robot_HAT/blob/88d51faf7f5fcc845d2e3b42d4f05ebb98b963b9/elec_RPI_Robot_HAT.kicad_pcb#L41909-L41926
[shortage]: https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/docs/bom.md#L11-L14
[buck]: https://www.diodes.com/part/view/AP63205
[power]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/硬件方案逆向.md#L219-L224
[drop]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/HD1910-20261013-夜-掉电-舵机D与蹭地.md#L73-L89
[restart]: https://github.com/fanhao375/microduck-replica/blob/f5580d52964ac5ea716a5486422b6d19205a75d1/docs/HD1910-20261015-IMU乱跳根因与陀螺融合上机.md#L209-L211
[rh]: https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/README.md#L35-L37
[driver]: https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/imu_reader.py#L10-L18
[control]: https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/robot_controller.py#L12-L18
[axes]: https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/src/constants.py#L114-L118
[cpu]: https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/docs/project/tof-on-demand.md#L13-L53
[fusion]: https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/tof/src/imu.rs#L162-L181
[head]: https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/docs/project/tof-on-demand.md#L60-L72
