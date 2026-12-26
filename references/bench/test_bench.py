"""所有数值均为单元测试构造的输入，不是可用标定。"""
import json
import tempfile
import unittest
from pathlib import Path
from bench import HERE, budget, check, logs, read, rotation


def example():
    c = read(HERE/"calibration.template.json")
    c["hat_revision"] = "simulation only"
    c["imu"].update(type="mock",i2c_bus=3,rotation_body_from_imu=[[1,0,0],[0,1,0],[0,0,1]],
                    gyro_bias_rad_s=[0.,0.,0.])
    for j in c["joints"]:
        j.update(fw="mock",mode=4,zero_tick=2048,sign=1,min_deg=-1,max_deg=1,
                 max_rate_deg_s=1,commissioned=True)
    return c


class BenchTests(unittest.TestCase):
    def test_geometry(self):
        g=read(HERE/"reference-geometry.json")
        self.assertEqual(len(g["link_mass_g"]),24)
        self.assertAlmostEqual(sum(g["link_mass_g"].values()),818.909544)
        joints=g["joints"]
        self.assertEqual(len(joints),19)
        self.assertEqual({j["name"]:j["id"] for j in joints},
                         {r["joint"]:r["microban_id"] for r in read(HERE/"joint-crosswalk.json")["rows"]})
        for j in joints:
            self.assertIn(j["parent"],g["link_mass_g"])
            self.assertIn(j["child"],g["link_mass_g"])
            self.assertEqual(len(j["xyz_mm"]),3)
            self.assertEqual(len(j["rpy_rad"]),3)
            self.assertEqual(j["axis_local"],[0,0,1])
            self.assertLess(*j["reference_only_range_deg"])
    def test_crosswalk(self):
        rows=read(HERE/"joint-crosswalk.json")["rows"]
        self.assertEqual(len(set(r["mozi_id"] for r in rows)),19)
        self.assertEqual(next(r["mozi_id"] for r in rows if r["microban_id"]==14),13)
        self.assertEqual(sorted(r["microban_walk_index"] for r in rows if r["joint"]!="head"),list(range(18)))
    def test_template(self):
        self.assertEqual(len(check(read(HERE/"calibration.template.json"))["missing"]),22)
        self.assertEqual(check(example())["missing"],[])
    def test_budget(self):
        self.assertEqual(budget(19)["wire_ms_at_1Mbps"],5.86)
        self.assertEqual(budget(6)["stall_A_sum_7V4"],12)
        with self.assertRaises(ValueError):
            budget(0)
    def test_invalid_joint(self):
        for patch in ({"id":12},{"sign":0},{"zero_tick":4095},{"max_deg":360},{"mode":2},{"max_rate_deg_s":0}):
            c=example()
            c["joints"][0].update(patch)
            with self.assertRaises(ValueError):
                check(c)
    def test_rotation(self):
        self.assertFalse(rotation([[1,0,0],[0,1,0],[0,0,-1]]))
        self.assertTrue(rotation([[0,-1,0],[1,0,0],[0,0,1]]))
    def test_order(self):
        c=example()
        c["reference_policy"]["joint_order"].reverse()
        with self.assertRaises(ValueError):
            check(c)
    def test_log(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/"mock.jsonl"
            def run(stamps):
                f.write_text("".join(json.dumps(dict(start_ms=t,work_ms=2 if i==0 else 21,
                    imu_age_ms=4,bus_errors=i,imu_fresh=(i==0)))+"\n" for i,t in enumerate(stamps)),encoding='utf8')
                return logs(f)
            data=run([0,30])
            self.assertEqual(data["work_ms"]["p99"],21)
            for key in ("intervals_ge_30ms","bus_errors","stale_imu","work_ge_20ms"):
                self.assertEqual(data[key],1)
            with self.assertRaises(ValueError):
                run([0,0])


if __name__=="__main__":
    unittest.main()
