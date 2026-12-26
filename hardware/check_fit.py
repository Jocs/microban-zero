# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["manifold3d==4.0.0", "numpy==2.3.5"]
# ///
"""Optional CSG integration checks. No downloads of CAD or writes of production assets."""

import unittest

from ankle import Fit, analyze, assembly


class FitTests(unittest.TestCase):
    def test_sweep(self):
        fit = Fit()
        parts = assembly(fit)
        for _, _, solid in parts.values():
            self.assertGreater(solid.volume(), 0)
        self.assertEqual(parts["脚底"][2].bounding_box(), (-41.5, -22.5, -23, 48.5, 22.5, -20.6))
        report = analyze(parts, fit)
        self.assertFalse(report["production_allowed"])
        self.assertEqual(len(report["samples"]), 81)
        self.assertEqual(report["collision_count"], 0)
        self.assertEqual(report["result"], "PASS")

    def test_short_fork_collides(self):
        fit = Fit(sole_depth=15)
        report = analyze(assembly(fit), fit)
        self.assertEqual(report["result"], "FAIL")
        self.assertGreater(report["collision_count"], 0)
        self.assertLess(report["collision_count"], 81)
        self.assertTrue(any(s["pairs"]["carrier/foot"][1] > 0 for s in report["samples"]))

    def test_housings_overlap(self):
        fit = Fit(roll_offset=19)
        with self.assertRaisesRegex(ValueError, "刚性零件存在重叠"):
            analyze(assembly(fit), fit)


if __name__ == "__main__":
    unittest.main()
