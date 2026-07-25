import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

from .config import Source

_LAYER_RE = re.compile(r"^([1-5])_(\w+)$")

# Directory names that never contain Enforce Script and whose stray *.c files
# (vendored C extensions, tooling) would otherwise become noise diagnostics.
_DEFAULT_EXCLUDE_DIRS = (
    ".venv", "venv", "node_modules", ".git", ".svn", "__pycache__", ".enforce-cpg",
)


@dataclass(frozen=True)
class FileEntry:
    path: Path
    source_name: str
    layer: int
    layer_name: str


def _layer_for(path: Path, root: Path) -> tuple[int, str]:
    for part in path.relative_to(root).parts:
        m = _LAYER_RE.match(part)
        if m:
            return int(m.group(1)), part
    return 0, ""


def discover(sources: list[Source], exclude: list[str] = ()) -> list[FileEntry]:
    """Find every ``*.c`` under each source root, skipping any file whose path
    passes through an excluded directory. ``_DEFAULT_EXCLUDE_DIRS`` is always
    applied; ``exclude`` adds project-configured dir-name globs on top."""
    patterns = _DEFAULT_EXCLUDE_DIRS + tuple(exclude)
    entries: list[FileEntry] = []
    for src in sources:
        for c in sorted(src.path.rglob("*.c")):
            if not c.is_file():
                continue  # a directory named "*.c" (some mods have these) is not a source file
            dir_parts = c.relative_to(src.path).parts[:-1]
            if any(fnmatch.fnmatch(part, pat) for part in dir_parts for pat in patterns):
                continue
            layer, layer_name = _layer_for(c, src.path)
            entries.append(FileEntry(c, src.name, layer, layer_name))
    return entries
