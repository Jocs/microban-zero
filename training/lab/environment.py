"""Self-test the isolated CPU environment at installation time, outside the console."""

import json
import platform
import sys
from pathlib import Path

from mb.joints import ROOT

VENV = ROOT / "local/training/lab"
PYTHON = VENV / "bin/python"


def ready():
    marker = VENV / "ready.json"
    return (
        PYTHON.is_file()
        and marker.is_file()
        and not marker.is_symlink()
        and (VENV / "lib/python3.12/site-packages/torch/__init__.py").is_file()
    )


def platform_info():
    import os
    import subprocess

    def sysctl(key):
        return subprocess.check_output(["/usr/sbin/sysctl", "-n", key], text=True).strip()

    mac = sys.platform == "darwin"
    return dict(
        architecture=platform.machine(),
        cpu=sysctl("machdep.cpu.brand_string") if mac else platform.processor(),
        system="macOS " + platform.mac_ver()[0] if mac else platform.platform(),
        python=platform.python_version(),
        memory_bytes=int(sysctl("hw.memsize"))
        if mac
        else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
        temperature_c=None,
        power_w=None,
    )


if __name__ == "__main__":
    import mujoco
    import numpy
    import onnx
    import onnxruntime
    import torch

    from mb.sim import load_model
    from training.task import validate

    validate(load_model(free=True))
    torch.set_num_threads(1)
    if not torch.isfinite(torch.ones(1, device="cpu")).all():
        raise ValueError("PyTorch CPU 检查失败")
    report = dict(
        **platform_info(),
        torch=str(torch.__version__),
        mujoco=mujoco.__version__,
        numpy=numpy.__version__,
        onnx=onnx.__version__,
        ort=onnxruntime.__version__,
    )
    print(report)
    if Path(sys.prefix).resolve() == VENV.resolve():
        (VENV / "ready.json").write_text(json.dumps(report))
