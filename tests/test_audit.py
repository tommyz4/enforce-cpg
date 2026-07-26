"""Issue #7 — corpus-wide override audit + mod surface."""

import json
from pathlib import Path

import pytest

from enforce_cpg import cfgparse, mcp_server, query
from enforce_cpg.config import load_config
from enforce_cpg.extract import extract_config
from enforce_cpg.index import build_index
from enforce_cpg.query import audit_configs
from enforce_cpg.store import Store

FIX = Path(__file__).parent / "fixtures" / "mini"


def _cfg(tmp_path):
    db = tmp_path / "db.sqlite"
    c = tmp_path / "c.toml"
    c.write_text(f'''
[project]
name="mini"
db_path="{db}"
[[sources]]
name="vanilla"
kind="core"
path="{FIX / 'vanilla'}"
[[sources]]
name="modA"
kind="mod"
path="{FIX / 'modA'}"
[[sources]]
name="modB"
kind="mod"
path="{FIX / 'modB'}"
''')
    return c


def test_audit_overrides_finds_modb_cut_chain(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    st = Store(load_config(cfg_path).db_path)
    hits = [a for a in query.audit_overrides(st)
            if a["class"] == "Animal" and a["method"] == "Speak"]
    modb = next((a for a in hits if a["source"] == "modB"), None)
    assert modb is not None
    # stack is [vanilla(base), modA, modB]; modB overrides w/o super -> 2 disabled
    assert modb["disabled_layers"] == 2
    # modA calls super, so it is NOT a cut chain
    assert not any(a["source"] == "modA" for a in hits)


def test_mod_surface_lists_overridden_methods(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    st = Store(load_config(cfg_path).db_path)
    surf = query.mod_surface(st, "modA")
    row = next((s for s in surf if s["class"] == "Animal" and s["method"] == "Speak"), None)
    assert row is not None
    assert "vanilla" in row["overrides_from"]


def test_audit_tools_via_dispatcher(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    audit = json.loads(disp.call("audit_overrides", {}))
    assert any(a["source"] == "modB" for a in audit)
    surf = json.loads(disp.call("mod_surface", {"source": "modA"}))
    assert any(s["class"] == "Animal" for s in surf)


# --- audit_configs (config-ingestion Task 5) --------------------------------


class _FakeConfigEntry:
    def __init__(self, source_name):
        self.source_name = source_name
        self.path = Path(f"{source_name}/config.cpp")
        self.pbo_path = None
        self.inner_name = None


def _ingest_config(store, text, source_name, load_order):
    ast = cfgparse.parse_text(text)
    nodes, _edges = extract_config(_FakeConfigEntry(source_name), ast)
    for n in nodes:
        n.attrs["load_order"] = load_order
        store.add_node(n)


@pytest.fixture
def store3(tmp_path):
    st = Store(tmp_path / "store3.sqlite")
    _ingest_config(st, 'class Plot { attachments[] = {"a"}; };', "vanilla", 0)
    _ingest_config(st, 'class Plot { attachments[] += {"b"}; };', "modA", 1)
    _ingest_config(st, 'class Plot { attachments[] += {"c"}; };', "modB", 2)
    return st


@pytest.fixture
def store_clobber(tmp_path):
    st = Store(tmp_path / "store_clobber.sqlite")
    _ingest_config(st, 'class Plot { attachments[] = {"x"}; };', "vanilla", 0)
    _ingest_config(st, 'class Plot { attachments[] += {"y"}; };', "modA", 1)
    _ingest_config(st, 'class Plot { attachments[] = {"z"}; };', "modB", 2)
    return st


def test_audit_configs_flags_assign_clobbering_append(store_clobber):
    findings = audit_configs(store_clobber)
    hit = next((f for f in findings if f["class"] == "Plot" and f["property"] == "attachments"
                and f["source"] == "modB" and f["discarded_layers"] == 2), None)
    assert hit is not None
    # code-review round 2: the headline case (an "=" discarding a "+=")
    # gets its first-ever direct assertion here -- modA's "+=" is among the
    # 2 discarded layers, and modB's value ["z"] differs from what vanilla+
    # modA had accumulated (["x", "y"]).
    assert hit["discards_append"] is True
    assert hit["value_changed"] is True


def test_audit_configs_labels_verbatim_redeclaration_as_not_changed(tmp_path):
    """A mod re-declaring the exact same value another layer already set is
    layer noise, not a clobber -- it must still be reported (the brief's
    rule: every non-first "=" is a row) but labeled distinctly from a real
    value change, and it never discards a "+=" since there isn't one here."""
    st = Store(tmp_path / "verbatim.sqlite")
    _ingest_config(st, "class Plot { scope = 2; };", "vanilla", 0)
    _ingest_config(st, "class Plot { scope = 2; };", "modA", 1)
    findings = audit_configs(st)
    hit = next(f for f in findings if f["class"] == "Plot" and f["property"] == "scope")
    assert hit["source"] == "modA"
    assert hit["value_changed"] is False
    assert hit["discards_append"] is False


def test_audit_configs_ignores_pure_appends(store3):
    assert audit_configs(store3) == []


# --- final review round (2026-07-26): id-vs-load_order sort guard, the twin
# of resolve_config's test_chain_sorts_by_load_order_not_insertion_order ----


def test_audit_configs_sorts_by_load_order_not_insertion_id(tmp_path):
    """modB (load_order=2) is ingested FIRST -- so it gets the LOWEST node
    ids -- and vanilla (load_order=0) is ingested LAST -- so it gets the
    HIGHEST ids. Insertion/id order is the exact opposite of load order.
    This is the same shape as test_audit_configs_flags_assign_clobbering_append
    (vanilla "=", modA "+=", modB "="), just with insertion order reversed.

    If audit_configs' stack sort ever collapsed to `n.id` alone (dropping
    load_order from the sort key -- the config-ingestion Task 5 twin of a bug
    already fixed once in resolve_config), the stack would be ordered
    modB -> modA -> vanilla by id instead of vanilla -> modA -> modB by load
    order, and this exact clobber (modB's "=" discarding modA's "+=") would
    no longer be attributed to modB -- the real finding disappears."""
    st = Store(tmp_path / "id_divergence.sqlite")
    _ingest_config(st, 'class Plot { attachments[] = {"z"}; };', "modB", 2)
    _ingest_config(st, 'class Plot { attachments[] += {"y"}; };', "modA", 1)
    _ingest_config(st, 'class Plot { attachments[] = {"x"}; };', "vanilla", 0)

    findings = audit_configs(st)
    hit = next((f for f in findings if f["class"] == "Plot" and f["property"] == "attachments"
                and f["source"] == "modB"), None)
    assert hit is not None
    assert hit["discarded_layers"] == 2
    assert hit["discards_append"] is True
    assert hit["value_changed"] is True
