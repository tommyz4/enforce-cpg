from enforce_cpg.config import Source
from enforce_cpg.discovery import discover, discover_configs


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


def test_discovers_loose_config_cpp(tmp_path):
    (tmp_path / "config.cpp").write_text("class A { v = 1; };")
    (tmp_path / "x.c").write_text("class X {}")
    src = Source("Mod", "mod", tmp_path, 0)
    cfgs, diagnostics = discover_configs([src])
    assert [c.inner_name or c.path.name for c in cfgs] == ["config.cpp"]
    assert diagnostics == []
    # script discovery must be unaffected
    assert [e.path.name for e in discover([src])] == ["x.c"]


def test_discovers_config_inside_pbo(tmp_path, make_pbo):
    (tmp_path / "mod.pbo").write_bytes(make_pbo([(b"cfg\\config.cpp", b"class A { v = 1; };")]))
    src = Source("Mod", "mod", tmp_path, 0)
    cfgs, diagnostics = discover_configs([src])
    assert len(cfgs) == 1
    assert cfgs[0].inner_name.endswith("config.cpp")
    assert cfgs[0].pbo_path.name == "mod.pbo"
    assert diagnostics == []


def test_discovers_loose_config_bin_and_reports_kind(tmp_path):
    (tmp_path / "config.bin").write_bytes(b"\x00raP\x00\x00\x00\x00\x08\x00\x00\x00\x00\x00\x00\x00")
    src = Source("Mod", "mod", tmp_path, 0)
    cfgs, _diagnostics = discover_configs([src])
    assert len(cfgs) == 1
    assert cfgs[0].kind == "bin"
    assert cfgs[0].pbo_path is None
    assert cfgs[0].inner_name is None


def test_discover_configs_excludes_default_and_config_dirs(tmp_path):
    (tmp_path / "config.cpp").write_text("class A {};")
    venv = tmp_path / ".venv" / "lib"
    venv.mkdir(parents=True)
    (venv / "config.cpp").write_text("class B {};")
    vendor = tmp_path / "thirdparty"
    vendor.mkdir()
    (vendor / "config.cpp").write_text("class C {};")
    src = Source("Mod", "mod", tmp_path, 0)
    cfgs, _diagnostics = discover_configs([src], exclude=["thirdparty"])
    files = {str(c.path) for c in cfgs}
    assert str(tmp_path / "config.cpp") in files
    assert str(venv / "config.cpp") not in files
    assert str(vendor / "config.cpp") not in files


def test_discover_configs_tolerates_corrupt_pbo_among_good_ones(tmp_path, make_pbo):
    good1 = make_pbo([(b"config.cpp", b"class A {};")])
    good2 = make_pbo([(b"config.cpp", b"class B {};")])
    (tmp_path / "good1.pbo").write_bytes(good1)
    (tmp_path / "bad.pbo").write_bytes(b"not a real pbo header at all, way too short")
    (tmp_path / "good2.pbo").write_bytes(good2)
    src = Source("Mod", "mod", tmp_path, 0)
    # diagnostics is always populated -- never an opt-in a caller can forget
    # to pass and silently lose the failure through.
    cfgs, diagnostics = discover_configs([src])
    pbo_names = sorted(c.pbo_path.name for c in cfgs)
    assert pbo_names == ["good1.pbo", "good2.pbo"]
    assert len(diagnostics) == 1
    assert diagnostics[0]["file"].endswith("bad.pbo")
    assert diagnostics[0]["kind"] == "pbo_error"
