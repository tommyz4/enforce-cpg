import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Source:
    name: str
    kind: str
    path: Path
    load_order: int
    # Extra TOML keys beyond name/kind/path -- currently only meaningful for
    # kind == "sftp" (host/port/username/password/key_filename, consumed by
    # enforce_cpg.remote.open_source), empty for every other kind. Kept as a
    # free-form dict rather than new dataclass fields so this stays optional
    # without changing the shape existing callers/tests construct.
    connection: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    name: str
    db_path: Path
    sources: list[Source]
    exclude: list[str] = field(default_factory=list)


def load_config(path: Path) -> Config:
    data = tomllib.loads(Path(path).read_text())
    project = data.get("project", {})
    sources = [
        Source(
            s["name"],
            s.get("kind", "mod"),
            Path(s["path"]),
            i,
            {k: v for k, v in s.items() if k not in ("name", "kind", "path")},
        )
        for i, s in enumerate(data.get("sources", []))
    ]
    return Config(
        name=project.get("name", "unnamed"),
        db_path=Path(project.get("db_path", ".enforce-cpg/index.db")),
        sources=sources,
        exclude=list(project.get("exclude", [])),
    )
