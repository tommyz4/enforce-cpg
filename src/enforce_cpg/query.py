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


def find_references(store, name, kind=None) -> list[dict]:
    """Every edge referencing ``name`` — resolved (dst node matches) or not
    (unresolved edge whose ``attrs["raw"]`` matches). ``kind``, when given,
    restricts to references whose *resolved* target is of that node kind
    (e.g. ``kind="class_fragment"`` to find only type references, not calls);
    unresolved (raw) edges are skipped when ``kind`` is set since their
    target kind is unknown. Each row describes the referencing site:
    ``{file, line, via, from}``.
    """
    by_id = {n.id: n for n in store.nodes()}
    rows = []
    for e in store.edges():
        raw = e.attrs.get("raw") or e.attrs.get("name")
        dst = by_id.get(e.dst_id)
        if kind is not None and (dst is None or dst.kind != kind):
            continue
        hit = (dst is not None and dst.name == name) or (kind is None and raw == name)
        if not hit:
            continue
        src = by_id.get(e.src_id)
        if src is not None:
            rows.append({"file": src.file, "line": src.span.start_line,
                        "via": e.kind, "from": f"{src.owner}::{src.name}".strip(":")})
    return rows


def find_callers(store, cls, method, depth=1) -> list[dict]:
    """Transitive callers of ``cls::method`` up to ``depth`` hops over CALLS
    edges. Each row: ``{caller_class, caller_method, file, line, distance}``.
    """
    by_id = {n.id: n for n in store.nodes()}
    frontier = [n for n in store.nodes(kind="method_def")
                if n.name == method and n.owner == cls]
    seen = {n.id for n in frontier}
    out: list[dict] = []
    for dist in range(1, depth + 1):
        tgt_ids = {t.id for t in frontier}
        callers = []
        for e in store.edges(kind="CALLS"):
            if e.dst_id in tgt_ids and e.src_id not in seen:
                c = by_id[e.src_id]
                seen.add(c.id)
                callers.append(c)
                out.append({"caller_class": c.owner, "caller_method": c.name,
                            "file": c.file, "line": c.span.start_line, "distance": dist})
        frontier = callers
        if not frontier:
            break
    return out
