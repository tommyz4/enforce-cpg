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


def test_excludes_default_and_config_dirs(tmp_path):
    good = tmp_path / "Scripts" / "4_World"
    good.mkdir(parents=True)
    (good / "Player.c").write_text("class PlayerBase {}")
    # vendored C under a default-excluded dir (.venv) — must be skipped
    venv = tmp_path / ".venv" / "lib"
    venv.mkdir(parents=True)
    (venv / "_speedups.c").write_text("int main(){return 0;}")
    # a dir excluded via config
    vendor = tmp_path / "thirdparty"
    vendor.mkdir()
    (vendor / "x.c").write_text("class X {}")
    src = Source("Mod", "mod", tmp_path, 0)
    names = {e.path.name for e in discover([src], exclude=["thirdparty"])}
    assert "Player.c" in names
    assert "_speedups.c" not in names  # default exclude (.venv)
    assert "x.c" not in names          # config exclude


def test_directory_named_dot_c_is_skipped(tmp_path):
    # some mods ship a folder literally named "Settings.c" holding real scripts;
    # rglob("*.c") matches the directory too, which must not become a FileEntry.
    d = tmp_path / "Scripts" / "3_Game" / "Settings.c"
    d.mkdir(parents=True)
    (d / "Inner.c").write_text("class Inner {}")
    src = Source("Mod", "mod", tmp_path, 0)
    entries = discover([src])
    paths = {e.path.name for e in entries}
    assert "Inner.c" in paths          # real file inside the .c-named dir is found
    assert all(e.path.is_file() for e in entries)  # no directory entries
    assert "Settings.c" not in {e.path.name for e in entries if e.path.is_dir()}
