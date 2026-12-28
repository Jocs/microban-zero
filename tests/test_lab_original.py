"""The optional XL330 comparison must fail closed without fetching any resources."""

from types import SimpleNamespace

import pytest

from mb.joints import WALK
from training.lab import original
from training.lab.spec import manifest, parameters


def test_missing_and_damaged_original_cannot_replace_zero(tmp_path, monkeypatch):
    monkeypatch.setattr(original, "ROOT", tmp_path)
    monkeypatch.setattr(original.urllib.request, "urlopen", lambda *_: pytest.fail("network"))
    for task in ("weights", "baseline", "original"):
        cfg = manifest("1" * 32, task, parameters(task, {}))
        assert not original.available()[task] and not cfg["release_eligible"]
        assert cfg["physics"]["model"] == "Rhoban Microban XL330"
        with pytest.raises(ValueError, match="make lab-original"):
            original.compare(SimpleNamespace(spec=cfg))
    for name in original.SOURCES:
        path = original.source(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"wrong version")
        with pytest.raises(ValueError, match="摘要不符"):
            original.checked_file(name)
    assert not original.available()["original"]


def test_official_order_phase_and_output_are_strict():
    inp = SimpleNamespace(name="obs", type="tensor(float)", shape=[1, 63])
    out = SimpleNamespace(name="actions", type="tensor(float)", shape=[1, 18])
    meta = dict.fromkeys(original.METADATA, "")
    meta.update(
        joint_names=",".join(["head", *WALK]),
        command_names="twist",
        action_scale="1.0",
        observation_names="base_ang_vel,projected_gravity,joint_pos,joint_vel,actions,command",
        default_joint_pos=",".join(str(i / 100) for i in range(19)),
        run_path="private path",
    )
    session = SimpleNamespace(
        get_inputs=lambda: [inp],
        get_outputs=lambda: [out],
        get_modelmeta=lambda: SimpleNamespace(custom_metadata_map=meta),
    )
    info = original.describe_policy(session)
    assert info["action_order"] == list(WALK)
    assert info["reference_rad"] == [i / 100 for i in range(1, 19)] + [0]
    assert "private path" not in str(info)
    for change in (
        {"joint_names": ",".join(["head", *reversed(WALK)])},
        {"action_scale": "0.25"},
        {"phase": "extra"},
        {"default_joint_pos": "nan," * 18 + "0"},
    ):
        initial = meta.copy()
        meta.update(change)
        with pytest.raises(ValueError):
            original.describe_policy(session)
        meta.clear()
        meta.update(initial)
    for node, shape in ((inp, [1, 65]), (out, [1, 19]), (inp, [1, 61])):
        old, node.shape = node.shape, shape
        with pytest.raises(ValueError, match="63→18"):
            original.describe_policy(session)
        node.shape = old
