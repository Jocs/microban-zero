"""An unreadable timestamp must only exclude its own run from the catalogue."""

from mb.console.lab import Lab
from training.lab import state
from training.lab.clips import template
from training.lab.spec import manifest, parameters
from training.lab.storage import write


def test_invalid_created_does_not_hide_runs_or_break_clip_links(tmp_path):
    lab = Lab(tmp_path, enabled=True)
    clip = lab.library.save(clip=template()["clip"])
    ref = dict(id=clip["id"], version=1)
    options = parameters("trial", {})

    def trial(index, **fields):
        run_id = f"{index:032x}"
        folder = lab.path(run_id)
        spec = manifest(run_id, "trial", options, clip=ref)
        del spec["created"]
        write(folder / "manifest.json", dict(spec, **fields))
        write(folder / "status.json", state.initial(run_id))
        return run_id

    newest = trial(1, created=1.5)
    oldest = trial(2, created=0)
    trial(3)
    for index, bad in enumerate([None, True, "123", [], {}], start=4):
        trial(index, created=bad)

    page = lab.list()
    assert page["total"] == 2
    assert [item["run_id"] for item in page["items"]] == [newest, oldest]
    assert lab.list(since=1)["items"] == page["items"][:1]
    assert lab.list(kind="clips")["items"][0]["trial"] == newest
