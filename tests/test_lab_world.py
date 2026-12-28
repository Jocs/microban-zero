"""Exercise the same JS link math as the browser, before perspective projection."""

import gzip
import json
import shutil
import struct
import subprocess

import mujoco as mj
import numpy as np
import pytest

from mb.console.geometry import geometry
from mb.joints import NAMES, ROOT
from mb.sim import load_model


@pytest.mark.skipif(not shutil.which("node"), reason="requires the console's Node runtime")
def test_world_pose():
    model = load_model(free=True)
    data = mj.MjData(model)
    data.qpos[0] += 0.2
    data.qpos[2] -= 0.03
    data.qpos[3:7] = [2**-0.5, 0, 0, 2**-0.5]
    for i, name in enumerate(NAMES):
        data.joint(name).qpos[0] = 0.1 * np.sin(i)
    mj.mj_forward(model, data)
    mesh = gzip.decompress(geometry())
    links = json.loads(mesh[4 : 4 + struct.unpack_from("<I", mesh)[0]])
    test = """
      import fs from 'node:fs'
      import { transform } from './web/src/viewer/kinematics.js'
      const {links, angles, world} = JSON.parse(fs.readFileSync(0))
      const table = new Map(links.map(l => [l.name, l]))
      links.forEach((l,i)=>{l.parent=table.get(l.parent);l.index=i-1})
      const ground=transform(links,angles,null,world)
      console.log(JSON.stringify({ground, pos:links.map(l=>l.world), rot:links.map(l=>l.turn)}))
    """
    fixture = dict(
        links=links,
        angles=[data.joint(n).qpos[0] for n in NAMES],
        world=dict(root_xyz_m=data.qpos[:3].tolist(), root_quat_wxyz=data.qpos[3:7].tolist()),
    )
    result = json.loads(
        subprocess.check_output(
            ["node", "--input-type=module", "-e", test],
            input=json.dumps(fixture).encode(),
            cwd=ROOT,
        )
    )
    assert result["ground"] == 0
    ids = [model.body("torso").id, *[model.joint(n).bodyid[0] for n in NAMES]]
    np.testing.assert_allclose(result["pos"], data.xpos[ids], atol=1e-7)
    np.testing.assert_allclose(result["rot"], data.xmat[ids].reshape(-1, 3, 3), atol=1e-7)
