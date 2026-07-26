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


def _project_bad_bin_inside_pbo(tmp_path, make_pbo):
    src = tmp_path / "modC_src"
    src.mkdir()
    bad = bytearray((FIXTURES / "sample.bin").read_bytes())
    bad[4] = 0xFE  # corrupt the rapified version field -> DerapError
    (src / "mod.pbo").write_bytes(make_pbo([(b"config.bin", bytes(bad))]))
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
    """The loose-file direction of the F1 regression: file_key for a loose
    config equals str(path), so this must keep working exactly as before."""
    cfg_path = _project_bad_bin(tmp_path)
    rep = doctor.run(load_config(cfg_path))
    s = next(s for s in rep["sources"] if s["name"] == "modC")
    assert s["cfg_bin_skipped"] == 1
    assert any("rapified" in w.lower() or "config.bin" in w.lower() for w in rep["warnings"])


def test_reports_skipped_unsupported_config_bin_inside_pbo(tmp_path, make_pbo):
    """The PBO-embedded direction of the F1 regression (final review): before
    the fix, index.py recorded this diagnostic with str(ce.path) -- the
    containing .pbo's path, e.g. ".../mod.pbo" -- losing the inner entry
    name entirely. doctor's cfg_bin_skipped test then checked whether THAT
    (pre-'!') string ended in ".bin", which a .pbo path never does, so a
    PBO-embedded unsupported config.bin was completely invisible: 0 skipped,
    cfg_parse_rate=1.0, no warning -- indistinguishable from a clean source.
    12 of 17 real-world configs in this project's own smoke corpus are
    PBO-embedded, so this was the dominant real case, not an edge case."""
    cfg_path = _project_bad_bin_inside_pbo(tmp_path, make_pbo)
    rep = doctor.run(load_config(cfg_path))
    s = next(s for s in rep["sources"] if s["name"] == "modC")
    assert s["cfg_bin_skipped"] == 1
    assert s["cfg_parse_ok"] == 0
    assert s["cfg_parse_rate"] == 0.0  # not 1.0 -- the one attempted config failed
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


# --- code-review round 2 (2026-07-26): regression coverage for 4 findings ---


def test_doctor_config_counters_stable_across_incremental_reindex(tmp_path, make_pbo):
    """The Important finding: build_index only clears the diagnostics table
    on full=True (store.reset()); an incremental (full=False) reindex --
    the MCP `reindex` tool's default -- re-discovers/re-parses every config
    entry again without clearing prior diagnostics, so the SAME still-bad
    config.bin and the SAME still-unopenable PBO each add a fresh
    diagnostic row every call. If doctor counted diagnostic rows (the
    original bug), cfg_bin_skipped/pbos_failed and the cfg_parse_rate
    derived from them would inflate/degrade on every subsequent doctor
    call even though nothing about the corpus changed. They must instead
    count distinct failing file paths and stay constant."""
    src = tmp_path / "modC_src"
    src.mkdir()
    (src / "config.cpp").write_text('class A { v = 1; };')  # 1 good
    bad = bytearray((FIXTURES / "sample.bin").read_bytes())
    bad[4] = 0xFE  # corrupt the rapified version field -> DerapError
    (src / "config.bin").write_bytes(bytes(bad))  # 1 bad, always fails the same way
    (src / "bad.pbo").write_bytes(b"not a real pbo header at all, way too short")  # 1 bad pbo
    cfg_path = _write_single_source_cfg(tmp_path, src)
    cfg = load_config(cfg_path)
    build_index(cfg, full=True)

    reports = [doctor.run(cfg)]
    for _ in range(2):
        build_index(cfg, full=False)  # re-discovers + re-fails the same 2 bad files again
        reports.append(doctor.run(cfg))

    sources = [next(s for s in r["sources"] if s["name"] == "modC") for r in reports]
    assert [s["cfg_bin_skipped"] for s in sources] == [1, 1, 1]
    assert [s["pbos_failed"] for s in sources] == [1, 1, 1]
    rates = {s["cfg_parse_rate"] for s in sources}
    assert len(rates) == 1, f"cfg_parse_rate drifted across incremental reindexes: {rates}"


def test_doctor_pbo_warning_fires_on_partial_pbo_failure(tmp_path, make_pbo):
    """Reviewer-reproduced gap: the old `pbos_opened == 0 and pbos_failed >
    0` guard meant a source with e.g. 17 good PBOs and 1 corrupt one (some
    opened successfully) produced ZERO warnings -- the corrupt PBO was
    silently invisible. The warning must fire whenever ANY PBO failed,
    regardless of how many others succeeded."""
    src = tmp_path / "modC_src"
    src.mkdir()
    (src / "good.pbo").write_bytes(
        make_pbo([(b"config.cpp", b'class A { v = 1; };')])
    )
    (src / "bad.pbo").write_bytes(b"not a real pbo header at all, way too short")
    cfg_path = _write_single_source_cfg(tmp_path, src)
    cfg = load_config(cfg_path)
    build_index(cfg, full=True)

    rep = doctor.run(cfg)
    s = next(s for s in rep["sources"] if s["name"] == "modC")
    assert s["pbos_opened"] == 1 and s["pbos_failed"] == 1  # partial failure, not total
    assert any("could not be opened" in w.lower() for w in rep["warnings"])


def test_doctor_warns_on_unwired_sftp_source(tmp_path):
    """F5 (final review): kind="sftp" sources aren't consulted by discovery
    at all -- discover()/discover_configs() never look at Source.kind -- so
    a configured sftp source silently contributes 0 files and 0 configs,
    identical to a source that's simply empty. This must warn honestly, and
    must fire even before the project has ever been indexed (like the
    no-core warning above), since the gap is in cfg.sources itself, not in
    anything the store recorded."""
    db = tmp_path / "db.sqlite"
    c = tmp_path / "c.toml"
    c.write_text(f'''
[project]
name="mini"
db_path="{db}"
[[sources]]
name="live-server"
kind="sftp"
path="/mpmissions"
host="game.example.invalid"
username="svc"
''')
    rep = doctor.run(load_config(c))
    assert any("sftp" in w.lower() for w in rep["warnings"])


def test_doctor_no_configs_warning_suppressed_before_first_index(tmp_path):
    """Reviewer-reproduced gap: `files` (script count) comes from a LIVE
    filesystem scan, but `cfg_parse_ok` comes from the store's last index
    run -- a source freshly added to enforce-cpg.toml, with doctor run
    BEFORE the next reindex, has real script files on disk (files > 0) but
    zero nodes of any kind in the store yet (never indexed at all). That
    must read as "not indexed yet", not "0 configs indexed" -- the store
    has no run for this source to judge at all."""
    # Index a project with only 'modA' (no config.cpp anywhere).
    db = tmp_path / "db.sqlite"
    c = tmp_path / "c.toml"
    modA = tmp_path / "modA_src"
    modA.mkdir()
    (modA / "Foo.c").write_text("class Foo { void Bar() {} }")
    c.write_text(f'''
[project]
name="mini"
db_path="{db}"
[[sources]]
name="modA"
kind="mod"
path="{modA}"
''')
    build_index(load_config(c), full=True)

    # Now add a brand-new 'modB' source with real script files on disk, but
    # do NOT reindex before calling doctor.
    modB = tmp_path / "modB_src"
    modB.mkdir()
    (modB / "Bar.c").write_text("class Bar { void Baz() {} }")
    c.write_text(f'''
[project]
name="mini"
db_path="{db}"
[[sources]]
name="modA"
kind="mod"
path="{modA}"
[[sources]]
name="modB"
kind="mod"
path="{modB}"
''')

    rep = doctor.run(load_config(c))
    modB_dict = next(s for s in rep["sources"] if s["name"] == "modB")
    assert modB_dict["files"] > 0  # the live scan does see modB's script file
    assert not any("modB" in w and ("no configs" in w.lower() or "0 configs indexed" in w.lower())
                   for w in rep["warnings"])
