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

def test_config_defaults_to_env_var(tmp_path, capsys, monkeypatch):
    """With no --config, the CLI honors ENFORCE_CPG_CONFIG (same resolution as the MCP
    server), so `enforce-cpg reindex` run outside the project dir doesn't silently read a
    missing/wrong config."""
    cfg = _write_cfg(tmp_path)
    monkeypatch.setenv("ENFORCE_CPG_CONFIG", str(cfg))
    assert cli.main(["index", "--full"]) == 0          # no --config -> env var
    assert cli.main(["find-symbol", "Speak"]) == 0      # no --config -> env var
    assert "Speak" in capsys.readouterr().out


def test_explicit_config_overrides_env_var(tmp_path, monkeypatch):
    """An explicit --config still wins over ENFORCE_CPG_CONFIG."""
    cfg = _write_cfg(tmp_path)
    monkeypatch.setenv("ENFORCE_CPG_CONFIG", str(tmp_path / "does-not-exist.toml"))
    assert cli.main(["index", "--config", str(cfg), "--full"]) == 0


def test_version_prints_attribution(capsys):
    assert cli.main(["--version"]) == 0
    assert "tommyz4" in capsys.readouterr().out
