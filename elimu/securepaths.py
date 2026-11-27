"""Pure path-containment helper (no Django imports) used by every file-streaming endpoint."""
from __future__ import annotations

from pathlib import Path


class UnsafePath(ValueError):
    """Raised when a requested path escapes the protected root."""


def resolve_under(root: Path, relative: str) -> Path:
    """Resolve `relative` against `root` and prove the result stays inside `root`.

    Rejects NUL bytes, absolute paths, '..' escapes and symlink escapes
    (because .resolve() follows symlinks before the containment check).
    """
    if not relative or "\x00" in relative:
        raise UnsafePath("empty or NUL path")
    if Path(relative).is_absolute() or relative.startswith(("/", "\\")):
        raise UnsafePath("absolute path")
    root_resolved = Path(root).resolve()
    candidate = (root_resolved / relative).resolve()
    if not candidate.is_relative_to(root_resolved) or candidate == root_resolved:
        raise UnsafePath("path escapes protected root")
    return candidate
