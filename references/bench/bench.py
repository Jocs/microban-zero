#!/usr/bin/env python3
"""离线检查。只读文件，不打开串口或 I²C，不发任何动作。Python 3.10+。"""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def valid_num(x):
    return type(x) in (float, int) and math.isfinite(x)


def is_vec(v):
    return isinstance(v, list) and len(v) == 3 and all(valid_num(x) for x in v)


def rotation(r):
    if not isinstance(r, list) or len(r) != 3 or not all(is_vec(v) for v in r):
        return False
    a, b, c = r
    if any(abs(sum(x*y for x, y in zip(u, v)) - (i == j)) > .001
           for i, u in enumerate(r) for j, v in enumerate(r)):
        return False
    return sum((a[(i+1) % 3]*b[(i+2) % 3]-a[(i+2) % 3]*b[(i+1) % 3])*c[i]
               for i in range(3)) > .999


def budget(n):
    require(type(n) is int and 1 <= n <= 19, "舵机数应为 1–19")
    query, reply, write = 8+n, 21*n, 8+8*n
    return dict(nodes=n, request_bytes=query, response_bytes=reply, write_bytes=write,
                wire_ms_at_1Mbps=round((query+reply+write)*.01, 3),
                rated_A_sum_7V4=round(.9*n, 2), stall_A_sum_7V4=2*n,
                note="仅协议线时与规格算术和，未计收发间隔、IMU、调度及推理。电流不是电池实测。")


def check(cfg):
    rows = read(HERE/"joint-crosswalk.json")["rows"]
    ref = {r["joint"]: r["microban_id"] for r in rows}
    order = [r["joint"] for r in sorted((r for r in rows if r["microban_walk_index"] is not None),
                                        key=lambda r: r["microban_walk_index"])]
    joints = cfg["joints"]
    require(cfg["schema"] == "microban.zero3w.bench.1" and cfg["motion_enabled"] is False,
            "仅支持禁用运动的台架模板")
    require(cfg["servo_type"] == "HD-1910-C001", "舵机型号不符")
    require(len(joints) == len(rows) == len(ref) == 19 and
            all(type(j["id"]) is int for j in joints) and {j["name"]:j["id"] for j in joints} == ref,
            "关节或 ID 缺失、重复或与 Microban 不同")
    policy = cfg["reference_policy"]
    require(len(order) == 18 and policy["joint_order"] == order and
            policy["control_hz"] == 50 and policy["head_independent"] is True,
            "不符合本方案的 main 行走接口")
    imu = cfg["imu"]
    missing = []
    if not (isinstance(cfg["hat_revision"], str) and cfg["hat_revision"].strip()):
        missing.append("HAT 版本")
    if not (isinstance(imu["type"], str) and imu["type"].strip() and
            type(imu["i2c_bus"]) is int and imu["i2c_bus"] >= 0):
        missing.append("IMU 型号或 I²C 总线号")
    if not rotation(imu["rotation_body_from_imu"]) or not is_vec(imu["gyro_bias_rad_s"]):
        missing.append("IMU 旋转矩阵或零偏")
    for j in joints:
        name = j["name"]
        if not all(j[k] is not None for k in ("fw","mode","zero_tick","sign","min_deg",
                                               "max_deg","max_rate_deg_s")):
            missing.append(name+" 未填全")
            continue
        require(isinstance(j["fw"],str) and j["fw"].strip() and
                type(j["mode"]) is int and j["mode"] in (0, 4), name+" 固件或模式")
        require(type(j["zero_tick"]) is int and 0 <= j["zero_tick"] <= 4095 and
                type(j["sign"]) is int and j["sign"] in (-1, 1), name+" 零位或方向")
        lo, hi, rate = j["min_deg"], j["max_deg"], j["max_rate_deg_s"]
        require(all(map(valid_num, [lo,hi,rate])) and lo < hi and rate > 0, name+" 限位或限速")
        for deg in (lo,hi):
            tick = round(j["zero_tick"] + j["sign"] * deg*4096/360)
            require(0 <= tick <= 4095, name+" 单圈超限，拒绝取模")
        if j["commissioned"] is not True:
            missing.append(name+" 未签核")
    return dict(missing=missing, motion_enabled=False,
                note="仅查格式和局部一致性，不能验证实物方向、固件、碰撞、参数安全性或使能条件。")


def logs(path):
    times, ages, stamps, errors, stale = [], [], [], 0, 0
    with Path(path).open(encoding="utf-8") as stream:
        for i, line in enumerate(stream, 1):
            row = json.loads(line)
            t, work, age, bad = (row[k] for k in ("start_ms","work_ms","imu_age_ms","bus_errors"))
            require(all(valid_num(v) and v >= 0 for v in [t, work, age]) and
                    type(bad) is int and bad >= 0, f"第 {i} 行数值非法")
            require(not stamps or t > stamps[-1], f"第 {i} 行起始时间未递增")
            require(type(row["imu_fresh"]) is bool, f"第 {i} 行 imu_fresh 应为布尔值")
            stamps.append(t)
            times.append(work)
            ages.append(age)
            errors += bad
            stale += int(not row["imu_fresh"])
    require(len(times) >= 2, "至少需要两个周期")
    gaps = [b-a for a,b in zip(stamps,stamps[1:])]
    def stats(v):
        x = sorted(v)
        return {f"p{p}":round(x[math.ceil(p*len(x)/100)-1], 4) for p in (50,95,99,100)}
    return dict(frames=len(times), elapsed_s=(stamps[-1]-stamps[0])/1000, work_ms=stats(times),
                interval_ms=stats(gaps), imu_age_ms=stats(ages), work_ge_20ms=sum(x>=20 for x in times),
                intervals_ge_30ms=sum(g>=30 for g in gaps), bus_errors=errors, stale_imu=stale,
                note="这是统计摘要，不能替代故障记录、示波器波形或人工放行。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd", required=True)
    bus = subs.add_parser("budget")
    bus.add_argument("n", type=int, default=19, nargs="?")
    cal = subs.add_parser("audit")
    cal.add_argument("file", nargs="?", default=HERE/"calibration.template.json")
    log = subs.add_parser("log")
    log.add_argument("file")
    subs.add_parser("geometry")
    args = parser.parse_args()
    if args.cmd == "geometry":
        g = read(HERE/"reference-geometry.json")
        lengths = {j["name"]: round(math.dist(j["xyz_mm"],[0,0,0]),4)
                   for j in g["joints"] if j["name"].endswith(("_knee","_ankle_pitch"))}
        out = dict(reference_mass_g=round(sum(g["link_mass_g"].values()),6),
                   local_origin_distances_mm=lengths, note=g["notes"])
    elif args.cmd == "budget":
        out = budget(args.n)
    elif args.cmd == "audit":
        out = check(read(args.file))
    else:
        out = logs(args.file)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 2 if out.get("missing") else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as exc:
        print(f"检查失败：{exc}", file=sys.stderr)
        sys.exit(1)
