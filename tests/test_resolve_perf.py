"""Regression guard for issue #2: resolve_all must not re-read all method_defs
once per (owner, name) override pair.

Before the fix, the override step called ``override_stack`` for every distinct
pair, and each call issued ``store.nodes(kind="method_def")`` — a full table
read + JSON parse. That is O(pairs x methods). This test counts ``store.nodes``
reads during ``resolve_all`` and asserts they do NOT scale with the number of
override pairs. It also pins the behaviour (one OVERRIDES + one SUPER_CALL edge
per 2-layer pair) so the optimization can't silently change results.
"""

from enforce_cpg.model import Node, Span
from enforce_cpg.store import Store


def _fragment(name, source, file, modded, load_order, layer):
    return Node(None, "class_fragment", name, "", source, file, Span(1, 0, 2, 0),
                {"is_modded": modded, "extends": "", "load_order": load_order, "layer": layer})


def _method(name, owner, source, file, load_order, layer, calls_super):
    return Node(None, "method_def", name, owner, source, file, Span(1, 0, 1, 0),
                {"load_order": load_order, "layer": layer,
                 "calls_super": calls_super, "calls": []})


def _seed_override_pairs(st, n):
    """n classes, each with a vanilla base + one modded layer overriding Do()
    with super -> n two-layer override stacks (n OVERRIDES, n SUPER_CALL)."""
    for i in range(n):
        cls = f"C{i}"
        vf, mf = f"/vanilla/{cls}.c", f"/modA/{cls}.c"
        st.add_node(_fragment(cls, "vanilla", vf, False, 0, 3))
        st.add_node(_method("Do", cls, "vanilla", vf, 0, 3, False))
        st.add_node(_fragment(cls, "modA", mf, True, 1, 4))
        st.add_node(_method("Do", cls, "modA", mf, 1, 4, True))


def test_resolve_all_reads_are_constant_in_pair_count(tmp_path):
    from enforce_cpg import resolve
    st = Store(tmp_path / "db.sqlite")
    n = 40
    _seed_override_pairs(st, n)

    calls = {"nodes": 0}
    orig = st.nodes

    def counting(*a, **k):
        calls["nodes"] += 1
        return orig(*a, **k)

    st.nodes = counting
    resolve.resolve_all(st, cfg=None)

    # Before the fix this was ~8 + n (~48). After: O(1), independent of n.
    assert calls["nodes"] <= 10, (
        f"resolve_all issued {calls['nodes']} store.nodes() reads for {n} "
        f"override pairs — expected O(1), not O(pairs)"
    )
    # Behaviour must be unchanged: exactly one OVERRIDES + one SUPER_CALL per pair.
    assert len(st.edges(kind="OVERRIDES")) == n
    assert len(st.edges(kind="SUPER_CALL")) == n
