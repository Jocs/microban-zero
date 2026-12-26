"""Original printable solids in assembly coordinates, in mm.

The indices refer only to the pinned Rhoban STEP read by OCP 7.8.1.1. No
XL330, PCB or other bought-in part is extracted for the derived print set.
"""

from functools import lru_cache

import cadquery as cq

from hardware.cad import check
from hardware.compare import HERE, verified_files

# Left and right are defined from the robot's perspective (+Y on the left).
INDEX = {
    "head": 110,
    "pelvis": 201,
    "trunk_top": 202,
    "board_spacer_1": 236,
    "board_spacer_2": 234,
    "board_spacer_3": 219,
    "board_spacer_4": 210,
    "chest": 228,
    "left_arm_bearing_support": 205,
    "right_arm_bearing_support": 192,
    "left_shoulder": 169,
    "right_shoulder": 66,
    "left_humerus": 96,
    "right_humerus": 101,
    "left_radius": 86,
    "right_radius": 40,
    "left_hip": 42,
    "right_hip": 30,
    "left_hip_dbl_block": 76,
    "right_hip_dbl_block": 149,
    "left_femur": 244,
    "right_femur": 265,
    "left_tibia": 131,
    "right_tibia": 182,
    "left_ankle_dbl_block": 12,
    "right_ankle_dbl_block": 123,
    "left_foot": 158,
    "right_foot": 18,
    "left_ankle_idle_horn": 0,
    "right_ankle_idle_horn": 118,
    "left_hip_idle_horn": 74,
    "right_hip_idle_horn": 150,
    "left_ankle_idle_cap": 2,
    "right_ankle_idle_cap": 116,
    "left_hip_idle_cap": 68,
    "right_hip_idle_cap": 146,
    "left_ankle_spacer": 9,
    "right_ankle_spacer": 125,
    "left_hip_spacer": 80,
    "right_hip_spacer": 154,
}


def source(fetch=False):
    (path,) = verified_files(HERE.parent / "local/mech", fetch, ("cad/microban.step",))
    return path


@lru_cache(maxsize=1)
def originals():
    shapes = cq.importers.importStep(str(source())).val().Solids()
    if len(shapes) != 275:
        raise ValueError("Unexpected Microban assembly structure")
    return {name: shapes[i] for name, i in INDEX.items()}


def solid(name):
    return originals()[name].copy()


def changes(models):
    """Compare closed meshes in the same frame, before orienting the prints."""
    result = {}
    for name, model in models.items():
        if name not in INDEX:
            continue
        before = check.manifold(check.mesh(originals()[name], name), name)
        after = check.manifold(model, name)
        common = check.intersection(before, after, name)
        result[name] = {
            "step_solid_index": INDEX[name],
            "original_mm3": round(before.volume(), 3),
            "common_mm3": round(common, 3),
            "adapted_mm3": round(after.volume(), 3),
        }
    return result
