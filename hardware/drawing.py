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
    hat = report["hat_geometry"]
    for u, v in hat["mount_centers_mm"]:
        items.append(f'<circle cx="{v}" cy="{-u}" r="{hat["drill_mm"] / 2}" fill="white"/>')
    u, v = hat["u11_from_center_mm"]
    items.append(rect(v - 1.5, -u - 2.25, 3, 4.5, "risk"))
    return '<svg viewBox="-58 -68 116 136">' + "".join(items) + "</svg>"


def connector_study(report):
    c1 = report["pollen_c1"]
    hat = report["hat_geometry"]
    holes = hat["mount_centers_mm"]
    cx, cy = (sum(axis) / len(axis) for axis in zip(*holes, strict=True))
    w, h = hat["outline_mm"]
    items = [rect(-w / 2 - cx, -h / 2 - cy, w, h, "body")]
    for x, y in holes:
        items.append(
            f'<circle cx="{x - cx}" cy="{y - cy}" r="2.5" fill="none" stroke="#7937ac" '
            f'stroke-dasharray=".6 .35" stroke-width=".22"/>'
            f'<circle cx="{x - cx}" cy="{y - cy}" r="{hat["drill_mm"] / 2}" fill="white"/>'
        )
    u, v = hat["u11_from_center_mm"]
    items.append(rect(u - cx - 2.25, v - cy - 1.5, 4.5, 3, "joint"))
    items.append(f'<text x="{u - cx}" y="{v - cy + 0.55}">U11</text>')
    sockets = c1["sockets"]
    for name, socket in sockets.items():
        (x, y), (x2, y2) = socket["body_yz_mm"]
        tint = "joint" if socket["bus"] == "TTL" else "risk"
        items.append(rect(x, y, x2 - x, y2 - y, tint))
        items.append(f'<text x="{(x + x2) / 2}" y="{y + 1.45}">{name}</text>')
        count = 3 if socket["bus"] == "TTL" else 4
        for i in range(count):
            items.append(
                f'<circle cx="{(x + x2) / 2 - 0.3}" cy="{y2 - 2.5 * (i + 1)}" r=".4" fill="#192e40"/>'
            )
    return f"""<article><h2>04　Pollen RPI Robot HAT · {c1["revision"]} · 元件面</h2>
<svg style="max-width:710px;height:auto" viewBox="-34 -17 68 33" font-size="1.45" text-anchor="middle">
{"".join(items)}
<g font-size="1.65" font-weight="600" fill="#192e40">
<text x="12" y="-6">U11　{c1["u11_bom"]}</text>
<text x="12" y="0" fill="#056354">J14 / J13　TTL · 3P</text>
<text x="12" y="6" fill="#993806">J11 / J3　RS485 · 4P</text>
</g></svg>
<p>按 KiCad 右、下方向绘制。紫圈为 Ø5 螺钉头假设，距 J13 约 {sockets["J13"]["gap_to_5mm_head_mm"]} mm，
距 J14 约 {sockets["J14"]["gap_to_5mm_head_mm"]} mm。背板选 J14 出线，J13 与它共用一路 TTL。</p>
<p><strong>橙色四针口禁接 HD-1910。</strong> 三针口的 +BATT 与板上降压输入同网，须验证分支配电、急停隔离和转接线逐芯导通。此图只示位置，不能据图接线。</p>
<small>以四孔中心定位。用 <code>make mount</code> 生成上胸横装审查页。见 docs/mount.md 与 docs/hat.md。</small></article>"""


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
<strong>改型正运动学与原版包络对照　静态几何 · 单位 mm · 装机未验证</strong>
<h1>Microban Zero　装机审查</h1>
<section>
<article><h2>01　原版正视 · YZ</h2>{front(report["visual_aabb_mm"])}
肩距 {d["shoulder"]:.1f}　髋距 {d["hip"]:.1f}　足内缘间距 {info["foot_gap_mm"]:.1f}
<br><small>各零件按轴对齐包络投影。深色为原 XL330，色块相叠不能判定实体碰撞。</small></article>
<article><h2>02　改型左腿侧视 · XZ</h2>{leg(poses)}
髋至膝 {d["thigh"]:.2f}　膝至踝 {d["shin"]:.2f}
<br><small>由上至下为髋、膝、踝俯仰锚点和足底帧。蓝灰零位、绿色浅蹲、橙色联合偏转。向右为前。</small></article>
<article><h2>03　原胸腔竖放 · YZ</h2>{board(report)}
<strong>向内增厚假设下总余量　宽 {w:.1f}　高 {h:.1f}</strong>
<br><small>虚线为原舵机之间的投影区，橙框为向内增厚后的窗口，绿块为 C1 板框，小矩形为 U11。未计插头、壁厚和公差。</small></article>
</section>
{connector_study(report)}
<h3>原版 URDF 与改型 MuJoCo 正运动学　{escape(report["result"])}</h3>
<table><tr><th>姿态</th><th>左足底 X / Y / Z</th><th>最大位置误差</th><th>最大镜像误差</th></tr>
{"".join(table)}</table>
<p>仅表示模型几何一致性。到货板、堆叠厚度、走线与实际舵机外形待量测。详见 docs/hardware.md。</p>
<small>Rhoban Microban · Marc Duclusaud © 2026 · CC BY-NC-SA 4.0 · <a href="summary.json">详细结果</a></small>
</main></html>"""
