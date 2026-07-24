from pathlib import Path
from enforce_cpg.config import load_config


def test_load_orders_sources(tmp_path):
    (tmp_path / "cfg.toml").write_text('''
[project]
name = "demo"
db_path = ".enforce-cpg/index.db"
[[sources]]
name = "vanilla"
kind = "core"
path = "/v"
[[sources]]
name = "ModA"
kind = "mod"
path = "/a"
''')
    cfg = load_config(tmp_path / "cfg.toml")
    assert cfg.name == "demo"
    assert [s.name for s in cfg.sources] == ["vanilla", "ModA"]
    assert cfg.sources[0].load_order == 0
    assert cfg.sources[1].load_order == 1
    assert cfg.sources[0].kind == "core"
