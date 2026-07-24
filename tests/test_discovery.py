from pathlib import Path
from enforce_cpg.config import Source
from enforce_cpg.discovery import discover


def test_discovers_and_tags_layer(tmp_path):
    d = tmp_path / "Scripts" / "4_World"
    d.mkdir(parents=True)
    (d / "Player.c").write_text("class PlayerBase {}")
    (tmp_path / "loose.c").write_text("class X {}")
    src = Source("Mod", "mod", tmp_path, 0)
    entries = discover([src])
    by_name = {e.path.name: e for e in entries}
    assert by_name["Player.c"].layer == 4
    assert by_name["Player.c"].layer_name == "4_World"
    assert by_name["loose.c"].layer == 0
    assert all(e.source_name == "Mod" for e in entries)
