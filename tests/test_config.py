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


def test_load_config_parses_sftp_source_connection_details(tmp_path):
    """Task 7's [remote] extra: a `kind = "sftp"` source's extra TOML keys
    (host/port/username/password) must land in Source.connection verbatim --
    load_config is the only place that reads the raw TOML dict, and nothing
    else exercised this against an actual parsed TOML block (test_remote.py
    only ever constructs Source(...) directly in Python, never through
    load_config)."""
    (tmp_path / "cfg.toml").write_text('''
[project]
name = "demo"
db_path = ".enforce-cpg/index.db"
[[sources]]
name = "game-host"
kind = "sftp"
path = "/mpmissions/../mods"
host = "game.example.invalid"
port = 2222
username = "svc"
password = "hunter2"
''')
    cfg = load_config(tmp_path / "cfg.toml")
    src = cfg.sources[0]
    assert src.kind == "sftp"
    assert src.connection == {
        "host": "game.example.invalid",
        "port": 2222,
        "username": "svc",
        "password": "hunter2",
    }
