"""Generate an offline review sheet and a scale-checkable paper overlay."""

from html import escape


def rectangle(x, y, w, h, fill):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="#284659" stroke-width=".25"/>'


def rear(report):
    parts = [rectangle(-39, -119.5, 78, 38, "#dae4e7")]
    for y, z in report["body_holes_yz"]:
        parts.append(f'<circle cx="{-y}" cy="{-z}" r="1.1" fill="#bd4624"/>')
    for (a, b), (c, d) in report["strips_yz"]:
        parts.append(rectangle(-c, -d, c - a, d - b, "#946d9b"))
    for y, z in report["board_holes_yz"]:
        parts.append(f'<circle cx="{-y}" cy="{-z}" r="1.35" fill="#117969"/>')
    return "".join(parts)


def connectors(report):
    parts = [rear(report)]
    for ref in ("J13", "J14", "J11", "J3", "J5", "J6", "J9", "J4", "TP2", "C19", "U11"):
        (a, b), (c, d) = report["outlines_yz"][ref]
        color = {"J14": "#fec976", "J11": "#e89d97", "J3": "#e89d97"}.get(ref, "#f6fafb")
        parts.append(rectangle(-c, -d, c - a, d - b, color))
        if ref != "TP2":
            x, h = -(a + c) / 2, -(b + d) / 2
            angle = -90 if ref in ("J13", "J14", "J11", "J3") else 0
            parts.append(
                f'<text transform="translate({x} {h}) rotate({angle})" text-anchor="middle" dominant-baseline="middle" font-size="1.8" fill="#213b50">{ref}</text>'
            )
    return "".join(parts)


def side(report):
    zones = report["zones_mm"]
    p = report["profile"]
    # Envelope projection with traces shown on top.
    parts = [rectangle(-33, -100.5, 5, 23, "#b2c2cb")]
    for name, color in [
        ("plate", "#528099"),
        ("top_lips", "#528099"),
        ("guard", "#b2c2cb"),
        ("strain_relief", "#528099"),
        ("zero", "#a1decf"),
        ("hat", "#419c91"),
        ("j14", "#ffcc84"),
        ("usb_service", "#f4f7f8"),
    ]:
        (a, _, z), (b, _, h) = zones[name]
        parts.append(rectangle(a, -h, b - a, h - z, color))
    x = zones["j14"][0][0]
    z = -(104 + p["j14_z"])
    b = p["bend_radius"]
    r = 0 if p["molded_exit"] else b
    start = f"a{r} {r} 0 0 0 {-r} {r}" if r else ""
    path = f"M{x} {z} {start} V{-76 - b} a{b} {b} 0 0 0 {b} {b} H-48"
    parts.append(
        f'<path d="{path}" stroke="#c05216" fill="none" stroke-width="{p["wire_diameter"]}"/>'
    )
    return "".join(parts)


def pattern(report):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="115mm" height="83mm" viewBox="0 0 115 83">
<rect width="100%" height="100%" fill="white"/>
<g font-family="sans-serif" font-size="3.3" text-anchor="middle" fill="#25384a">
<text x="57.5" y="7">Pollen C1 · 后视 1∶1 纸样　↑ Z　← Y　不可加工</text>
<g transform="translate(57.5 132)">{rear(report)}</g>
<text x="57.5" y="58">橙　胸件原孔　　绿　板孔　　紫　绝缘压条</text>
<path d="M32.5 64v4m0 -2h50m0 -2v4" stroke="#25384a" stroke-width=".25"/>
<text x="57.5" y="74">100% 打印 · 先核对标尺 50 mm</text><text x="57.5" y="80" font-size="2.4">Microban adaptation · © 2026 Marc Duclusaud · CC BY-NC-SA 4.0</text></g></svg>"""


def render(r, path):
    (path / "pattern.svg").write_text(pattern(r), encoding="utf-8")
    p = r["profile"]
    vertical = r["chest_vertical_height_slack_mm"]
    active = min(v["gap_mm"] for k, v in r["gap_bounds"].items() if not k.endswith("_service"))
    alerts = escape(", ".join(r["failures"])) or "未触发几何筛查阈值"
    rows = "".join(
        f"<tr><td>{key}</td><td>{value['gap_mm']:.2f} · {escape(value['nearest'])}</td>"
        f"<td>{r['stationary_bounds'][key]['gap_mm']:.2f} · {escape(r['stationary_bounds'][key]['nearest'])}</td></tr>"
        for key, value in r["gap_bounds"].items()
    )
    internal = "".join(
        f"<tr><td>{key}</td><td>{value:.2f}</td></tr>"
        for key, value in r["internal_gaps_mm"].items()
    )
    mode = "侧出插头假设" if p["molded_exit"] else "直出插头"
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Microban Zero · 上胸背板</title>
<style>
*{{box-sizing:border-box}}body{{font:15px/1.65 system-ui,sans-serif;background:#edf2f4;color:#243e50;margin:0}}
main{{max-width:1080px;margin:auto;padding:30px 20px}}strong{{color:#a94117}}
h1{{margin:.25em 0}}h2{{font-size:18px;margin:0 0 10px}}section{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:18px 0}}
article{{background:white;border-radius:10px;padding:20px;min-width:0;overflow:auto}}a{{color:#0c766c}}
svg{{display:block;width:100%;height:260px}}table{{width:100%;font-variant-numeric:tabular-nums;font-size:13px}}
td,th{{text-align:left;padding:5px;border-bottom:1px solid #dee6e8}}@media(max-width:820px){{section{{grid-template-columns:1fr}}}}
</style><main><strong>PROXY　仅供试装评审 · 未实测 · 禁止投产</strong>
<h1>Microban Zero　上胸背板 · Pollen C1</h1>
<b>{mode}　·　几何筛查 {r["result"]}　·　{alerts}</b>
<p>原竖装投影高度余量 {vertical:.1f} mm。将板叠横向移至加深胸件内，本次运动包络间隙下界为 {active:.2f} mm。胸背面向后增加 {r["rear_projection_mm"]:.1f} mm。</p>
<section><article><h2>后视 · 接口与四角压条</h2><svg viewBox="-43 -125 86 50">{connectors(r)}</svg>
橙色 J14 为 TTL 出线口，红色 J3、J11 为 RS-485，不接飞特。紫色压条避开 J13 和 J9。J4 在板背面。<br><a href="pattern.svg">打印 1:1 核孔纸样</a></article>
<article><h2>侧视 · 板叠与线束空间</h2><svg viewBox="-103 -152 88 86">{side(r)}</svg>
从右至左为胸件、ZERO、HAT、线束及护板。橙线示意折弯，灰白轮廓为 USB 检修空间。<br>
护板最小加深 {r["minimum_guard_depth_mm"]:.1f} mm · 首段导线约 {r["wire_to_clip_mm"]:.1f} mm</article></section>
<p>共 {sum(r["grid"].values()):,} 组关节采样，采用逐零件三维包络并集。检修区仅在零位检查。结果不能证明连续全行程、刚度、温升或实机兼容。</p>
<section><article><h2>外部间隙与邻近件 · mm</h2><table><tr><th>区域</th><th>活动件 ≥ 3</th><th>固定件 ≥ 2</th></tr>{rows}</table></article>
<article><h2>装配内部 · 最低 2 mm</h2><table><tr><th>区域</th><th>间隙</th></tr>{internal}</table></article></section>
<p>原板 J14 至 J13、J11 之间的净距为 {r["neighbor_gaps_mm"]["j13_j14"]:.2f}、{r["neighbor_gaps_mm"]["j14_j11"]:.2f} mm。相邻插座按 0.5 mm 筛查。J4 假定插合 {r["header_engagement_mm"]:.2f} mm，须核对实际排针长度。</p>
<p>仅检验插头至首个线夹，四角不使用顶面螺钉。检修按单个内侧 USB 口计算。原胸壳与承力面之间的预期贴合不计入净空。</p>
<a href="summary.json">完整结果</a>　<a href="profile.json">本次尺寸</a>　尺寸来源、额外约束与实测项目见 docs/mount.md
</main></html>"""
    (path / "index.html").write_text(page, encoding="utf-8")
