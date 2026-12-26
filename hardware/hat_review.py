"""Check the pinned C1 production files. Keep JoyandAI photo estimates for comparison only."""

import csv
import re
from itertools import product

import numpy as np

# Manually marked pixel centres (TL, TR, BL, BR) and silhouettes on the original
# 1510 x 979 image. Only coplanar points can be rectified by the same homography.
IMAGE = "https://makerobots.oss-cn-shenzhen.aliyuncs.com/images/guides/1796466331370-baxv4t.webp"
IMAGE_SHA = "b372c97eb3e229ff2c9c3948926e11d53d0538eac5505bc769ac3fdcdf6b5246"
HOLES = [(438, 225), (1179, 224), (437, 522), (1180, 521)]
BOUNDS = {
    "J13": (385, 350, 448, 481),
    "J14": (452, 349, 511, 481),
    "J11": (510, 385, 569, 498),
    "J3": (570, 384, 631, 498),
    "J15": (539, 498, 628, 566),
    "U11": (664, 318, 725, 361),
    "outline": (393, 169, 1224, 564),
}


def rectifier(holes):
    # Board right/down map to torso +Y/+Z. Origin at the mount pattern centre.
    a, b = [], []
    for (u, v), (y, z) in zip(
        holes, [(-29, -11.5), (29, -11.5), (-29, 11.5), (29, 11.5)], strict=True
    ):
        a.extend([[u, v, 1, 0, 0, 0, -y * u, -y * v], [0, 0, 0, u, v, 1, -z * u, -z * v]])
        b.extend([y, z])
    transform = np.append(np.linalg.solve(a, b), 1).reshape(3, 3)

    def convert(uv):
        p = np.column_stack([uv, np.ones(len(uv))]) @ transform.T
        return p[:, :2] / p[:, 2:]

    return convert


def photo_estimate():
    convert = rectifier(HOLES)
    estimates = {}
    for ref, (u, v, u1, v1) in BOUNDS.items():
        pts = convert(list(product([u, u1], [v, v1])))
        estimates[ref] = np.stack([pts.min(0), pts.max(0)]).round(2).tolist()
    pins = convert([(503, 207), (1115, 208)])
    return {
        "source": IMAGE,
        "sha256": IMAGE_SHA,
        "holes_px": HOLES,
        "bounds_px": BOUNDS,
        "assumed_pitch_mm": [58, 23],
        "header_pitch_estimate_mm": round(float(np.linalg.norm(pins[1] - pins[0]) / 19), 3),
        "estimated_yz_bounds_mm": estimates,
        "u11_model": "UNVERIFIED",
        "kind": "PHOTO_ESTIMATE",
    }


# Pin equivalence classes. TH1 and R33 are in series with DATA, not +BATT.
C1_NETS = {
    "GND": "J4.6 J13.1 J14.1 J3.1 J11.1 R15.1",
    "+BATT": "J13.2 J14.2 J3.2 J11.2 U9.2 U9.3",
    "+5V": "J4.2 J4.4 Q2.3 U10.6",
    "+3V3": "J4.1 R14.1 U11.7",
    "Net-(U11-SDO1)": "R14.2 U11.15",
    "Net-(U11-SDO2)": "R15.2 U11.10",
    "/Schematic/Audio/IO_02": "J4.3 J5.3 U11.9",
    "/Schematic/Audio/IO_03": "J4.5 J5.4 U11.8",
    "/Schematic/Audio/IO_14": "J4.8 U7.2 U8.4 R27.1",
    "/Schematic/Audio/IO_15": "J4.10 U5.4",
    "/Schematic/Dynamixel/Dynamixel_dir": "Q1.3 U6.1 U7.1 U8.3",
    "Net-(R32-Pad2)": "U7.4 U6.2 R33.1",
    "Net-(D4-K)": "R33.2 TH1.1",
    "Net-(J13-Pin_3)": "J13.3 J14.3 TH1.2",
    "Net-(J11-Pin_3)": "J3.3 J11.3 U8.6",
    "Net-(J11-Pin_4)": "J3.4 J11.4 U8.7",
}


def check_nets(footprints):
    """Check pin numbers on the locked KiCad design, independent of cable orientation."""
    nets = {}
    for ref, footprint in footprints.items():
        for pad in footprint.split('(pad "')[1:]:
            pin = pad.split('"', 1)[0]
            if match := re.search(r'\(net \d+ "([^"]+)"\)', pad.split("\n\t\t)")[0]):
                nets[f"{ref}.{pin}"] = match[1]
    for net, pins in C1_NETS.items():
        for pin in pins.split():
            if nets.get(pin) != net:
                raise ValueError(f"C1 {pin} 应连接 {net}，请复核电路和线束")
    return {key: pins.split() for key, pins in C1_NETS.items()}


def check_mount(geometry, thickness, sockets, profile):
    """Keep the default carrier dimensions tied to the actual production drawing."""
    centers = np.array(geometry["mount_centers_mm"])
    checks = {
        "PCB": (
            [*geometry["outline_mm"], thickness],
            [profile.hat_length, profile.hat_width, profile.hat_thickness],
        ),
        "J4": (np.ptp(centers, axis=0), [profile.hat_hole_pitch_y, profile.hat_hole_pitch_z]),
        "center": (-centers.mean(0), [profile.hat_center_y, profile.hat_center_z]),
    }
    for ref, data in sockets.items():
        bounds = np.array(data["body_yz_mm"])
        height = profile.socket_height if data["bus"] == "TTL" else profile.rs485_height
        location = [getattr(profile, ref.lower() + suffix) for suffix in ("_y", "_z")]
        checks[ref] = (
            [*bounds.mean(0), *np.ptp(bounds, axis=0)],
            [*location, profile.socket_width, height],
        )
    for label, (actual, expected) in checks.items():
        if not np.allclose(actual, expected, atol=0.001, rtol=0):
            raise ValueError(f"C1 {label} 与默认背板尺寸不符，请复核安装图")


def production_check(pcb, bom, pos, geometry, profile):
    def parts(path):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return {
                ref.strip(): row
                for row in csv.DictReader(stream)
                for ref in row["Designator"].split(",")
            }

    components, positions = parts(bom), parts(pos)
    text = pcb.read_text()
    if '(rev "C1")' not in text.split("(layers")[0]:
        raise ValueError("需要 Pollen C1 生产文件")
    footprints = {
        re.search(r'\(property "Reference" "(.*?)"', part)[1]: part
        for part in text.split('(footprint "')[1:]
    }
    nets = check_nets(footprints)
    for ref, value in {
        "U11": "BMI088",
        "U9": "AP63205",
        "R14": "0R",
        "R15": "0R",
        "R33": "150R",
        "TH1": "100R thermistor",
    }.items():
        if (
            components[ref]["Value"] != value
            or f'(property "Value" "{value}"' not in footprints[ref]
        ):
            raise ValueError(f"C1 {ref} 物料变化")
    thickness = float(re.search(r"\(thickness ([\d.]+)\)", text)[1])
    origin = np.array(re.search(r"\(aux_axis_origin ([\d.]+) ([\d.]+)\)", text).groups(), float)
    posts = np.array(geometry["mount_centers_mm"])
    posts -= posts.mean(0)
    sockets = {}
    for ref in ("U11", "J13", "J14", "J3", "J11"):
        f = footprints[ref]
        x, y, angle = map(float, re.search(r"\(at ([\d.]+) ([\d.]+) (-?[\d.]+)\)", f).groups())
        row = positions[ref]
        # POS coordinates are relative to the drill origin with positive Y pointing up.
        xy = origin + [float(row["Mid X"]), -float(row["Mid Y"])]
        # The assembly file gives the centre of the pad row. The JST footprint
        # origin is pin 1. KiCad +90 degrees runs the row towards decreasing Y.
        count = {"J13": 3, "J14": 3, "J3": 4, "J11": 4}.get(ref, 1)
        placement = [x, y - (count - 1) * 2.5 / 2]
        if (
            row["Layer"] != "top"
            or float(row["Rotation"]) != 90
            or not np.allclose(xy, placement, atol=1e-5, rtol=0)
        ):
            raise ValueError(f"C1 {ref} 生产坐标变化")
        if ref == "U11":
            continue
        package = f"JST_EH_B{count}B-EH-A_1x0{count}_P2.50mm_Vertical"
        if (
            angle != 90
            or not f.startswith(f'Connector_JST:{package}"')
            or components[ref]["Footprint"] != package
            or components[ref]["Quantity"] != "2"
        ):
            raise ValueError(f"请复核 C1 {ref} 封装和贴片表")
        (fab,) = (r for r in f.split("(fp_rect")[1:] if '(layer "F.Fab")' in r.split("\n\t\t)")[0])
        points = np.array(re.findall(r"\((?:start|end) ([\d.-]+) ([\d.-]+)\)", fab), dtype=float)
        edges = (
            np.array([x, y]) - geometry["mount_origin_mm"] + points @ np.array([[0, -1], [1, 0]])
        )
        low, high = edges.min(0), edges.max(0)
        gaps = np.linalg.norm(posts - np.clip(posts, low, high), axis=1) - 2.5
        sockets[ref] = {
            "bus": "TTL" if count == 3 else "RS485",
            "body_yz_mm": np.stack([low, high]).round(3).tolist(),
            "gap_to_5mm_head_mm": round(float(gaps.min()), 3),
        }
    check_mount(geometry, thickness, sockets, profile)
    return {
        "revision": "ASE01187-C1",
        "thickness_mm": thickness,
        "u11_bom": components["U11"]["Value"],
        "sockets": sockets,
        "nets": nets,
        "electrical_fit": "UNVERIFIED",
        "physical_fit": "BLOCKED",
    }
