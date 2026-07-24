from pathlib import Path

from enforce_cpg import query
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
path="{FIX/'vanilla'}"
[[sources]]
name="modA"
kind="mod"
path="{FIX/'modA'}"
[[sources]]
name="modB"
kind="mod"
path="{FIX/'modB'}"
''')
    return load_config(c)


def test_override_stack_order_and_cut_chain(tmp_path):
    cfg = _cfg(tmp_path)
    build_index(cfg, full=True)
    st = Store(cfg.db_path)
    res = query.resolve_method(st, "Animal", "Speak")
    order = [(e["source"], e["is_base"]) for e in res["stack"]]
    # vanilla base first, then modA (load 1), then modB (load 2)
    assert order == [("vanilla", True), ("modA", False), ("modB", False)]
    # modB overrides without super -> cut chain reported
    assert any(cc["source"] == "modB" for cc in res["cut_chains"])
