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
    assert r2 == {"chain": [], "value": None}  # no phantom ancestor found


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
