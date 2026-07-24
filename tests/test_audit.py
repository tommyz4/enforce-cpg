"""Issue #7 — corpus-wide override audit + mod surface."""

import json
from pathlib import Path

from enforce_cpg import mcp_server, query
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index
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
