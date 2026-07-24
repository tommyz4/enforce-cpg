import re
from dataclasses import dataclass
from pathlib import Path

from .config import Source

_LAYER_RE = re.compile(r"^([1-5])_(\w+)$")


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


def discover(sources: list[Source]) -> list[FileEntry]:
    entries: list[FileEntry] = []
    for src in sources:
        for c in sorted(src.path.rglob("*.c")):
            layer, layer_name = _layer_for(c, src.path)
            entries.append(FileEntry(c, src.name, layer, layer_name))
    return entries
