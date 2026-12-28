"""Path and JSON boundaries shared by console operations."""

from mb.diagnostics.files import document, lines
from mb.files import finite, local, unique

__all__ = ["document", "finite", "lines", "listed", "local", "unique"]


def listed(root, pattern):
    if not root.is_dir() or root.is_symlink():
        return
    for path in root.glob(pattern):
        try:
            if local(root, path.relative_to(root)).is_file():
                yield path
        except (ValueError, OSError):
            continue
