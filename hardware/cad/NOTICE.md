# Microban Zero · 断电试装包

**仅供核孔、断电试装和干涉复核。未完成实物试印、承力、运动或通电验证。禁止用于带载运行。**

1. 解压后先读 `BOM.md`。先用 `3mf/00_gauges_01.3mf` 打印三张量规，分别核对舵机壳孔、舵盘和板孔。打印机按 mm、100% 比例，切片前检查支撑。
2. 整机包还含 `index.html` 和 `assembly.step`。浏览器直接打开 HTML，可拖动检查、按件隔离、切换姿态。红色表示该姿态存在实体重叠。软件原关节限位不能直接用于改型实机。电机、板卡、线束与电池仅为外形占位。
3. `stl/` 是按打印方向放置的单件，`step/` 是装配坐标下的独立实体。`3mf/` 已做分盘，未设置机型、耗材或支撑。勿切片整机 STEP。尺寸、盘号、姿态和重叠体积分别见 `dimensions.json`、`parts.json`、`inspection.json`。
4. 解压后查看 [腿脚](../../docs/cad-legs.md)、[躯干](../../docs/cad-torso.md)、[双臂与头部](../../docs/cad-upper.md) 的装配顺序。
5. 可编辑源与装配说明见 [microban-zero](https://github.com/Jocs/microban-zero/tree/main/hardware/print)。零件和量规按 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 分享。保留署名、变更说明与同许可，商业用途需另获许可。

基于 [Rhoban Microban](https://github.com/Rhoban/microban/tree/d0a128d180ecfce69eaaf31b295a0fce31280bfd/cad)，© 2026 Marc Duclusaud。microban-zero 从原装配 STEP 提取打印件，保留原关节轴线、头壳、胸壳与四肢轮廓。仅按 HD-1910-C001 双盘、壳座、紧固件、线束和 Radxa ZERO 3W、Pollen C1 的装配需要局部修改。装配坐标下原件与改件的网格交集体积见 `inspection.json` 的 `original_parts`。没有分发第三方舵机或电路板的原始 CAD。配套代码沿用项目 GPLv3。
