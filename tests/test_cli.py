from pathlib import Path

from enforce_cpg import cli

FIX = Path(__file__).parent / "fixtures" / "mini"

def _write_cfg(tmp_path):
    db = tmp_path / "db.sqlite"
    cfg = tmp_path / "cfg.toml"
    cfg.write_text(f'''
[project]
name = "mini"
db_path = "{db}"
[[sources]]
name = "vanilla"
kind = "core"
path = "{FIX / 'vanilla'}"
[[sources]]
name = "modA"
kind = "mod"
path = "{FIX / 'modA'}"
[[sources]]
name = "modB"
kind = "mod"
path = "{FIX / 'modB'}"
''')
    return cfg

def test_index_then_find_symbol(tmp_path, capsys):
    cfg = _write_cfg(tmp_path)
    assert cli.main(["index", "--config", str(cfg), "--full"]) == 0
    assert cli.main(["find-symbol", "Speak", "--config", str(cfg)]) == 0
    out = capsys.readouterr().out
    assert "Speak" in out
    assert "Animal" in out

def test_version_prints_attribution(capsys):
    assert cli.main(["--version"]) == 0
    assert "tommyz4" in capsys.readouterr().out
