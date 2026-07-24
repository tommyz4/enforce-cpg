"""Issue #6 — ingest a directory (Tier A) or a .pbo (Tier B) as a source."""

import json

import pytest

from enforce_cpg import ingest, mcp_server
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index


def _extracted(tmp_path, cls="PlayerBase"):
    d = tmp_path / "extracted" / "Scripts" / "4_World"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{cls}.c").write_text(f"class {cls} {{}}")
    return tmp_path / "extracted"


def _cfg(tmp_path, body='[project]\nname="p"\ndb_path=".enforce-cpg/index.db"\n'):
    c = tmp_path / "enforce-cpg.toml"
    c.write_text(body)
    return c


def test_ingest_dir_registers_copies_and_indexes(tmp_path):
    cfg = _cfg(tmp_path)
    res = ingest.ingest(str(cfg), str(_extracted(tmp_path)), name="vanilla", kind="core")
    assert res["files"] == 1 and res["sources"] == ["vanilla"]
    # managed copy exists
    assert (tmp_path / ".enforce-cpg" / "sources" / "vanilla").exists()
    # config now registers it, and it indexes
    loaded = load_config(cfg)
    assert any(s.name == "vanilla" and s.kind == "core" for s in loaded.sources)
    stats = build_index(loaded, full=True)
    assert stats["nodes"] >= 1


def test_ingest_empty_dir_errors(tmp_path):
    cfg = _cfg(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="no .c files"):
        ingest.ingest(str(cfg), str(empty), name="x", kind="mod")


def test_ingest_pbo_without_derapifier_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "_find_derapifier", lambda: None)
    cfg = _cfg(tmp_path)
    pbo = tmp_path / "mod.pbo"
    pbo.write_bytes(b"\x00fake")
    with pytest.raises(RuntimeError, match="de-rapifier"):
        ingest.ingest(str(cfg), str(pbo), name="x", kind="mod")


def test_ingest_after_controls_load_order(tmp_path):
    cfg = _cfg(tmp_path)
    ingest.ingest(str(cfg), str(_extracted(tmp_path, "A")), name="A", kind="core")
    # reuse a fresh extracted dir for B and C
    (tmp_path / "b" / "s").mkdir(parents=True)
    (tmp_path / "b" / "s" / "B.c").write_text("class B {}")
    (tmp_path / "c" / "s").mkdir(parents=True)
    (tmp_path / "c" / "s" / "C.c").write_text("class C {}")
    ingest.ingest(str(cfg), str(tmp_path / "b"), name="B", kind="mod")
    res = ingest.ingest(str(cfg), str(tmp_path / "c"), name="C", kind="mod", after="A")
    assert res["sources"] == ["A", "C", "B"]
    # load_order reflects the written order
    loaded = load_config(cfg)
    assert [s.name for s in loaded.sources] == ["A", "C", "B"]
    assert [s.load_order for s in loaded.sources] == [0, 1, 2]


def test_ingest_idempotent_replaces_same_name(tmp_path):
    cfg = _cfg(tmp_path)
    ingest.ingest(str(cfg), str(_extracted(tmp_path)), name="vanilla", kind="core")
    res = ingest.ingest(str(cfg), str(_extracted(tmp_path)), name="vanilla", kind="mod")
    assert res["sources"] == ["vanilla"]           # not duplicated
    assert load_config(cfg).sources[0].kind == "mod"  # updated


def test_ingest_via_dispatcher(tmp_path):
    cfg = _cfg(tmp_path)
    disp = mcp_server.Dispatcher(cfg)
    out = json.loads(disp.call("ingest", {
        "input": str(_extracted(tmp_path)), "name": "vanilla", "kind": "core"}))
    assert out["name"] == "vanilla" and out["files"] == 1
