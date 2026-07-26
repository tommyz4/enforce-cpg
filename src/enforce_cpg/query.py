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


def find_references(store, name, kind=None, include_declarations=False) -> list[dict]:
    """Every edge referencing ``name`` — resolved (dst node matches) or not
    (unresolved edge whose ``attrs["raw"]`` matches). ``kind``, when given,
    restricts to references whose *resolved* target is of that node kind
    (e.g. ``kind="class_fragment"`` to find only type references, not calls);
    unresolved (raw) edges are skipped when ``kind`` is set since their
    target kind is unknown. Each row describes the referencing site:
    ``{file, line, via, from}``.

    By default a class's own ``DECLARES`` edge to its member is excluded — a
    declaration is not a usage, so "find references" means call/type/override
    sites. Pass ``include_declarations=True`` to include declaration sites too.
    """
    by_id = {n.id: n for n in store.nodes()}
    rows = []
    for e in store.edges():
        if e.kind == "DECLARES" and not include_declarations:
            continue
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


def _ancestors(store, cls) -> list[str]:
    """Transitive base classes of ``cls``, nearest first, via ``extends``."""
    frags = {n.name: n for n in store.nodes(kind="class_fragment")}
    out, cur = [], cls
    seen = set()
    while cur in frags and cur not in seen:
        seen.add(cur)
        base = frags[cur].attrs.get("extends") or ""
        if not base:
            break
        out.append(base)
        cur = base
    return out


def _descendants(store, cls) -> list[str]:
    """Transitive subclasses of ``cls`` via ``extends``, cycle-safe."""
    children: dict[str, set[str]] = {}
    for f in store.nodes(kind="class_fragment"):
        base = f.attrs.get("extends") or ""
        if base:
            children.setdefault(base, set()).add(f.name)
    out, stack = [], [cls]
    while stack:
        cur = stack.pop()
        for ch in sorted(children.get(cur, [])):
            if ch not in out:
                out.append(ch)
                stack.append(ch)
    return out


def get_inheritance(store, cls, method=None) -> dict:
    """Ancestors/descendants of ``cls`` via ``EXTENDS``. If ``method`` is
    given, also every ``method_def`` named ``method`` on ``cls`` or any
    descendant (i.e. overrides), each ``{class, source, file, line}``.
    """
    result = {"ancestors": _ancestors(store, cls),
              "descendants": _descendants(store, cls)}
    if method is not None:
        scope = {cls, *result["descendants"]}
        result["overrides"] = [
            {"class": m.owner, "source": m.source_name,
             "file": m.file, "line": m.span.start_line}
            for m in store.nodes(kind="method_def")
            if m.name == method and m.owner in scope]
    return result


def resolve_method(store, cls, method) -> dict:
    """Resolve the modded-class override stack for ``cls::method``.

    Returns ``{"stack": [...], "cut_chains": [...]}``. ``stack`` is ordered
    base-first then by load order (see ``resolve.override_stack``); each entry
    is ``{order, class, source, load_order, layer, file, line, calls_super,
    is_base}``. ``cut_chains`` reports every non-base override that does NOT
    call ``super`` — at runtime such an override disables every earlier layer.
    """
    from .resolve import _build_base_map, _is_base_def, override_stack

    base_map = _build_base_map(store)
    stack_nodes = override_stack(store, cls, method, base_map)
    stack, cut = [], []
    for i, m in enumerate(stack_nodes):
        is_base = _is_base_def(store, m, base_map)
        entry = {"order": i, "class": m.owner, "source": m.source_name,
                 "load_order": m.attrs.get("load_order", 0),
                 "layer": m.attrs.get("layer", 0),
                 "file": m.file, "line": m.span.start_line,
                 "calls_super": bool(m.attrs.get("calls_super", False)),
                 "is_base": is_base}
        stack.append(entry)
        if not is_base and not entry["calls_super"]:
            cut.append({"class": m.owner, "source": m.source_name, "file": m.file,
                        "line": m.span.start_line,
                        "note": "overrides without super — every earlier layer "
                                "is disabled at runtime"})
    return {"stack": stack, "cut_chains": cut}


def impact_of_change(store, cls, member) -> dict:
    """Blast radius of changing ``cls::member``: transitive callers plus
    every ``REFERENCES_TYPE`` edge pointing at ``cls``.
    """
    by_id = {n.id: n for n in store.nodes()}
    callers = find_callers(store, cls, member, depth=999)
    type_refs = []
    for e in store.edges(kind="REFERENCES_TYPE"):
        dst = by_id.get(e.dst_id)
        if dst and dst.name == cls:
            src = by_id.get(e.src_id)
            if src:
                type_refs.append({"file": src.file, "line": src.span.start_line,
                                  "from": f"{src.owner}::{src.name}".strip(":")})
    return {"callers": callers, "type_refs": type_refs}


def audit_overrides(store) -> list[dict]:
    """Corpus-wide override audit (issue #7): every place a modded layer
    overrides without ``super``, disabling every earlier layer. One in-memory
    pass over ``method_def``s (no per-pair rescan). Each row:
    ``{class, method, source, file, line, disabled_layers, note}``.
    """
    from .resolve import _build_base_map, _is_base_from_map, _stack_key
    base_map = _build_base_map(store)
    groups: dict = {}
    for m in store.nodes(kind="method_def"):
        groups.setdefault((m.owner, m.name), []).append(m)
    out = []
    for (owner, name), defs in groups.items():
        if len(defs) < 2:
            continue
        stack = sorted(defs, key=lambda m: _stack_key(m, base_map))
        for i, m in enumerate(stack):
            if _is_base_from_map(m, base_map):
                continue
            if not bool(m.attrs.get("calls_super", False)):
                out.append({
                    "class": owner, "method": name, "source": m.source_name,
                    "file": m.file, "line": m.span.start_line,
                    "disabled_layers": i,
                    "note": f"overrides without super — the {i} earlier "
                            "layer(s) are disabled at runtime",
                })
    return out


def resolve_config(store, cls, prop) -> dict:
    """Fold every layer of ``cls::prop`` (``cls``'s own declarations plus its
    resolved config ancestors' -- see ``resolve.cfg_ancestors``) into the
    effective runtime value, config's analogue of ``resolve_method``.

    Contributing ``cfg_property`` nodes are gathered from ``cls`` and every
    ancestor, then folded in ``load_order`` order; within the same
    ``load_order``, ``cls``'s own declaration is folded *after* (so it takes
    precedence over) an inherited one at that same load order. ``"="``
    replaces the accumulator outright; ``"+="`` extends it (folding ``"+="``
    onto a non-list accumulator is a diagnostic, not a crash -- recorded via
    ``store.add_diagnostic`` and treated as replace).

    Returns ``{"chain": [...], "value": ..., "class_found": bool}`` where each
    chain entry is ``{order, source, load_order, op, value, file, line}``.
    ``class_found`` is ``False`` only when ``cls`` itself is never declared by
    any ``cfg_class`` node anywhere in the store -- this is what distinguishes
    a typo'd/nonexistent class name from a real class whose property is
    simply never set: both otherwise return the identical
    ``{"chain": [], "value": None}`` shape, which previously left a caller
    unable to tell "you misspelled the class" from "that property genuinely
    isn't set anywhere".
    """
    from .resolve import cfg_ancestors

    class_found = any(n.name == cls for n in store.nodes(kind="cfg_class"))
    scope = [cls] + cfg_ancestors(store, cls)  # distance 0 = cls itself
    candidates = []
    for dist, qual in enumerate(scope):
        for n in store.nodes(kind="cfg_property", name=prop, owner=qual):
            candidates.append((dist, n))
    # load_order ascending; at a tie, farther ancestors first, cls's own
    # declarations last (own "takes precedence" -- folded after, so it can
    # override/extend whatever the inherited layer contributed at that tier).
    candidates.sort(key=lambda t: (t[1].attrs.get("load_order", 0), -t[0], t[1].id))

    chain = []
    value = None
    for i, (_dist, n) in enumerate(candidates):
        op = n.attrs.get("op")
        v = n.attrs.get("value")
        if op == "+=":
            if isinstance(value, list):
                value = value + (v if isinstance(v, list) else [v])
            elif value is None:
                value = v if isinstance(v, list) else [v]
            else:
                # An MCP read tool must not mutate the store on every call --
                # dedupe against what's already recorded rather than writing
                # a fresh identical row each time resolve_config is queried.
                detail = (f"{cls}.{prop}: '+=' applied to a non-list prior value "
                          f"(source={n.source_name}, line={n.span.start_line})")
                if not any(d["file"] == n.file and d["kind"] == "config_fold_scalar_append"
                           and d["detail"] == detail for d in store.diagnostics()):
                    store.add_diagnostic(n.file, "config_fold_scalar_append", detail)
                value = v
        else:  # "="
            value = v
        chain.append({"order": i, "source": n.source_name,
                      "load_order": n.attrs.get("load_order", 0),
                      "op": op, "value": v, "file": n.file, "line": n.span.start_line})
    return {"chain": chain, "value": value, "class_found": class_found}


def audit_configs(store) -> list[dict]:
    """Corpus-wide config clobber audit, the config analogue of
    ``audit_overrides``: every place a later layer's ``"="`` silently
    discards one or more earlier layers of the *same* class's own property
    -- inheritance is not folded in here, mirroring ``audit_overrides``'s
    exact-``(owner, name)`` grouping. Reports every non-first ``"="`` row
    (the brief's literal rule; a consumer decides what to do with the
    ``discards_append``/``value_changed`` labels below -- rows are never
    filtered out based on them).

    A non-first ``"="`` is not automatically a real clobber: reopening the
    exact same value verbatim (e.g. a mod shipping a byte-identical copy of
    a vanilla declaration) is layer noise, not damage, and doesn't discard
    anything the way replacing an accumulated ``"+="`` array does. Each row
    therefore also carries:

    - ``discards_append``: ``True`` iff at least one of the ``i`` discarded
      earlier layers was itself a ``"+="`` -- the headline case this
      feature exists to catch (an array another mod built up, silently
      thrown away).
    - ``value_changed``: ``True`` iff this layer's own declared value
      differs from what the fold would have produced from the earlier
      layers alone (i.e. it isn't a verbatim redeclaration).

    Each row: ``{class, property, source, file, line, discarded_layers,
    discards_append, value_changed}``.
    """
    groups: dict = {}
    for n in store.nodes(kind="cfg_property"):
        groups.setdefault((n.owner, n.name), []).append(n)
    out = []
    for (owner, name), props in groups.items():
        if len(props) < 2:
            continue
        stack = sorted(props, key=lambda n: (n.attrs.get("load_order", 0), n.id))
        acc = None
        saw_append = False
        for i, n in enumerate(stack):
            op = n.attrs.get("op")
            v = n.attrs.get("value")
            if i > 0 and op == "=":
                out.append({
                    "class": owner, "property": name, "source": n.source_name,
                    "file": n.file, "line": n.span.start_line,
                    "discarded_layers": i,
                    "discards_append": saw_append,
                    "value_changed": v != acc,
                })
            # Advance the same fold state resolve_config would compute, so
            # value_changed compares against what was actually accumulated.
            if op == "+=":
                saw_append = True
                if isinstance(acc, list):
                    acc = acc + (v if isinstance(v, list) else [v])
                elif acc is None:
                    acc = v if isinstance(v, list) else [v]
                else:
                    acc = v
            else:
                acc = v
    return out


def mod_surface(store, source) -> list[dict]:
    """Every method a given ``source`` overrides that is also defined by another
    source (issue #7) — the mod's footprint on the shared class hierarchy. Each
    row: ``{class, method, overrides_from}`` (the other sources for that
    method, in load order)."""
    groups: dict = {}
    for m in store.nodes(kind="method_def"):
        groups.setdefault((m.owner, m.name), []).append(m)
    out = []
    for (owner, name), defs in groups.items():
        srcs = {m.source_name for m in defs}
        if source in srcs and len(srcs) > 1:
            others = sorted(
                {m.source_name for m in defs} - {source},
                key=lambda s: min(m.attrs.get("load_order", 0)
                                  for m in defs if m.source_name == s))
            out.append({"class": owner, "method": name, "overrides_from": others})
    return out
