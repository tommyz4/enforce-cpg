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
        "audit_overrides", "mod_surface", "doctor", "ingest",
    ])
    # Attribution exposed over the protocol via instructions.
    from enforce_cpg import ATTRIBUTION
    assert server.instructions == ATTRIBUTION
