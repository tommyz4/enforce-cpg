"""Discovery pass: locate source documents across a project's configured
``Source`` roots.

``discover()`` finds Enforce Script (``*.c``) -- unchanged by config-ingestion
Task 4. ``discover_configs()`` (added in Task 4) finds BI config documents:
a loose ``config.cpp`` / ``config.bin`` on disk, and any entry named one of
those (by basename) inside a ``*.pbo`` under the source root, via
``pbo.iter_pbo``'s ``want`` filter so the overwhelming majority of a real
mod's payload (textures, sounds, models) is never read -- only the entry
table header plus whichever entries actually match.

Both a loose file and a PBO-embedded config become a :class:`ConfigEntry`.
For a PBO-embedded config there is no standalone file to point at: ``path``
is the ``.pbo`` itself, ``pbo_path`` is the same path again (kept as a
separate field so callers can tell the two cases apart without an ``is
None`` check on ``path``), and ``inner_name`` is the archive-internal entry
name (which may carry a directory prefix, e.g. ``cfg\\config.cpp`` --
matched by basename only). For a loose file, ``pbo_path`` and ``inner_name``
are both ``None``. ``kind`` is ``"cpp"`` (text) or ``"bin"`` (rapified
binary), decided from the filename alone; it is only a hint for a fast
dispatch -- ``enforce_cpg.extract.parse_config_entry`` still confirms the
real format from the bytes themselves (``derap.is_rapified``) in case a mod
ships a mislabeled file, so a wrong ``kind`` here is never fatal.

Config-basename matching (both loose and PBO-embedded) is case-insensitive
on the basename only, ignoring any directory prefix -- real mods
overwhelmingly use the exact lowercase ``config.cpp``/``config.bin``
convention, but nothing here assumes it.

Discovery reads untrusted Workshop content, so a single malformed
``*.pbo`` (one whose entry-table header ``pbo.iter_pbo`` cannot even parse)
must never abort the whole scan: :func:`discover_configs` catches
:class:`~enforce_cpg.pbo.PboError` per PBO file and returns it as part of
its result (``discover_configs`` returns ``(entries, diagnostics)`` --
diagnostics are always accumulated and always returned, never an opt-in
parameter a caller can forget to pass and silently lose failures through),
one ``{"file", "kind", "detail"}`` dict per bad archive (the same shape
``Store.add_diagnostic`` takes positionally, so a future indexing pass can
forward these straight into the diagnostics table for Task 6's ``doctor``),
and keeps scanning the remaining PBOs and sources. (A config's own
malformed *content* -- a ``CfgParseError`` / ``DerapError`` -- can only be
discovered by actually parsing it, which happens later in
``enforce_cpg.extract``, not here; see that module's
docstring for the equivalent per-file tolerance contract at that stage.)
"""

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

from . import pbo
from .config import Source

_LAYER_RE = re.compile(r"^([1-5])_(\w+)$")

# Directory names that never contain Enforce Script and whose stray *.c files
# (vendored C extensions, tooling) would otherwise become noise diagnostics.
_DEFAULT_EXCLUDE_DIRS = (
    ".venv", "venv", "node_modules", ".git", ".svn", "__pycache__", ".enforce-cpg",
)

# Recognised config document basenames -> the format-kind hint they imply.
_CONFIG_BASENAMES = {"config.cpp": "cpp", "config.bin": "bin"}


@dataclass(frozen=True)
class FileEntry:
    path: Path
    source_name: str
    layer: int
    layer_name: str


@dataclass(frozen=True)
class ConfigEntry:
    """A discovered BI config document. See the module docstring for the
    loose-file vs PBO-embedded field conventions."""

    path: Path
    source_name: str
    pbo_path: Path | None
    inner_name: str | None
    kind: str  # "cpp" | "bin" -- filename hint only, see module docstring


def _layer_for(path: Path, root: Path) -> tuple[int, str]:
    for part in path.relative_to(root).parts:
        m = _LAYER_RE.match(part)
        if m:
            return int(m.group(1)), part
    return 0, ""


def _dir_excluded(dir_parts: tuple, patterns: tuple) -> bool:
    return any(fnmatch.fnmatch(part, pat) for part in dir_parts for pat in patterns)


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
            if _dir_excluded(dir_parts, patterns):
                continue
            layer, layer_name = _layer_for(c, src.path)
            entries.append(FileEntry(c, src.name, layer, layer_name))
    return entries


def _config_basename_kind(name: str) -> str | None:
    """``"cpp"``/``"bin"`` if `name`'s basename (split on ``/`` or ``\\``,
    case-insensitive) is a recognised config filename, else ``None``."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return _CONFIG_BASENAMES.get(base)


def discover_configs(
    sources: list[Source],
    exclude: list[str] = (),
) -> tuple[list[ConfigEntry], list[dict]]:
    """Find every loose ``config.cpp`` / ``config.bin`` under each source
    root, plus every entry named one of those (by basename) inside any
    ``*.pbo`` under the root. See the module docstring for field
    conventions and the malformed-PBO tolerance contract.

    Returns ``(entries, diagnostics)``. ``diagnostics`` is always populated
    (never an opt-in side channel a caller can forget to pass, which would
    silently drop failures -- exactly the failure mode this project exists
    to remove): one ``{"file", "kind", "detail"}`` dict per ``*.pbo`` that
    could not even be opened/listed (a corrupt or truncated entry table).
    Discovery never raises for that -- it skips the bad archive, records
    why, and keeps scanning the rest.
    """
    patterns = _DEFAULT_EXCLUDE_DIRS + tuple(exclude)
    entries: list[ConfigEntry] = []
    diagnostics: list[dict] = []
    for src in sources:
        for c in sorted(src.path.rglob("*")):
            if not c.is_file():
                continue
            format_kind = _config_basename_kind(c.name)
            if format_kind is None:
                continue
            dir_parts = c.relative_to(src.path).parts[:-1]
            if _dir_excluded(dir_parts, patterns):
                continue
            entries.append(ConfigEntry(c, src.name, None, None, format_kind))

        for p in sorted(src.path.rglob("*.pbo")):
            if not p.is_file():
                continue
            dir_parts = p.relative_to(src.path).parts[:-1]
            if _dir_excluded(dir_parts, patterns):
                continue
            try:
                for inner_name, _data in pbo.iter_pbo(
                    p, lambda n: _config_basename_kind(n) is not None
                ):
                    format_kind = _config_basename_kind(inner_name)
                    entries.append(ConfigEntry(p, src.name, p, inner_name, format_kind))
            except pbo.PboError as ex:
                diagnostics.append({"file": str(p), "kind": "pbo_error", "detail": str(ex)})
                continue
    return entries, diagnostics
