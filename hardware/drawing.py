"""Offline, dimensioned SVG review of the FK and conservative front-view packaging."""

from html import escape


def rect(x, y, w, h, tint):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="0.8" class="{tint}"/>'


def front(boxes):
    items = []
    for key in [
        "head",
        "chest",
        "pelvis",
        "hip",
        "shoulder",
        "humerus",
        "radius",
        "femur",
        "tibia",
        "hip_dbl_block",
        "ankle_dbl_block",
        "foot",
        "torso_motor",
        "xl330",
        "xl330_without_horn",
    ]:
        for lo, hi in boxes[key]:
            tint = "body"
            if key in {"torso_motor", "xl330", "xl330_without_horn"}:
                tint = "motor"
            if key in {"foot", "shoulder", "hip_dbl_block", "ankle_dbl_block"}:
                tint = "joint"
            items.append(rect(-hi[1], -hi[2], hi[1] - lo[1], hi[2] - lo[2], tint))
    return '<svg viewBox="-125 -172 250 350">' + "".join(items) + "</svg>"


def leg(poses):
    views = []
    for name, tint in [("zero", "neutral"), ("squat", "squat"), ("compound", "compound")]:
        pts = poses[name]["xyz_mm"]
        chain = [pts["left_" + j] for j in ("hip_pitch", "knee", "ankle_pitch", "sole")]
        points = " ".join(f"{x},{-z}" for x, _, z in chain)
        views.append(f'<g class="{tint}"><polyline points="{points}"/>')
        for x, _, z in chain:
            views.append(f'<circle cx="{x}" cy="{-z}" r="1.6"/>')
        views.append("</g>")
    return '<svg viewBox="-38 7 112 171">' + "".join(views) + "</svg>"


def board(report):
    info = report["envelope"]
    target = info["center_z_mm"]
    items = []
    for low, high in report["visual_aabb_mm"]["torso_motor"]:
        items.append(rect(-high[1], target - high[2], high[1] - low[1], high[2] - low[2], "motor"))
    for slot, tint in [("original", "outline"), ("stress", "risk"), ("stack", "plate")]:
        w, h = info[slot + "_yz_mm"]
        items.append(rect(-w / 2, -h / 2, w, h, tint))
    hat = report["hat_v14"]
    for u, v in hat["mount_centers_mm"]:
        items.append(f'<circle cx="{v}" cy="{-u}" r="{hat["drill_mm"] / 2}" fill="white"/>')
    u, v = hat["u11_from_center_mm"]
    items.append(rect(v - 1.5, -u - 2.25, 3, 4.5, "risk"))
    return '<svg viewBox="-58 -68 116 136">' + "".join(items) + "</svg>"


def connector_study(report):
    photo = report["hat_v16_photo"]
    items = []
    bounds = photo["estimated_yz_bounds_mm"]
    for name in sorted(bounds, key=lambda ref: ref != "outline"):
        (x, y), (x2, y2) = bounds[name]
        tint = "body" if name == "outline" else "joint" if name == "U11" else "risk"
        items.append(rect(x, y, x2 - x, y2 - y, tint))
        if name != "outline":
            items.append(f'<text x="{(x + x2) / 2}" y="{(y + y2) / 2 + 0.5}">{name}</text>')
    for x in (-29, 29):
        for y in (-11.5, 11.5):
            items.append(
                f'<circle cx="{x}" cy="{y}" r="1.35" fill="white" stroke="#466679" stroke-width=".2"/>'
            )
    items.append(
        '<circle cx="-29" cy="11.5" r="2.5" fill="none" stroke="#7937ac" stroke-width=".3"/>'
    )
    c1 = ""
    if "pollen_c1" in report:
        sockets = report["pollen_c1"]["ttl_connectors"]
        c1 = f"""<p><b>另核 Pollen C1</b>　生产 BOM 列出 U11 为 BMI088。按其 PCB 的 F.Fab 外形，
J13、J14 至最近的 Ø5 螺钉头边缘约 {sockets["J13"]["gap_to_5mm_head_mm"]}、
{sockets["J14"]["gap_to_5mm_head_mm"]} mm。板号及接口定义不同，需重新验证转接线及装配。</p>"""
    return f"""<article><h2>04　v1.6 接口估位 · 按原图方向</h2>
<svg style="max-width:650px;height:auto" viewBox="-36 -18 72 36" font-size="1.55" text-anchor="middle">
{"".join(items)}</svg>
<p>假定板孔中心距 58 × 23，按照片手工标点反算，排针间距约 {photo["header_pitch_estimate_mm"]} mm。
紫圈示意 Ø5 螺钉头靠近 J13。该角改为底托，J15 上方保留出线净空。照片不能证明芯片型号或装配精度。</p>
{c1}<small>用 <code>make mount</code> 生成上胸横置审查页。见 docs/mount.md 与 docs/hat.md。</small></article>"""


def draw(report):
    d = report["observed_mm"]
    info = report["envelope"]
    poses = report["poses"]
    table = []
    for name, label in [("zero", "零位"), ("squat", "浅蹲"), ("compound", "联合偏转")]:
        p = poses[name]
        point = " / ".join(f"{v:.2f}" for v in p["xyz_mm"]["left_sole"])
        table.append(
            f"<tr><td>{label}</td><td>{point}</td><td>{p['max_fk_mm']:.6f}</td>"
            f"<td>{p['max_mirror_mm']:.6f}</td></tr>"
        )
    w, h = info["stress_vertical_slack_mm"]
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Microban Zero · 装机审查</title><style>
*{{box-sizing:border-box}}body{{font:15px/1.65 system-ui,sans-serif;background:#eff3f5;color:#192e40;margin:0}}
main{{max-width:1150px;margin:auto;padding:32px 20px}}h1{{margin:.1em 0 .5em}}h2{{font-size:18px;margin:0}}
section{{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}}article{{background:#fff;padding:20px;border-radius:8px}}
svg{{width:100%;height:350px;display:block;margin:10px auto}}svg rect{{stroke-width:.6}}
.body{{fill:#d9e5ed;stroke:#89a3b8}}.joint{{fill:#78cbc3;stroke:#168379}}
.motor{{fill:#37566e;opacity:.86}}.neutral,.squat,.compound{{fill:white;stroke-width:1.25}}
polyline{{fill:none}}.neutral{{stroke:#37566e}}.squat{{stroke:#0d9488}}.compound{{stroke:#ed7935;stroke-dasharray:3 1}}
.outline{{fill:none;stroke:#192e40;stroke-dasharray:1.5}}.risk{{fill:#feecd9;stroke:#dc5b15}}.plate{{fill:#168379}}
strong{{color:#ae4509}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{text-align:left;border-bottom:1px solid #ced6db;padding:9px 4px}}small{{color:#4d6574}}
@media(max-width:800px){{section{{grid-template-columns:1fr}}table{{font-size:12px}}}}
</style><main>
<strong>PROXY　静态几何 · 单位 mm · 装机未验证</strong>
<h1>Microban Zero　装机审查</h1>
<section>
<article><h2>01　整机正视 · YZ</h2>{front(report["visual_aabb_mm"])}
肩距 {d["shoulder"]:.1f}　髋距 {d["hip"]:.1f}　足内缘间距 {info["foot_gap_mm"]:.1f}
<br><small>各零件按轴对齐包络投影。深色为原 XL330，色块相叠不能判定实体碰撞。</small></article>
<article><h2>02　左腿侧视 · XZ</h2>{leg(poses)}
髋至膝 {d["thigh"]:.2f}　膝至踝 {d["shin"]:.2f}
<br><small>由上至下为髋、膝、踝俯仰锚点和足底帧。蓝灰零位、绿色浅蹲、橙色联合偏转。向右为前。</small></article>
<article><h2>03　板叠正视 · YZ</h2>{board(report)}
<strong>向内增厚假设下总余量　宽 {w:.1f}　高 {h:.1f}</strong>
<br><small>虚线为原舵机之间的投影区，橙框为向内增厚后的窗口，绿块为 v1.4 板框，小矩形为 U11。未计插头、壁厚和公差。</small></article>
</section>
{connector_study(report)}
<h3>URDF 与 MuJoCo 正运动学　{escape(report["result"])}</h3>
<table><tr><th>姿态</th><th>左足底 X / Y / Z</th><th>最大位置误差</th><th>最大镜像误差</th></tr>
{"".join(table)}</table>
<p>仅表示模型几何一致性。v1.6 板框、堆叠厚度、走线与实际舵机外形待量测。详见 docs/hardware.md。</p>
<small>Rhoban Microban · Marc Duclusaud © 2026 · CC BY-NC-SA 4.0 · <a href="summary.json">详细结果</a></small>
</main></html>"""
