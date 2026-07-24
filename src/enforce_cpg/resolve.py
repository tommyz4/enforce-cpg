"""Resolve pass: turns declaration nodes into edges.

This is the master pass — ``resolve_all`` is re-run in full on every
``build_index`` (see ``index.py``'s guarded import). It is idempotent:
edges are cleared first, then rebuilt from the current node set. This
task implements the inheritance (``EXTENDS``) and type-reference
(``REFERENCES_TYPE``) portions, plus intra-class ``DECLARES`` edges.
Tasks 10 & 12 extend this same function with more edge kinds.
"""

from .model import Edge


def _build_base_map(store) -> dict:
    """One pass over ``class_fragment`` nodes -> ``{(file, class_name): is_modded}``.

    Precomputing this once lets ``_is_base_def`` / ``override_stack`` avoid the
    O(n^2) rescan-all-fragments-per-method cost when wiring ``resolve_all``.
    """
    return {(f.file, f.name): bool(f.attrs.get("is_modded", False))
            for f in store.nodes(kind="class_fragment")}


def _is_base_def(store, method_node, base_map=None) -> bool:
    """A def is "base" if its owning ``class_fragment`` (same file + name) is
    not ``modded``. ``base_map`` (from ``_build_base_map``) short-circuits the
    per-call fragment scan; the public ``(store, method_node)`` signature is
    preserved for callers that don't precompute.
    """
    key = (method_node.file, method_node.owner)
    if base_map is not None:
        modded = base_map.get(key)
        return True if modded is None else not modded
    for f in store.nodes(kind="class_fragment"):
        if f.file == method_node.file and f.name == method_node.owner:
            return not f.attrs.get("is_modded", False)
    return True


def override_stack(store, cls, method, base_map=None) -> list:
    """All ``method_def``s for ``(cls, method)`` ordered by effective load
    order: non-modded fragment(s) first (base), then modded layers by
    ``attrs["load_order"]`` ascending, then ``attrs["layer"]`` as tiebreak.
    """
    defs = [m for m in store.nodes(kind="method_def")
            if m.name == method and m.owner == cls]

    def key(m):
        modded = not _is_base_def(store, m, base_map)
        return (1 if modded else 0,
                m.attrs.get("load_order", 0),
                m.attrs.get("layer", 0))

    return sorted(defs, key=key)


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

    # OVERRIDES + SUPER_CALL: the modded-class override stack in load order.
    # For each logical (owner, name) with >=2 method_defs, link every entry to
    # its immediate predecessor (OVERRIDES); add SUPER_CALL for entries whose
    # own body calls super. base_map is precomputed once to keep base-ness
    # resolution O(n) rather than rescanning all fragments per method.
    base_map = _build_base_map(store)
    seen_pairs = set()
    for m in store.nodes(kind="method_def"):
        pair = (m.owner, m.name)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        stack = override_stack(store, m.owner, m.name, base_map)
        if len(stack) < 2:
            continue
        for i in range(1, len(stack)):
            cur, prev = stack[i], stack[i - 1]
            store.add_edge(Edge(cur.id, prev.id, "OVERRIDES", {}))
            if bool(cur.attrs.get("calls_super", False)):
                store.add_edge(Edge(cur.id, prev.id, "SUPER_CALL", {}))
