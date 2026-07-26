"""Issue #8 — enforce-cpg doctor: setup + index-health report."""

from pathlib import Path

from enforce_cpg import cli, doctor
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index

FIX = Path(__file__).parent / "fixtures" / "mini"
FIXTURES = Path(__file__).parent / "fixtures"


def _write_cfg(tmp_path, *, with_core: bool):
    db = tmp_path / "db.sqlite"
    c = tmp_path / "c.toml"
    core = (f'[[sources]]\nname="vanilla"\nkind="core"\npath="{FIX / "vanilla"}"\n'
            if with_core else "")
    c.write_text(f'''
[project]
name="mini"
db_path="{db}"
{core}[[sources]]
name="modA"
kind="mod"
path="{FIX / "modA"}"
''')
    return c


def test_doctor_warns_when_no_core_and_reports_coverage(tmp_path):
    cfg_path = _write_cfg(tmp_path, with_core=False)
    build_index(load_config(cfg_path), full=True)
    report = doctor.run(load_config(cfg_path))
    assert any("core" in w.lower() for w in report["warnings"])
    modA = next(s for s in report["sources"] if s["name"] == "modA")
    assert modA["resolved"] is True and modA["files"] >= 1
    assert modA["parse_rate"] == 1.0
    assert report["index"]["indexed"] is True
    assert report["index"]["nodes"] > 0
    assert "diagnostics" in report["index"]


def test_doctor_no_core_warning_when_core_present(tmp_path):
    cfg_path = _write_cfg(tmp_path, with_core=True)
    build_index(load_config(cfg_path), full=True)
    report = doctor.run(load_config(cfg_path))
    assert not any("core" in w.lower() for w in report["warnings"])


def test_doctor_reports_unindexed(tmp_path):
    cfg_path = _write_cfg(tmp_path, with_core=True)  # never built
    report = doctor.run(load_config(cfg_path))
    assert report["index"]["indexed"] is False


def test_doctor_cli_prints_report(tmp_path, capsys):
    cfg_path = _write_cfg(tmp_path, with_core=False)
    build_index(load_config(cfg_path), full=True)
    assert cli.main(["doctor", "--config", str(cfg_path)]) == 0
    out = capsys.readouterr().out
    assert "doctor" in out and "modA" in out
    assert "core" in out.lower()  # the missing-vanilla warning is surfaced


# --- config coverage (config-ingestion Task 6) ------------------------------
#
# Per the module docstring, these counters must come from the store's real
# last build_index run (nodes + diagnostics), never from a fresh parallel
# discover_configs/parse walk -- so every fixture below builds the index
# first, exactly like a real `enforce-cpg index` before `enforce-cpg doctor`.


def _write_single_source_cfg(tmp_path, src_dir):
    db = tmp_path / "db.sqlite"
    c = tmp_path / "c.toml"
    c.write_text(f'''
[project]
name="mini"
db_path="{db}"
[[sources]]
name="modC"
kind="mod"
path="{src_dir}"
''')
    return c


def _project_with_configs(tmp_path):
    src = tmp_path / "modC_src"
    src.mkdir()
    (src / "config.cpp").write_text('class CfgVehicles { class Car { scope = 2; }; };')
    cfg_path = _write_single_source_cfg(tmp_path, src)
    cfg = load_config(cfg_path)
    build_index(cfg, full=True)
    return cfg_path


def _project_scripts_only(tmp_path):
    src = tmp_path / "modC_src"
    src.mkdir()
    (src / "Foo.c").write_text("class Foo { void Bar() {} }")
    cfg_path = _write_single_source_cfg(tmp_path, src)
    cfg = load_config(cfg_path)
    build_index(cfg, full=True)
    return cfg_path


def _project_bad_bin(tmp_path):
    src = tmp_path / "modC_src"
    src.mkdir()
    bad = bytearray((FIXTURES / "sample.bin").read_bytes())
    bad[4] = 0xFE  # corrupt the rapified version field -> DerapError
    (src / "config.bin").write_bytes(bytes(bad))
    cfg_path = _write_single_source_cfg(tmp_path, src)
    cfg = load_config(cfg_path)
    build_index(cfg, full=True)
    return cfg_path


def test_reports_config_counts_per_source(tmp_path):
    cfg_path = _project_with_configs(tmp_path)
    rep = doctor.run(load_config(cfg_path))
    s = next(s for s in rep["sources"] if s["name"] == "modC")
    assert s["cfg_cpp"] == 1 and s["cfg_bin"] == 0 and s["cfg_parse_ok"] == 1
    assert s["cfg_bin_skipped"] == 0
    assert s["cfg_parse_rate"] == 1.0


def test_warns_when_source_has_scripts_but_no_configs(tmp_path):
    cfg_path = _project_scripts_only(tmp_path)
    rep = doctor.run(load_config(cfg_path))
    assert any("no configs" in w.lower() or "0 configs indexed" in w.lower()
               for w in rep["warnings"])


def test_reports_skipped_unsupported_config_bin(tmp_path):
    cfg_path = _project_bad_bin(tmp_path)
    rep = doctor.run(load_config(cfg_path))
    s = next(s for s in rep["sources"] if s["name"] == "modC")
    assert s["cfg_bin_skipped"] == 1
    assert any("rapified" in w.lower() or "config.bin" in w.lower() for w in rep["warnings"])


def test_doctor_config_counts_come_from_store_not_a_parallel_walk(tmp_path):
    """The letter of the requirement: build the index, then delete the
    source config.cpp from disk entirely. A parallel filesystem walk would
    now report 0 configs (or crash on a missing file); the real store-driven
    counters must still reflect what was actually indexed."""
    cfg_path = _project_with_configs(tmp_path)
    cfg = load_config(cfg_path)
    src_dir = cfg.sources[0].path
    (src_dir / "config.cpp").unlink()

    rep = doctor.run(cfg)
    s = next(s for s in rep["sources"] if s["name"] == "modC")
    assert s["cfg_cpp"] == 1 and s["cfg_parse_ok"] == 1  # unaffected by the deletion


def test_doctor_pbo_source_with_nothing_openable_warns(tmp_path, make_pbo):
    src = tmp_path / "modC_src"
    src.mkdir()
    (src / "bad.pbo").write_bytes(b"not a real pbo header at all, way too short")
    cfg_path = _write_single_source_cfg(tmp_path, src)
    cfg = load_config(cfg_path)
    build_index(cfg, full=True)

    rep = doctor.run(cfg)
    s = next(s for s in rep["sources"] if s["name"] == "modC")
    assert s["pbos_opened"] == 0 and s["pbos_failed"] == 1
    assert any("could not be opened" in w.lower() or "none could be opened" in w.lower()
               for w in rep["warnings"])
