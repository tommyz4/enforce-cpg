import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Source:
    name: str
    kind: str
    path: Path
    load_order: int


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
        Source(s["name"], s.get("kind", "mod"), Path(s["path"]), i)
        for i, s in enumerate(data.get("sources", []))
    ]
    return Config(
        name=project.get("name", "unnamed"),
        db_path=Path(project.get("db_path", ".enforce-cpg/index.db")),
        sources=sources,
        exclude=list(project.get("exclude", [])),
    )
