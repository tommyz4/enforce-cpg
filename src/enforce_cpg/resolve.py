"""Resolve pass: turns declaration nodes into edges.

This is the master pass — ``resolve_all`` is re-run in full on every
``build_index`` (see ``index.py``'s guarded import). It is idempotent:
edges are cleared first, then rebuilt from the current node set. It builds
intra-class ``DECLARES``, inheritance (``EXTENDS``), type-reference
(``REFERENCES_TYPE``), ``CALLS``, and the modded-override stack
(``OVERRIDES``/``SUPER_CALL``).

Performance (issue #2): ``resolve_all`` reads every node from the store
*once* and works over in-memory lists/maps. The override step groups
``method_def``s by ``(owner, name)`` in one pass instead of re-querying all
methods per pair, and all edge writes run inside a single ``store.transaction()``
so the whole rebuild is one commit rather than one per edge.
"""

from .model import Edge


def _build_base_map(store) -> dict:
    """One pass over ``class_fragment`` nodes -> ``{(file, class_name): is_modded}``.

    Lets ``_is_base_def`` / ``override_stack`` decide base-ness without rescanning
    all fragments per method.
    """
    return {(f.file, f.name): bool(f.attrs.get("is_modded", False))
            for f in store.nodes(kind="class_fragment")}


def _is_base_from_map(method_node, base_map) -> bool:
    """Base-ness of a ``method_def`` given a precomputed base map. A def is
    "base" when its owning fragment isn't ``modded`` (or is unknown)."""
    modded = base_map.get((method_node.file, method_node.owner))
    return True if modded is None else not modded


def _stack_key(m, base_map):
    """Sort key for the override stack: base first, then modded layers by
    ``load_order`` ascending, then ``layer`` as tiebreak."""
    modded = not _is_base_from_map(m, base_map)
    return (1 if modded else 0,
            m.attrs.get("load_order", 0),
            m.attrs.get("layer", 0))


def _is_base_def(store, method_node, base_map=None) -> bool:
    """A def is "base" if its owning ``class_fragment`` (same file + name) is
    not ``modded``. ``base_map`` (from ``_build_base_map``) short-circuits the
    per-call fragment scan; the public ``(store, method_node)`` signature is
    preserved for callers that don't precompute.
    """
    if base_map is not None:
        return _is_base_from_map(method_node, base_map)
    for f in store.nodes(kind="class_fragment"):
        if f.file == method_node.file and f.name == method_node.owner:
            return not f.attrs.get("is_modded", False)
    return True


def override_stack(store, cls, method, base_map=None) -> list:
    """All ``method_def``s for ``(cls, method)`` ordered by effective load
    order: non-modded fragment(s) first (base), then modded layers by
    ``attrs["load_order"]`` ascending, then ``attrs["layer"]`` as tiebreak.

    When ``base_map`` is omitted it is built once (not per def), so a single
    ``resolve_method`` query stays O(methods) rather than O(methods x fragments).
    """
    if base_map is None:
        base_map = _build_base_map(store)
    defs = [m for m in store.nodes(kind="method_def")
            if m.name == method and m.owner == cls]
    return sorted(defs, key=lambda m: _stack_key(m, base_map))


def resolve_all(store, cfg) -> None:
    store.clear_edges()

    # Read every node ONCE; derive all working sets in memory (issue #2).
    all_nodes = store.nodes()
    frags = [n for n in all_nodes if n.kind == "class_fragment"]
    methods = [n for n in all_nodes if n.kind == "method_def"]
    fields = [n for n in all_nodes if n.kind == "field"]
    enums = {n.name: n for n in all_nodes if n.kind == "enum"}
    funcs_by_name = {n.name: n for n in all_nodes if n.kind == "global_function"}

    classes: dict[str, list] = {}
    for f in frags:
        classes.setdefault(f.name, []).append(f)
    frags_by_file: dict = {}
    for f in frags:
        frags_by_file.setdefault((f.file, f.name), f)
    base_map = {(f.file, f.name): bool(f.attrs.get("is_modded", False)) for f in frags}

    methods_by_name: dict[str, list] = {}
    for m in methods:
        methods_by_name.setdefault(m.name, []).append(m)

    with store.transaction():
        # DECLARES: class_fragment -> its members (same file, owner==class name)
        for m in all_nodes:
            if m.owner and (m.file, m.owner) in frags_by_file:
                store.add_edge(Edge(frags_by_file[(m.file, m.owner)].id, m.id, "DECLARES", {}))

        # EXTENDS
        for frag in frags:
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
        for fld in fields:
            _ref(fld, fld.attrs.get("type", ""))
        for meth in methods:
            _ref(meth, meth.attrs.get("return_type", ""))

        # CALLS: method_def -> target method_def (any class, matched by name) or
        # global_function. Ambiguous name -> one edge per target. No target ->
        # dst_id=None with attrs["raw"] so the call site is never silently dropped.
        for caller in methods:
            for callee in caller.attrs.get("calls", []):
                targets = methods_by_name.get(callee) or (
                    [funcs_by_name[callee]] if callee in funcs_by_name else [])
                if targets:
                    for t in targets:
                        store.add_edge(Edge(caller.id, t.id, "CALLS", {"name": callee}))
                else:
                    store.add_edge(Edge(caller.id, None, "CALLS", {"raw": callee}))

        # OVERRIDES + SUPER_CALL: the modded-class override stack in load order.
        # Group method_defs by (owner, name) in one pass — no per-pair rescan
        # (issue #2). For each logical method with >=2 defs, order the stack and
        # link every entry to its predecessor; add SUPER_CALL where the entry
        # calls super. Ordering is identical to override_stack via _stack_key.
        groups: dict = {}
        for m in methods:
            groups.setdefault((m.owner, m.name), []).append(m)
        for defs in groups.values():
            if len(defs) < 2:
                continue
            stack = sorted(defs, key=lambda m: _stack_key(m, base_map))
            for i in range(1, len(stack)):
                cur, prev = stack[i], stack[i - 1]
                store.add_edge(Edge(cur.id, prev.id, "OVERRIDES", {}))
                if bool(cur.attrs.get("calls_super", False)):
                    store.add_edge(Edge(cur.id, prev.id, "SUPER_CALL", {}))
