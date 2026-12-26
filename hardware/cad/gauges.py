"""Low-cost flat coupons. Compare against unloaded parts before printing any links."""

from itertools import product

from hardware.ankle import pattern
from hardware.cad.common import bore, box


def build(a, p):
    t = p.plate
    plate = box((0, 0, 0), (p.width + 2, p.length + 2, t))
    holes = [
        bore((x, y, 0), "z", p.pass_hole, t + 2)
        for x, y in product(
            (-p.bolt_width / 2, p.bolt_width / 2), (-p.bolt_span / 2, p.bolt_span / 2)
        )
    ]
    cutout = bore((0, p.length / 2 - p.shaft_offset, 0), "z", p.disc_diameter + 1, t + 2)
    a.add("gauge_case", plate.cut(cutout, *holes), note="四角壳孔与盘心定位")
    disc = bore((0, 0, 0), "z", p.disc_diameter + 4, t)
    handle = box((0, -p.disc_diameter / 2 - 7, 0), (9, 15, t))
    disc = (
        disc.fuse(handle)
        .clean()
        .cut(
            bore((0, 0, 0), "z", p.center_clearance, t + 2),
            *(bore((x, y, 0), "z", p.pass_hole, t + 2) for x, y in pattern(p.pcd)),
        )
    )
    a.add("gauge_disc", disc, note="双面盘孔与中心螺帽避空")
    board = box((0, 0, 0), (65, 30, t)).cut(
        box((0, 0, 0), (51, 17, t + 2)),
        *(bore((x, y, 0), "z", 2.9, t + 2) for x, y in product((-29, 29), (-11.5, 11.5))),
    )
    a.add("gauge_header", board, note="ZERO 与 C1 四孔中心距")
