import numpy as np
import pytest

from training.lab.vector import Vector


def test_spawn_order_reset_and_independence():
    rng = np.random.default_rng(91)
    n = 3
    with Vector(n, 0, 73, "velocity") as serial, Vector(n, 2, 73, "velocity") as parallel:
        np.testing.assert_array_equal(serial.obs, parallel.obs)
        resets = 0
        for k in range(125):
            actions = rng.normal(0, 0.45, (n, 18)).astype(np.float32)
            commands = rng.normal(0, 0.1, (n, 3))
            a = serial.step(actions, 0.8, commands=commands)
            b = parallel.step(actions, 0.8, commands=commands)
            for i in range(3):
                np.testing.assert_allclose(
                    a[i], b[i], atol=1e-7, rtol=0, err_msg=f"step={k}, field={i}"
                )
            assert a[3] == b[3], f"first mismatch at {k}"
            resets += int((a[2] == 0).sum())
        assert resets
        first, second = serial.lanes[:2]
        mass = second.env.model.body_mass.copy()
        first.reset()
        np.testing.assert_array_equal(second.env.model.body_mass, mass)
        for field in (
            "body_mass",
            "body_inertia",
            "geom_friction",
            "actuator_gainprm",
            "actuator_forcerange",
        ):
            assert not np.shares_memory(
                getattr(first.env.model, field), getattr(second.env.model, field)
            )
        process = parallel.groups[0][0]
        process.terminate()
        process.join(5)
        with pytest.raises((OSError, RuntimeError)):
            parallel.step(actions, 0.9)
