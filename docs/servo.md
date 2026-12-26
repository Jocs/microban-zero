# HD-1910-C001 安装界面核对

**左踝的名义接口取自 HD 图纸。** 锁定的 STEP 只提供装配对照和暂定螺钉包络。实际型号、螺纹、有效孔深、紧固方式和线序必须逐批核对。左踝草模不开放制造导出。

## 复算与到货核对

```sh
make servo-check ARGS=--fetch
open runs/servo/index.html
make ankle
```

首次联网获取六份 SHA-256 锁定资料和独立的 OpenCascade 环境。已有缓存可省略 `ARGS=--fetch`。HTML 按 A4 原始比例打印，先核对横向 50 mm、纵向 20 mm 标尺。页面可记录两颗舵机，纸样只做粗查。最终用量具分别量主从盘、中心螺钉和配套插头。

## 为什么保留型号警告

[飞特 HD 资料清单](https://github.com/ftservo/ftservo-wiki/blob/5637b7985bffb9baa3cda9d0f266be9c1714eb84/docs/products/models/hd-1910-c001/manifest.json)标明 CAD 为内部提供，修订号为空。文件名为 `HD-1910-C001-20260902.stp`，内部 FILE_NAME 与顶层 PRODUCT 均为 `HL-2915-C002-20260409_ASM`。OpenMicroDuck 中同名 STEP 的 SHA-256 与飞特版本相同，只计一个来源。

对照[飞特尺寸图](https://ftservo.github.io/ftservo-wiki/products/models/hd-1910-c001/mechanical/)和[飞特规格书存档](https://github.com/JoyandAI/OpenMicroDuck/tree/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/hardware_spec/servo)中 HD 9 月 7 日 A/0 与 HL 2 月 27 日 A/0 两份图纸。两款的主要安装尺寸相同，盘径标注分别为 16 和 15.99 mm。[上游结构说明](https://github.com/JoyandAI/OpenMicroDuck/blob/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/docs/structure.md#L5)也提到 HD1910 与 HL2909 共用结构。[HL-2915-C002 的曾用名说法](https://github.com/JoyandAI/OpenMicroDuck/blob/b88bdd57cca4826153606ff5c8fd36d08d3ab9fc/docs/servo.md#L115)来自用户，未拿到厂商对具体批次的确认。

**不得按 HL 接线或选螺钉。** 上述规格书 §6-7 的 1、3 脚信号与地编号对调，输出轴螺钉长度、电机和工作电压也有区别。按[厂商接线指南](https://ftservo.github.io/ftservo-wiki/getting-started/wiring/)核对插头视向和实物导通。不能靠线色、孔位或模型名称推断。

## STEP 的独立比对结果

[检查器](../hardware/servo_review.py)从 14 个实体提取轴向圆柱孔。以轴心为原点，壳孔和盘孔按两面分别一一匹配，重复、缺孔、角相位错误均会拒绝。比较阈值 0.02 mm 仅用于名义 CAD 数字核对。观察值见 `runs/servo/summary.json`，单位 mm。

| 核对项 | HD 图纸 | STEP 复算 |
|---|---|---|
| 壳体长、宽、安装面间距 | 34 × 20 × 23 | 34 × 20 × 23，厚度取壳孔外端面 |
| 轴心距近端、壳孔中心距 | 9.5、30 × 16 | 一致，两面各 4 孔 Ø1.6 |
| 舵盘外径、分度圆 | 16、12 | 15.990 / 15.993、12，两面各 8 孔 Ø1.6 |
| 主从盘外面间距 | 29 | +6.5 到 −22.5，不含螺钉 |
| 中心螺钉 | 图中没有凸出量标注 | 暂按头径 5，主端凸出 0.8、从端 0.4，总宽 30.2 |

## 用实测数据替换估算

每颗舵机单独复制[空模板](../hardware/measurements.template.json)到 `local/`。记录 `sample_id`、量具、照片、日期、操作者、图纸版本，填写 `servo` 中的 `model`、`batch` 和上表各尺寸。数组 `case_xyz_mm` 按长、宽、厚，`bolt_spacing_xy_mm` 按长边、短边。标量 `front_rear_faces_mm` 为盘面外距。两组螺钉数组按主动、从动排列。两面盘孔若不同，立即记录差异，暂停装配。

```sh
make servo-check ARGS="--sample local/servo-a.json --out runs/servo-a"
```

查看 `sample_screen.review`。初筛对图示尺寸用 ±0.2 mm 比较，孔数必须一致。总宽取直接测量与盘距加两端凸出的较大值。另以对称盘面核查每端包络。超出当前草模、中心孔干涉或尺寸矛盾时返回非零。头径超出 5 或凸出量变化时，可在 `local/trial.json` 覆写 `head_od`、`front_projection`、`rear_projection`、`face_span`，再按[左踝检查](hardware.md)复算。不要把未知尺寸照抄成实测值。记录初筛不能核准螺纹与配合。

给供应商的核对项包括该 STEP 是否适用于所购 HD 批次、对应图纸修订号、主从盘孔型及有效旋入深度、随附螺钉装好后的凸出量，以及面向插接面的针序图。保留书面答复，未确认时 `step_identity_confirmed` 留空。
