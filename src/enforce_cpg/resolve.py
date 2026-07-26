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

    # Inheritance maps (for CALLS receiver-type narrowing, issue #3).
    extends_of: dict[str, str] = {}
    for f in frags:
        base = f.attrs.get("extends") or ""
        if base:
            extends_of[f.name] = base
    children_of: dict[str, set] = {}
    for sub, base in extends_of.items():
        children_of.setdefault(base, set()).add(sub)
    fields_by_owner: dict[str, dict] = {}
    for fld in fields:
        fields_by_owner.setdefault(fld.owner, {}).setdefault(fld.name, fld.attrs.get("type", ""))

    def _ancestors(t: str) -> set:
        out, cur, seen = set(), t, set()
        while cur in extends_of and cur not in seen:
            seen.add(cur)
            cur = extends_of[cur]
            out.add(cur)
        return out

    def _descendants(t: str) -> set:
        out, stack = set(), [t]
        while stack:
            cur = stack.pop()
            for ch in children_of.get(cur, ()):
                if ch not in out:
                    out.add(ch)
                    stack.append(ch)
        return out

    def _call_targets(caller, call):
        """Resolve a call's targets, narrowed by receiver type where known."""
        name, recv, var = call["name"], call.get("recv", ""), call.get("var", "")
        scope = None
        if recv == "this":
            scope = {caller.owner} | _ancestors(caller.owner)
        elif recv == "super":
            scope = _ancestors(caller.owner)
        elif recv == "var":
            env = dict(caller.attrs.get("param_types", {}))
            for fn, ft in fields_by_owner.get(caller.owner, {}).items():
                env.setdefault(fn, ft)
            rtype = env.get(var)
            if rtype:
                scope = {rtype} | _ancestors(rtype) | _descendants(rtype)
        if scope is not None:
            return [m for m in methods_by_name.get(name, []) if m.owner in scope]
        # Unknown receiver type -> fall back to name-only (never worse than before).
        return methods_by_name.get(name, []) or (
            [funcs_by_name[name]] if name in funcs_by_name else [])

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

        # CALLS: method_def -> target method_def, narrowed by the receiver's
        # static type where known (issue #3) so a.Speak() links only to Speak on
        # a's type hierarchy, not every same-named method. Unknown receiver ->
        # name-only fallback. A method never links to itself (kills the
        # super.<same-name>() self-loop; SUPER_CALL already models that layer).
        # No target -> dst_id=None with attrs["raw"] so the call is never dropped.
        for caller in methods:
            for call in caller.attrs.get("calls", []):
                name = call["name"]
                targets = [t for t in _call_targets(caller, call) if t.id != caller.id]
                if targets:
                    for t in targets:
                        store.add_edge(Edge(caller.id, t.id, "CALLS", {"name": name}))
                else:
                    store.add_edge(Edge(caller.id, None, "CALLS", {"raw": name}))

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


# --- Config inheritance resolution (config-ingestion Task 5) ---------------
#
# ``extract_config`` (Task 4) deliberately leaves every ``INHERITS`` edge
# unresolved (``dst_id=None``, ``attrs={"raw": parent_name}``): a config
# class's parent-name lookup follows the *lexical enclosing-scope chain*
# (innermost scope outward), which a single parsed document cannot decide on
# its own -- a flat same-document ``{simple_name: id}`` map produced 152
# confidently-wrong cross-namespace edges on real vanilla content (see
# ``extract.py``'s module docstring and
# ``test_extract_config_inherits_never_resolves_across_unrelated_namespaces``).
#
# The functions below are the promised "cross-source fold": they resolve a
# config class's parent purely by reading ``cfg_class`` node attrs (never the
# raw ``INHERITS`` edges, which stay unresolved on disk) against the full set
# of ``cfg_class`` nodes currently in the store -- i.e. every source, already
# merged. This mirrors the rest of this module's house style (``resolve_method``
# / ``audit_overrides`` also recompute purely from node attrs on every call,
# never from precomputed edges) so ``query.resolve_config`` /
# ``query.audit_configs`` work correctly whether or not ``resolve_all`` has
# ever run over a store containing config nodes.
#
# Scope-chain algorithm: a parent named ``Base`` referenced from a class
# whose own qualified name is ``CfgWeapons.Gun`` is looked up innermost-first:
# ``CfgWeapons.Gun.Base``, then ``CfgWeapons.Base``, then top-level ``Base``.
# The first candidate that names an actual (non-``is_delete``) declared class
# wins. A parent that resolves to no candidate at all is left unresolved
# (``None``) -- never guessed via a flat name match.


def _inherits_candidates(qual: str, parent_raw: str) -> list:
    """Innermost-outward lexical scope-chain candidates for resolving
    ``parent_raw`` as referenced from the config class whose own qualified
    name is ``qual`` (e.g. ``"CfgWeapons.Gun"``). Nearest enclosing scope
    first, top-level (bare ``parent_raw``) last."""
    parts = qual.split(".") if qual else []
    out = []
    for i in range(len(parts), -1, -1):
        prefix = ".".join(parts[:i])
        out.append(f"{prefix}.{parent_raw}" if prefix else parent_raw)
    return out


def _cfg_class_index(store) -> dict:
    """``{qualified_name: [cfg_class nodes]}`` over every source currently in
    the store -- multiple entries per name are normal (a class reopened by
    several mods to add properties without repeating ``: Parent``)."""
    idx: dict = {}
    for n in store.nodes(kind="cfg_class"):
        idx.setdefault(n.name, []).append(n)
    return idx


def _resolve_cfg_parent(qual: str, by_qual: dict):
    """Resolve the config parent of the class ``qual`` to a fully-qualified
    ancestor name, or ``None`` if ``qual`` declares no parent anywhere, or if
    the parent it declares cannot be resolved to any actually-declared class
    (never guessed -- see module note above).

    When multiple sources declare ``qual`` with different explicit parents
    (a mod re-declaring ``class X : NewBase`` to change ``X``'s parent
    outright), the highest-``load_order`` declaration wins, mirroring how a
    later-loaded mod is authoritative elsewhere in this codebase.
    """
    declared = [n for n in by_qual.get(qual, ()) if n.attrs.get("parent")]
    if not declared:
        return None
    declared.sort(key=lambda n: (n.attrs.get("load_order", 0), n.id))
    raw = declared[-1].attrs.get("parent")
    for cand in _inherits_candidates(qual, raw):
        if any(not n.attrs.get("is_delete") for n in by_qual.get(cand, ())):
            return cand
    return None


def cfg_ancestors(store, cls: str, by_qual: dict | None = None) -> list:
    """Resolved ancestor chain of the config class ``cls`` (its own
    qualified name), nearest ancestor first. Cycle-safe; stops (without
    guessing) the moment a parent can't be resolved. ``by_qual``
    (``_cfg_class_index``) can be precomputed by a caller resolving many
    classes to avoid rebuilding it per call."""
    if by_qual is None:
        by_qual = _cfg_class_index(store)
    out, cur, seen = [], cls, set()
    while True:
        seen.add(cur)
        nxt = _resolve_cfg_parent(cur, by_qual)
        if nxt is None or nxt in seen:
            break
        out.append(nxt)
        cur = nxt
    return out
