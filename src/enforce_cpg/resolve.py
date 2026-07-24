"""Resolve pass: turns declaration nodes into edges.

This is the master pass — ``resolve_all`` is re-run in full on every
``build_index`` (see ``index.py``'s guarded import). It is idempotent:
edges are cleared first, then rebuilt from the current node set. This
task implements the inheritance (``EXTENDS``) and type-reference
(``REFERENCES_TYPE``) portions, plus intra-class ``DECLARES`` edges.
Tasks 10 & 12 extend this same function with more edge kinds.
"""

from .model import Edge


def _index_classes(store):
    idx: dict[str, list] = {}
    for n in store.nodes(kind="class_fragment"):
        idx.setdefault(n.name, []).append(n)
    return idx


def resolve_all(store, cfg) -> None:
    store.clear_edges()
    classes = _index_classes(store)
    enums = {n.name: n for n in store.nodes(kind="enum")}

    # DECLARES: class_fragment -> its members (same file, owner==class name)
    frags_by_file = {}
    for f in store.nodes(kind="class_fragment"):
        frags_by_file.setdefault((f.file, f.name), f)
    for m in store.nodes():
        if m.owner and (m.file, m.owner) in frags_by_file:
            store.add_edge(Edge(frags_by_file[(m.file, m.owner)].id, m.id, "DECLARES", {}))

    # EXTENDS
    for frag in store.nodes(kind="class_fragment"):
        base = frag.attrs.get("extends") or ""
        if base:
            dst = classes.get(base)
            store.add_edge(Edge(frag.id, dst[0].id if dst else None,
                                "EXTENDS", {} if dst else {"raw": base}))

    # REFERENCES_TYPE
    def _ref(node, typename):
        if not typename:
            return
        target = classes.get(typename) or ([enums[typename]] if typename in enums else None)
        store.add_edge(Edge(node.id, target[0].id if target else None,
                            "REFERENCES_TYPE", {} if target else {"raw": typename}))
    for fld in store.nodes(kind="field"):
        _ref(fld, fld.attrs.get("type", ""))
    for meth in store.nodes(kind="method_def"):
        _ref(meth, meth.attrs.get("return_type", ""))

    # CALLS: method_def -> target method_def (any class, matched by name) or
    # global_function. Ambiguous name (multiple classes define the same
    # method name) -> one edge per target. No target -> dst_id=None with
    # attrs["raw"] so the call site is never silently dropped.
    methods_by_name: dict[str, list] = {}
    for m in store.nodes(kind="method_def"):
        methods_by_name.setdefault(m.name, []).append(m)
    funcs_by_name = {f.name: f for f in store.nodes(kind="global_function")}
    for caller in store.nodes(kind="method_def"):
        for callee in caller.attrs.get("calls", []):
            targets = methods_by_name.get(callee) or (
                [funcs_by_name[callee]] if callee in funcs_by_name else [])
            if targets:
                for t in targets:
                    store.add_edge(Edge(caller.id, t.id, "CALLS", {"name": callee}))
            else:
                store.add_edge(Edge(caller.id, None, "CALLS", {"raw": callee}))
