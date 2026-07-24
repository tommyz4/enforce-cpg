"""Extract pass: walk a parsed Enforce tree and emit declaration nodes.

Declaration nodes only (no edges). Node kinds emitted:
``class_fragment``, ``method_def``, ``field``, ``enum``, ``enum_member``,
``global_function``, ``typedef``.

The walker reads grammar node-type / field strings from ``nodetypes.NODE_TYPES``
(sourced from ``docs/grammar-notes.md``). It is deliberately ROBUST: a malformed
subtree (e.g. the brace-less single-statement method body that the grammar can't
parse, see grammar-notes §2) must never raise — we extract what we can and skip
what we can't.

Note: ``extract_file`` records ``entry.layer`` / ``entry.source_name`` on nodes
but does NOT stamp a global ``load_order`` — that lives on ``Source`` and is
applied by the ``index`` orchestrator (Task 8). Extraction stays config-free.
"""

from .model import Node, Span
from .nodetypes import NODE_TYPES
from .parser import parse

NT = NODE_TYPES


def _span(n) -> Span:
    return Span(
        n.start_point[0] + 1,
        n.start_point[1],
        n.end_point[0] + 1,
        n.end_point[1],
    )


def _text(n, src: bytes) -> str:
    if n is None:
        return ""
    return src[n.start_byte:n.end_byte].decode("utf-8", "replace")


def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(n.children)


def _field(n, key: str):
    """Safe child-by-field lookup keyed by our NODE_TYPES field name."""
    try:
        return n.child_by_field_name(NT[key])
    except Exception:  # noqa: BLE001 — grammar shape varies; safe lookup must never raise
        return None


def _named_children(n, node_type: str):
    """Direct children whose ``type`` matches ``node_type``."""
    return [c for c in n.children if c.type == node_type]


def _modifiers(decl, src: bytes, modifier_node_type: str) -> list[str]:
    """Leading modifier keywords intersected with the known modifier set."""
    known = NT["modifiers"]
    out: list[str] = []
    for m in _named_children(decl, modifier_node_type):
        kw = _text(m, src).strip()
        if kw in known and kw not in out:
            out.append(kw)
    return out


def _calls_super(body, method_name: str) -> bool:
    """True iff ``body`` contains an invokation ``super.<method_name>()``."""
    if body is None:
        return False
    super_type = NT["super_expr"]
    for n in _walk(body):
        if n.type != NT["call_expr"]:
            continue
        inst = _field(n, "f_instance")
        if inst is None or inst.type != super_type:
            continue
        invoked = _field(n, "f_invoked")
        if invoked is not None and invoked.text.decode("utf-8", "replace") == method_name:
            return True
    return False


def _calls(body) -> list[dict]:
    """De-duplicated calls invoked in ``body``, each with its receiver so the
    resolve pass can narrow ``CALLS`` edges by the receiver's static type
    instead of linking every same-named method across unrelated classes.

    Each entry is ``{"name", "recv", "var"}`` where ``recv`` is one of
    ``"this"``, ``"super"``, ``"var"`` (an identifier receiver whose name is in
    ``var``), or ``""`` (a bare/global call ``Foo()`` or a complex receiver we
    don't statically type). Nested method/class decls are out of scope.
    """
    if body is None:
        return []
    out: list[dict] = []
    seen: set[tuple] = set()
    stack = [body]
    while stack:
        n = stack.pop()
        if n.type in (NT["method_decl"], NT["class_decl"]):
            continue  # nested decls are out of scope for this method's calls
        if n.type == NT["call_expr"]:
            invoked = _field(n, "f_invoked")
            if invoked is not None:
                name = invoked.text.decode("utf-8", "replace")
                inst = _field(n, "f_instance")
                if inst is None:
                    recv, var = "", ""
                elif inst.type == NT["super_expr"]:
                    recv, var = "super", ""
                elif inst.type == NT["this_expr"]:
                    recv, var = "this", ""
                elif inst.type == NT["identifier"]:
                    recv, var = "var", inst.text.decode("utf-8", "replace")
                else:
                    recv, var = "", ""
                key = (name, recv, var)
                if name and key not in seen:
                    seen.add(key)
                    out.append({"name": name, "recv": recv, "var": var})
        stack.extend(n.children)
    return out


def _param_types(decl, src: bytes) -> dict:
    """``{param_name: declared_type}`` for a method's formal parameters, used to
    statically type identifier receivers in the resolve pass."""
    params = _named_children(decl, NT["params"])
    if not params:
        return {}
    out: dict = {}
    for child in params[0].children:
        t = _field(child, "f_type")
        nm = _field(child, "f_name")
        if t is not None and nm is not None:
            out[_text(nm, src)] = _text(t, src)
    return out


def _method_def(decl, src: bytes, owner: str, entry) -> Node | None:
    try:
        name_node = _field(decl, "f_name")
        name = _text(name_node, src)
        # `formal_parameters` is a node TYPE, not a field, so fetch by type.
        param_nodes = _named_children(decl, NT["params"])
        signature = _text(param_nodes[0], src) if param_nodes else ""
        return_type = _text(_field(decl, "f_return_type"), src)
        modifiers = _modifiers(decl, src, NT["method_modifier"])
        body = _field(decl, "f_body")
        calls_super = _calls_super(body, name)
        calls = _calls(body)
        param_types = _param_types(decl, src)
        return Node(
            id=None,
            kind="method_def",
            name=name,
            owner=owner,
            source_name=entry.source_name,
            file=str(entry.path),
            span=_span(decl),
            attrs={
                "signature": signature,
                "return_type": return_type,
                "modifiers": modifiers,
                "calls_super": calls_super,
                "calls": calls,
                "param_types": param_types,
                "layer": entry.layer,
            },
        )
    except Exception:  # noqa: BLE001 — malformed method subtree must not crash the pass
        return None


def _field_def(decl, src: bytes, owner: str, entry) -> Node | None:
    try:
        name = _text(_field(decl, "f_name"), src)
        ftype = _text(_field(decl, "f_type"), src)
        modifiers = _modifiers(decl, src, NT["field_modifier"])
        return Node(
            id=None,
            kind="field",
            name=name,
            owner=owner,
            source_name=entry.source_name,
            file=str(entry.path),
            span=_span(decl),
            attrs={"type": ftype, "modifiers": modifiers},
        )
    except Exception:  # noqa: BLE001 — malformed field subtree must not crash the pass
        return None


def _class_and_members(decl, src: bytes, entry) -> list[Node]:
    out: list[Node] = []
    try:
        name = _text(_field(decl, "f_typename"), src)
        is_modded = any(
            _text(mod, src).strip() == NT["modded_modifier"]
            or any(gc.type == NT["modded_modifier"] for gc in mod.children)
            for mod in _named_children(decl, NT["class_modifier"])
        )
        superclass = _field(decl, "f_superclass")
        extends = _text(_field(superclass, "f_typename"), src) if superclass is not None else ""
        out.append(
            Node(
                id=None,
                kind="class_fragment",
                name=name,
                owner="",
                source_name=entry.source_name,
                file=str(entry.path),
                span=_span(decl),
                attrs={
                    "is_modded": is_modded,
                    "extends": extends,
                    "layer": entry.layer,
                },
            )
        )
        body = _field(decl, "f_body")
        if body is not None:
            for child in body.children:
                if child.type == NT["method_decl"]:
                    m = _method_def(child, src, name, entry)
                    if m is not None:
                        out.append(m)
                elif child.type == NT["field_decl"]:
                    f = _field_def(child, src, name, entry)
                    if f is not None:
                        out.append(f)
    except Exception:  # noqa: BLE001, S110 — partial extraction beats crashing the pass
        pass
    return out


def _enum(decl, src: bytes, entry) -> list[Node]:
    out: list[Node] = []
    try:
        name = _text(_field(decl, "f_typename"), src)
        out.append(
            Node(
                id=None,
                kind="enum",
                name=name,
                owner="",
                source_name=entry.source_name,
                file=str(entry.path),
                span=_span(decl),
                attrs={"layer": entry.layer},
            )
        )
        body = _field(decl, "f_body")
        if body is not None:
            for member in _named_children(body, NT["enum_member"]):
                mname = _text(_field(member, "f_name"), src)
                mval = _field(member, "f_value")
                out.append(
                    Node(
                        id=None,
                        kind="enum_member",
                        name=mname,
                        owner=name,
                        source_name=entry.source_name,
                        file=str(entry.path),
                        span=_span(member),
                        attrs={"value": _text(mval, src) if mval is not None else ""},
                    )
                )
    except Exception:  # noqa: BLE001, S110 — partial extraction beats crashing the pass
        pass
    return out


def _global_func(decl, src: bytes, entry) -> Node | None:
    m = _method_def(decl, src, "", entry)
    if m is not None:
        m.kind = "global_function"
    return m


def _typedef(decl, src: bytes, entry) -> Node | None:
    try:
        alias = _text(_field(decl, "f_alias"), src)
        target = _text(_field(decl, "f_type"), src)
        return Node(
            id=None,
            kind="typedef",
            name=alias,
            owner="",
            source_name=entry.source_name,
            file=str(entry.path),
            span=_span(decl),
            attrs={"target": target},
        )
    except Exception:  # noqa: BLE001 — malformed typedef subtree must not crash the pass
        return None


def extract_file(src: bytes, entry) -> list[Node]:
    tree = parse(src)
    out: list[Node] = []
    for n in _walk(tree.root_node):
        try:
            if n.type == NT["class_decl"]:
                out.extend(_class_and_members(n, src, entry))
            elif n.type == NT["enum_decl"]:
                out.extend(_enum(n, src, entry))
            elif n.type == NT["typedef_decl"] and _field(n, "f_alias") is not None:
                # The anon `typedef` keyword token is also typed `typedef`; it
                # has no `alias` field, so gating on the field skips it and keeps
                # only the real declaration (works at any nesting level).
                td = _typedef(n, src, entry)
                if td is not None:
                    out.append(td)
            elif n.type == NT["method_decl"]:
                # decl_method doubles as a free function; only emit here when it
                # is a true top-level function (class methods are handled by the
                # class walker). Disambiguate by parent node type.
                parent = n.parent
                if parent is not None and parent.type == NT["compilation_unit"]:
                    gf = _global_func(n, src, entry)
                    if gf is not None:
                        out.append(gf)
        except Exception:  # noqa: BLE001, S112 — one bad subtree must not abort the walk
            continue
    return out
