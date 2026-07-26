"""resolve_config -- config's analogue of resolve_method (config-ingestion Task 5).

Fixtures build a store directly from `extract_config` output (no `build_index`
wiring needed for config yet -- see resolve.py's module note), stamping
`load_order` per "source" exactly like `index.py` does for Enforce Script.
"""

from pathlib import Path

import pytest

from enforce_cpg import cfgparse
from enforce_cpg.extract import extract_config
from enforce_cpg.query import resolve_config
from enforce_cpg.store import Store


class _FakeConfigEntry:
    def __init__(self, source_name):
        self.source_name = source_name
        self.path = Path(f"{source_name}/config.cpp")
        self.pbo_path = None
        self.inner_name = None


def _ingest(store, text, source_name, load_order):
    ast = cfgparse.parse_text(text)
    nodes, _edges = extract_config(_FakeConfigEntry(source_name), ast)
    for n in nodes:
        n.attrs["load_order"] = load_order
        store.add_node(n)


@pytest.fixture
def store3(tmp_path):
    st = Store(tmp_path / "store3.sqlite")
    _ingest(st, 'class Plot { attachments[] = {"a"}; };', "vanilla", 0)
    _ingest(st, 'class Plot { attachments[] += {"b"}; };', "modA", 1)
    _ingest(st, 'class Plot { attachments[] += {"c"}; };', "modB", 2)
    return st


@pytest.fixture
def store_clobber(tmp_path):
    st = Store(tmp_path / "store_clobber.sqlite")
    _ingest(st, 'class Plot { attachments[] = {"x"}; };', "vanilla", 0)
    _ingest(st, 'class Plot { attachments[] += {"y"}; };', "modA", 1)
    _ingest(st, 'class Plot { attachments[] = {"z"}; };', "modB", 2)
    return st


@pytest.fixture
def store_inherit(tmp_path):
    st = Store(tmp_path / "store_inherit.sqlite")
    _ingest(st, "class Parent { scope = 2; }; class Child : Parent { };", "vanilla", 0)
    return st


def test_appends_accumulate_in_load_order(store3):
    r = resolve_config(store3, "Plot", "attachments")
    assert r["value"] == ["a", "b", "c"]
    assert [c["source"] for c in r["chain"]] == ["vanilla", "modA", "modB"]
    assert [c["op"] for c in r["chain"]] == ["=", "+=", "+="]


def test_assign_replaces_everything_prior(store_clobber):
    # vanilla "=", modA "+=", modB "=" -> modB wins alone
    r = resolve_config(store_clobber, "Plot", "attachments")
    assert r["value"] == ["z"]


def test_inherits_from_config_parent(store_inherit):
    # Child : Parent, property declared only on Parent
    assert resolve_config(store_inherit, "Child", "scope")["value"] == 2


def test_unset_property_returns_empty_chain(store3):
    r = resolve_config(store3, "Plot", "nosuchprop")
    assert r["chain"] == [] and r["value"] is None


# --- beyond-the-brief coverage: the scope-chain-aware resolver itself ------


def test_own_declaration_takes_precedence_over_inherited_at_same_load_order(tmp_path):
    """Parent and Child are declared in the same document (load_order 0):
    Parent sets scope=1, Child : Parent also sets scope=2. Own must fold
    *after* inherited at a tie, so Child's own value wins."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(st, "class Parent { scope = 1; }; class Child : Parent { scope = 2; };",
            "vanilla", 0)
    r = resolve_config(st, "Child", "scope")
    assert r["value"] == 2
    assert [c["source"] for c in r["chain"]] == ["vanilla", "vanilla"]


def test_unresolvable_parent_is_left_unresolved_not_guessed(tmp_path):
    """A parent that names no declared class anywhere in the store must not
    be guessed -- Child's own property still resolves, no ancestor chain."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(st, "class Child : NoSuchBase { scope = 5; };", "vanilla", 0)
    r = resolve_config(st, "Child", "scope")
    assert r["value"] == 5  # Child's own declaration still works
    r2 = resolve_config(st, "Child", "inherited_only_prop")
    # class_found=True: Child is a real class, just missing this property --
    # distinct from a typo'd class name (see test_class_found_* below).
    assert r2 == {"chain": [], "value": None, "class_found": True}


def test_delete_marker_is_not_treated_as_an_ordinary_class(tmp_path):
    """`delete X;` lands in the AST as a cfg_class node with is_delete=True
    and no properties -- resolving a property against it must not crash and
    must not fold in any phantom value."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(st, "class Gone { scope = 9; }; delete Gone;", "vanilla", 0)
    r = resolve_config(st, "Gone", "scope")
    # The (undeleted) declaration's own property is still findable by name --
    # the delete marker itself contributes nothing and doesn't crash the fold.
    assert r["value"] == 9


def test_scalar_accumulator_plus_equals_is_diagnostic_not_crash(tmp_path):
    """vanilla declares `scope` as a scalar ("="); modA redeclares the same
    property *name* as an array with "+=" (a real-world type clash across
    layers, not something a single document's grammar can reject since
    fold-by-name spans documents). Must not crash -- treated as replace."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(st, "class Plot { scope = 1; };", "vanilla", 0)
    _ingest(st, "class Plot { scope[] += {2}; };", "modA", 1)
    r = resolve_config(st, "Plot", "scope")
    assert r["value"] == [2]  # treated as replace, not a crash
    diags = st.diagnostics()
    assert any(d["kind"] == "config_fold_scalar_append" for d in diags)


# --- code-review round 2 (2026-07-26): regression coverage for the guards --
# that were correct but unproven -- each of these is mutation-verified RED
# against the specific guard it exists to catch (see task-5-report.md).


def test_scope_chain_prefers_nearest_enclosing_over_first_in_document_decoy(tmp_path):
    """Decoy: CfgVehicles.Base is declared FIRST in the document (so a flat
    same-name match -- the exact heuristic that produced Task 4's 152 wrong
    edges -- would pick it, being first in iteration/insertion order).
    CfgWeapons.Gun : Base must resolve to the nearer CfgWeapons.Base, not the
    decoy, per the innermost-outward lexical scope chain."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(
        st,
        "class CfgVehicles { class Base { scope = 111; }; };"
        "class CfgWeapons { class Base { scope = 222; }; class Gun : Base {}; };",
        "vanilla", 0,
    )
    r = resolve_config(st, "CfgWeapons.Gun", "scope")
    assert r["value"] == 222  # CfgWeapons.Base (nearest enclosing), never 111


def test_delete_marker_does_not_shadow_the_real_ancestor(tmp_path):
    """A `delete Base;` marker nested in CfgWeapons sits exactly where the
    scope chain would otherwise stop (CfgWeapons.Base) -- an unguarded
    lookup would resolve Gun's parent to that delete marker (no properties,
    so `scope` would come back None) instead of continuing outward to the
    real top-level Base."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(
        st,
        "class Base { scope = 7; };"
        "class CfgWeapons { delete Base; class Gun : Base {}; };",
        "vanilla", 0,
    )
    r = resolve_config(st, "CfgWeapons.Gun", "scope")
    assert r["value"] == 7  # the real top-level Base, not the delete marker


def test_chain_sorts_by_load_order_not_insertion_order(tmp_path):
    """modB (load_order=2) is inserted into the store FIRST and vanilla
    (load_order=0) LAST -- insertion/node-id order is the exact opposite of
    load-order. The fold must still be vanilla -> modA -> modB."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(st, 'class Plot { attachments[] += {"c"}; };', "modB", 2)
    _ingest(st, 'class Plot { attachments[] += {"b"}; };', "modA", 1)
    _ingest(st, 'class Plot { attachments[] = {"a"}; };', "vanilla", 0)
    r = resolve_config(st, "Plot", "attachments")
    assert r["value"] == ["a", "b", "c"]
    assert [c["source"] for c in r["chain"]] == ["vanilla", "modA", "modB"]


def test_scalar_append_diagnostic_is_not_duplicated_on_repeat_queries(tmp_path):
    """resolve_config is a read tool -- an MCP client calling it repeatedly
    (e.g. polling) must not keep growing the diagnostics table with copies
    of the same row."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(st, "class Plot { scope = 1; };", "vanilla", 0)
    _ingest(st, "class Plot { scope[] += {2}; };", "modA", 1)
    for _ in range(5):
        resolve_config(st, "Plot", "scope")
    diags = [d for d in st.diagnostics() if d["kind"] == "config_fold_scalar_append"]
    assert len(diags) == 1


def test_parent_resolves_across_sources(tmp_path):
    """vanilla declares CfgVehicles.Bag; a later mod's CfgVehicles.MyBag
    extends it by bare name with no local Bag declaration of its own --
    the cross-source half of the scope-chain fold, exercised nowhere else
    in this file (every other fixture resolves within one document)."""
    st = Store(tmp_path / "db.sqlite")
    _ingest(st, "class CfgVehicles { class Bag { cargo = 10; }; };", "vanilla", 0)
    _ingest(st, "class CfgVehicles { class MyBag : Bag {}; };", "modA", 1)
    r = resolve_config(st, "CfgVehicles.MyBag", "cargo")
    assert r["value"] == 10


# --- final-review minor: class_found discriminates typo vs. unset property --


def test_class_found_true_for_a_real_class_with_no_matching_property(store3):
    """A genuinely-declared class whose queried property was never set
    anywhere: chain/value look identical to the typo'd-class case below, but
    class_found must say the class itself was real."""
    r = resolve_config(store3, "Plot", "nosuchprop")
    assert r == {"chain": [], "value": None, "class_found": True}


def test_class_found_false_for_a_typo_d_class_name(store3):
    """A class name that is declared NOWHERE in the store -- before this
    fix, this returned the exact same {"chain": [], "value": None} as a real
    class with an unset property, with no way for a caller to tell a typo
    from a legitimately-unset value."""
    r = resolve_config(store3, "PlotTypo", "attachments")
    assert r == {"chain": [], "value": None, "class_found": False}
