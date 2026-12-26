"""Fast offline checks. The optional solid geometry test lives under hardware/."""

import json

import numpy as np
import pytest

from hardware.ankle import ANGLES, Fit, pattern, pose
from hardware.compare import HERE, verified_files


def test_bolt_circle():
    d = Fit()
    points = np.array(pattern(d.pcd))
    assert points.shape == (8, 2)
    np.testing.assert_allclose(np.linalg.norm(points, axis=1), 6)
    chords = np.linalg.norm(np.roll(points, 1, axis=0) - points, axis=1)
    assert np.min(chords) > d.pass_hole
    assert d.center_clearance > 5  # Modelled screw head
    assert d.face_span > d.depth


def test_local_roll_follows_pitch():
    frames = pose(90, 90)
    np.testing.assert_allclose(frames["tibia"], np.eye(3))
    np.testing.assert_allclose(frames["carrier"][:, 0], [0, 0, -1], atol=1e-12)
    np.testing.assert_allclose(frames["foot"][:, 1], [1, 0, 0], atol=1e-12)
    assert len(ANGLES) ** 2 == 81
    for p in ANGLES:
        for r in ANGLES:
            axes = pose(p, r)
            np.testing.assert_allclose(axes["foot"][:, 0], axes["carrier"][:, 0])
            np.testing.assert_allclose(np.linalg.det(axes["foot"]), 1)


@pytest.mark.parametrize(
    "change",
    [
        {"pcd": 15},
        {"plate": 0},
        {"shaft_offset": 50},
        {"plug_length": float("nan")},
        {"width": True},
        {"roll_offset": 40},
        {"bolt_width": 22},
        {"face_span": 20},
    ],
)
def test_invalid_dimensions(change):
    with pytest.raises(ValueError):
        Fit(**change)


def test_source_check_fails_closed(tmp_path):
    with pytest.raises(FileNotFoundError):
        list(verified_files(tmp_path))
    sources = json.loads((HERE / "sources.json").read_text())
    first, group = next(iter(sources.items()))
    path = tmp_path / first.split("/")[-1] / next(iter(group["sha256"]))
    path.parent.mkdir(parents=True)
    path.write_text("corrupt")
    with pytest.raises(ValueError, match="SHA256"):
        list(verified_files(tmp_path))
    assert path.read_text() == "corrupt"


def test_failed_raw_download_uses_same_commit_and_checks_digest(tmp_path, monkeypatch):
    import subprocess

    from hardware import compare

    def unavailable(cmd):
        raise subprocess.CalledProcessError(22, cmd)

    calls = []
    monkeypatch.setattr(compare.subprocess, "check_output", unavailable)

    def changed(repo, commit, name):
        calls.append((repo, commit, name))
        return b"untrusted"

    monkeypatch.setattr(compare, "git_blob", changed)
    with pytest.raises(ValueError, match="SHA256"):
        list(verified_files(tmp_path, fetch=True, suffixes=("drawing.webp",)))
    repo = "ftservo/ftservo-wiki"
    expected = json.loads((HERE / "sources.json").read_text())[repo]
    assert calls == [
        (repo, expected["commit"], "docs/products/models/hd-1910-c001/images/drawing.webp")
    ]
    assert not list(tmp_path.rglob("drawing.webp"))
