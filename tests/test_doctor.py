"""Issue #8 — enforce-cpg doctor: setup + index-health report."""

from pathlib import Path

from enforce_cpg import cli, doctor
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index

FIX = Path(__file__).parent / "fixtures" / "mini"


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
