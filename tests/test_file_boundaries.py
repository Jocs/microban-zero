"""Keep the console and training file contracts stable across shared infrastructure."""

import json
import os

import pytest

from mb.console import files, lab, profiles
from mb.console.server import serialize
from training.lab import storage


@pytest.mark.parametrize("resolve", [files.local, storage.local])
def test_paths_reject_symlinks_at_every_level(tmp_path, resolve):
    root = tmp_path / "workspace"
    root.mkdir()
    (tmp_path / "alias").symlink_to(root)
    (root / "alias").symlink_to(tmp_path)
    assert resolve(root, "runs", "demo/log") == root / "runs/demo/log"
    for base, name in [
        (root, "../runs"),
        (root, tmp_path),
        (tmp_path / "alias", "runs"),
        (root, "alias/records"),
    ]:
        with pytest.raises(ValueError):
            resolve(base, name)


@pytest.mark.parametrize(
    "raw, message",
    [('{"v":1,"v":2}', "日志字段重复"), ('{"v":NaN}', "非有限"), ('{"v":1e500}', "非有限")],
)
def test_logs_and_lab_reject_ambiguous_json(tmp_path, raw, message):
    path = tmp_path / "ticks.jsonl"
    path.write_text(raw)
    with pytest.raises(ValueError, match=message):
        list(files.lines(path))
    with pytest.raises(ValueError, match=message):
        storage.decode(raw)


def test_malformed_log_retains_offset_while_request_error_is_localized(tmp_path):
    path = tmp_path / "ticks.jsonl"
    path.write_text('{"x":')
    with pytest.raises(json.JSONDecodeError) as error:
        list(files.lines(path))
    assert error.value.pos == 5
    with pytest.raises(ValueError, match="JSON 格式错误"):
        storage.decode(path.read_bytes())


def test_wire_and_profile_encodings():
    record = {"b": "示例", "a": 2}
    assert serialize(record) == storage.encode(record) == '{"b":"示例","a":2}'.encode()
    assert profiles.encode(record) == '{\n  "a": 2,\n  "b": "示例"\n}\n'.encode()


@pytest.mark.parametrize("save", [profiles.atomic, storage.atomic])
def test_replace_failure_keeps_previous_version_and_removes_tempfile(tmp_path, monkeypatch, save):
    path = tmp_path / "record"
    path.write_bytes(b"original")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        save(path, b"replacement")
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]


def test_workspace_lock_contends_with_raw_descriptor_and_releases_on_exception(tmp_path):
    path = tmp_path / "runs" / ".mb-work.lock"
    with pytest.raises(RuntimeError), storage.locked(path):
        with pytest.raises(ValueError, match="已有任务执行中"):
            lab.exclusive(tmp_path)
        raise RuntimeError
    fd = lab.exclusive(tmp_path)
    try:
        with pytest.raises(BlockingIOError), storage.locked(path):
            pytest.fail("concurrent lock acquisition")
    finally:
        os.close(fd)
