import asyncio
import json
from pathlib import Path

from enforce_cpg import mcp_server
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index

FIX = Path(__file__).parent / "fixtures" / "mini"


def _cfg(tmp_path):
    db = tmp_path / "db.sqlite"
    c = tmp_path / "c.toml"
    c.write_text(f"""
[project]
name="mini"
db_path="{db}"
[[sources]]
name="vanilla"
kind="core"
path="{FIX / 'vanilla'}"
[[sources]]
name="modA"
kind="mod"
path="{FIX / 'modA'}"
[[sources]]
name="modB"
kind="mod"
path="{FIX / 'modB'}"
""")
    return c


def test_dispatch_resolve_method(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("resolve_method", {"cls": "Animal", "method": "Speak"}))
    assert [e["source"] for e in out["stack"]] == ["vanilla", "modA", "modB"]


def test_unknown_symbol_degrades(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("find_symbol", {"name": "Nope"}))
    assert out == [] or out.get("results") == []


def test_find_symbol_hits_fixture(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("find_symbol", {"name": "Animal"}))
    assert isinstance(out, list) and len(out) >= 1


def test_missing_arg_degrades(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("find_symbol", {}))
    assert out.get("results") == []
    assert "missing arg" in out.get("note", "")


def test_unknown_tool_degrades(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("bogus_tool", {}))
    assert out.get("results") == []
    assert "unknown tool" in out.get("note", "")


def test_build_server_lists_all_tools(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    server = mcp_server.build_server(cfg_path)
    handler = server.request_handlers[__import__("mcp.types", fromlist=["ListToolsRequest"]).ListToolsRequest]

    async def _drive():
        from mcp import types
        req = types.ListToolsRequest(method="tools/list")
        result = await handler(req)
        return result.root.tools

    tools = asyncio.run(_drive())
    names = sorted(t.name for t in tools)
    assert names == sorted([
        "reindex", "find_symbol", "find_references", "find_callers",
        "resolve_method", "get_inheritance", "impact_of_change", "get_overview",
        "audit_overrides", "resolve_config", "audit_configs", "mod_surface",
        "doctor", "ingest",
    ])
    # Computed, not hardcoded a second time -- _list_tools must serve exactly
    # what's registered in _TOOL_SPECS, so this can never silently drift the
    # way the "12 tools" prose comments did when this task added 2 more.
    assert len(tools) == len(mcp_server._TOOL_SPECS)
    # resolve_config/audit_configs (config-ingestion Task 6) registered with
    # their documented parameter names.
    by_name = {t.name: t for t in tools}
    assert set(by_name["resolve_config"].inputSchema["required"]) == {"cls", "property"}
    assert by_name["audit_configs"].inputSchema["properties"] == {}
    # audit_overrides' description must point callers at audit_configs for
    # config evidence (the 2026-07-25 misdiagnosis this exists to prevent).
    assert "audit_configs" in by_name["audit_overrides"].description
    assert "script" in by_name["audit_overrides"].description.lower()
    # Attribution exposed over the protocol via instructions.
    from enforce_cpg import ATTRIBUTION
    assert server.instructions == ATTRIBUTION


# --- resolve_config / audit_configs (config-ingestion Task 6) ---------------


def _cfg_with_config_sources(tmp_path):
    modA = tmp_path / "modA_cfg"
    modA.mkdir()
    (modA / "config.cpp").write_text('class Plot { attachments[] = {"x"}; };')
    modB = tmp_path / "modB_cfg"
    modB.mkdir()
    (modB / "config.cpp").write_text('class Plot { attachments[] += {"y"}; };')
    db = tmp_path / "db.sqlite"
    c = tmp_path / "c.toml"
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
    return c


def test_dispatch_resolve_config(tmp_path):
    cfg_path = _cfg_with_config_sources(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("resolve_config", {"cls": "Plot", "property": "attachments"}))
    assert out["value"] == ["x", "y"]
    assert [c["source"] for c in out["chain"]] == ["modA", "modB"]


def test_dispatch_audit_configs(tmp_path):
    cfg_path = _cfg_with_config_sources(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("audit_configs", {}))
    # A pure "+=" append is not a clobber -- audit_configs reports nothing here.
    assert out == []
