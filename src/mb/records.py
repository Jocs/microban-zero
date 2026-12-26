"""Bounded log writer. A slow or failed disk must never stall a control tick."""

import json
import sys
import uuid
from pathlib import Path
from queue import Full, Queue
from threading import Thread

from .assets import CAD_HASH, MODEL_HASH, ORIGIN
from .joints import CONFIG_HASH


def metadata(backend, scenario, seed=0):
    return dict(
        run_id=uuid.uuid4().hex,
        version="0.1.0",
        python=sys.version.split()[0],
        backend=backend,
        scenario=scenario,
        seed=seed,
        upstream=ORIGIN["commit"],
        asset_sha256=MODEL_HASH,
        cad_sha256=CAD_HASH,
        joint_sha256=CONFIG_HASH,
    )


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


class JsonLog:
    def __init__(self, path, capacity=1024):
        self.path = Path(path)
        self.queue = Queue(maxsize=capacity)
        self.thread = Thread(target=self._drain, daemon=True)
        self.error = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("w", encoding="utf-8")
        self.thread.start()
        return self

    def _drain(self):
        try:
            with self.file as stream:
                while (row := self.queue.get()) is not None:
                    if self.error is None:
                        try:
                            stream.write(
                                json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n"
                            )
                        except (
                            OSError,
                            TypeError,
                            ValueError,
                            OverflowError,
                            RecursionError,
                        ) as exc:
                            self.error = exc
        except OSError as exc:
            self.error = exc

    def write(self, row):
        if self.error:
            raise self.error
        try:
            self.queue.put_nowait(row)
        except Full as exc:
            raise BufferError("Log queue full") from exc

    def __exit__(self, *args):
        self.queue.put(None)
        self.thread.join()
        if self.error:
            raise self.error
