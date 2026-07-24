"""Turn a PBO or an extracted directory into a registered source (issue #6).

Two tiers:

* **Tier A (always works, no external deps):** ``ingest`` on a *directory*
  validates it holds Enforce ``.c`` files, copies it into a managed location
  under ``.enforce-cpg/sources/<name>/``, and adds/updates the ordered
  ``[[sources]]`` entry in ``enforce-cpg.toml``.
* **Tier B (optional):** ``ingest`` on a ``.pbo`` de-rapifies it first — if a
  de-rapifier (Mikero DePboTools / ExtractPbo) is detected — then falls through
  to Tier A. Without one it raises a clear error pointing at manual extraction.

The ``[project]`` preamble of the config (name, db_path, comments) is preserved
verbatim; only the ``[[sources]]`` blocks are regenerated from the resulting
ordered list.
"""

import shutil
import tempfile
from pathlib import Path

from .config import load_config

_DERAPIFIER_EXES = ("DePbo", "ExtractPbo", "pbounpack", "derapify")


def _find_derapifier() -> list | None:
    """Return a command prefix for a detected PBO de-rapifier, or None."""
    for exe in _DERAPIFIER_EXES:
        found = shutil.which(exe)
        if found:
            return [found]
    return None


def _read_sources(cfg_path: Path) -> list[dict]:
    if not Path(cfg_path).exists():
        return []
    cfg = load_config(cfg_path)
    return [{"name": s.name, "kind": s.kind, "path": str(s.path)} for s in cfg.sources]


def _rewrite_config(cfg_path: Path, sources: list[dict]) -> None:
    """Rewrite ``enforce-cpg.toml`` preserving the ``[project]`` preamble and
    regenerating the ``[[sources]]`` blocks from ``sources`` (in order)."""
    cfg_path = Path(cfg_path)
    if cfg_path.exists():
        text = cfg_path.read_text()
    else:
        text = '[project]\nname = "project"\ndb_path = ".enforce-cpg/index.db"\n'
    idx = text.find("[[sources]]")
    preamble = (text[:idx] if idx != -1 else text).rstrip()
    blocks = [
        f'[[sources]]\nname = "{s["name"]}"\nkind = "{s["kind"]}"\npath = "{s["path"]}"'
        for s in sources
    ]
    cfg_path.write_text(preamble + "\n\n" + "\n\n".join(blocks) + "\n")


def ingest_dir(cfg_path, src_dir, name, kind, after=None) -> dict:
    """Register an already-extracted Enforce source directory (Tier A)."""
    cfg_path = Path(cfg_path)
    src_dir = Path(src_dir)
    c_files = list(src_dir.rglob("*.c"))
    if not c_files:
        raise ValueError(f"{src_dir} contains no .c files — not an Enforce source tree")
    if kind not in ("core", "mod"):
        raise ValueError(f"kind must be 'core' or 'mod', got {kind!r}")

    dest = cfg_path.parent / ".enforce-cpg" / "sources" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src_dir, dest)

    sources = [s for s in _read_sources(cfg_path) if s["name"] != name]  # idempotent
    entry = {"name": name, "kind": kind, "path": str(dest.resolve())}
    if after is not None:
        pos = next((i for i, s in enumerate(sources) if s["name"] == after), len(sources) - 1)
        sources.insert(pos + 1, entry)
    else:
        sources.append(entry)
    _rewrite_config(cfg_path, sources)
    return {"name": name, "kind": kind, "path": str(dest), "files": len(c_files),
            "sources": [s["name"] for s in sources]}


def ingest(cfg_path, input_path, name, kind, after=None) -> dict:
    """Ingest a directory (Tier A) or a ``.pbo`` (Tier B) as source ``name``."""
    ip = Path(input_path)
    if ip.is_dir():
        return ingest_dir(cfg_path, ip, name, kind, after)
    if ip.suffix.lower() == ".pbo":
        der = _find_derapifier()
        if der is None:
            raise RuntimeError(
                "no PBO de-rapifier found (Mikero DePboTools / ExtractPbo). "
                "Extract the .pbo manually and re-run `ingest` on the extracted "
                "directory — see docs/vanilla-extraction.md"
            )
        tmp = Path(tempfile.mkdtemp(prefix="enforce-cpg-ingest-"))
        import subprocess
        subprocess.run([*der, str(ip), str(tmp)], check=True)
        return ingest_dir(cfg_path, tmp, name, kind, after)
    raise ValueError(f"unsupported input {input_path!r}; expected a directory or a .pbo")
