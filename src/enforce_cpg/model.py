from dataclasses import dataclass, field


@dataclass(frozen=True)
class Span:
    start_line: int
    start_col: int
    end_line: int
    end_col: int

@dataclass
class Node:
    id: int | None
    kind: str
    name: str
    owner: str
    source_name: str
    file: str
    span: Span
    attrs: dict = field(default_factory=dict)

@dataclass
class Edge:
    src_id: int
    dst_id: int | None
    kind: str
    attrs: dict = field(default_factory=dict)
