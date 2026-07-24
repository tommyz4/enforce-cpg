"""Read-only queries over the stored graph: find_symbol and get_overview."""

from .model import Node


def _fmt(n: Node) -> dict:
    return {"name": n.name, "kind": n.kind, "owner": n.owner,
            "source": n.source_name, "file": n.file, "line": n.span.start_line,
            "signature": n.attrs.get("signature", "")}


def find_symbol(store, name, kind=None) -> list[dict]:
    return [_fmt(n) for n in store.nodes(kind=kind, name=name)]


def get_overview(store, *, file=None, cls=None) -> list[dict]:
    if cls is not None:
        rows = [n for n in store.nodes() if n.owner == cls or
                (n.kind == "class_fragment" and n.name == cls)]
    else:
        rows = [n for n in store.nodes() if n.file == file]
    return [_fmt(n) for n in sorted(rows, key=lambda n: n.span.start_line)]
