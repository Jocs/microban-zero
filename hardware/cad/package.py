"""Collect the generated trial kit. Only the CAD build stage writes the source directory."""

import json
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def bundle(root):
    """Keep the archive usable without Python, the upstream CAD or proprietary packages."""
    report = json.loads((root / "inspection.json").read_text())
    if report["stage"] != "TRIAL_ONLY" or report["production_allowed"] is not False:
        raise ValueError("Only dry-fit parts can be packaged")
    outputs = ["dimensions.json", "parts.json", "BOM.md", "inspection.json"]
    if report["axes"]:
        outputs.extend(["assembly.step", "index.html"])
    for folder in ("3mf", "step", "stl"):
        outputs.extend(
            sorted(path.relative_to(root) for path in (root / folder).glob(f"*.{folder}"))
        )
    with zipfile.ZipFile(root / "trial.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for filename in outputs:
            archive.write(root / filename, str(filename))
        notice = (HERE / "NOTICE.md").read_text().replace("](../../docs/", "](docs/")
        archive.writestr("README.md", notice)
        archive.write(REPO / "LICENSES/CC-BY-NC-SA-4.0.txt", "CC-BY-NC-SA-4.0.txt")
        for name in ("legs", "upper", "torso"):
            filename = f"docs/cad-{name}.md"
            text = (REPO / filename).read_text()
            remote = "https://github.com/Jocs/microban-zero/blob/main/"
            text = text.replace("](../hardware/", f"]({remote}hardware/")
            for doc in ("servo", "hardware", "hat", "mount"):
                text = text.replace(f"]({doc}.md", f"]({remote}docs/{doc}.md")
            archive.writestr(filename, text)
