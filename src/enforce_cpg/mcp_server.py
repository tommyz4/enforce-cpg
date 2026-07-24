"""stdio MCP server exposing the 12 enforce-cpg tools.

The transport layer is a thin shell. All tool behavior lives in ``Dispatcher``,
which is transport-free, returns JSON strings, and never raises: a missing
required argument or any internal error degrades to
``{"results": [], "note": ...}`` so a single bad call can never crash the
server.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

from . import ATTRIBUTION, __version__, query
from .config import load_config
from .index import build_index
from .store import Store


class Dispatcher:
    """Transport-free tool dispatch. Owns the config + store, maps tool name
    to a query function, and returns a JSON string for every call."""

    def __init__(self, cfg_path: Path):
        self.cfg_path = Path(cfg_path)
        self.cfg = load_config(self.cfg_path)
        self.store = Store(self.cfg.db_path)

    def call(self, tool: str, args: dict) -> str:
        args = args or {}
        try:
            if tool == "reindex":
                return json.dumps(build_index(self.cfg, full=args.get("full", False)))
            if tool == "find_symbol":
                return json.dumps(query.find_symbol(self.store, args["name"], args.get("kind")))
            if tool == "find_references":
                return json.dumps(query.find_references(self.store, args["name"], args.get("kind")))
            if tool == "find_callers":
                return json.dumps(query.find_callers(self.store, args["cls"], args["method"],
                                                     args.get("depth", 1)))
            if tool == "resolve_method":
                return json.dumps(query.resolve_method(self.store, args["cls"], args["method"]))
            if tool == "get_inheritance":
                return json.dumps(query.get_inheritance(self.store, args["cls"], args.get("method")))
            if tool == "impact_of_change":
                return json.dumps(query.impact_of_change(self.store, args["cls"], args["member"]))
            if tool == "get_overview":
                return json.dumps(query.get_overview(self.store, file=args.get("file"),
                                                     cls=args.get("cls")))
            if tool == "audit_overrides":
                return json.dumps(query.audit_overrides(self.store))
            if tool == "mod_surface":
                return json.dumps(query.mod_surface(self.store, args["source"]))
            if tool == "doctor":
                from . import doctor
                return json.dumps(doctor.run(self.cfg))
            if tool == "ingest":
                from . import ingest as ingest_mod
                return json.dumps(ingest_mod.ingest(
                    self.cfg_path, args["input"], args["name"], args["kind"],
                    args.get("after")))
            return json.dumps({"results": [], "note": f"unknown tool {tool}"})
        except KeyError as e:
            return json.dumps({"results": [], "note": f"missing arg {e}"})
        except Exception as e:  # noqa: BLE001 — tools never crash the server
            return json.dumps({"results": [], "note": f"error: {e}"})


# Tool name -> (description, JSON input schema). Single auditable source of the
# 12-tool surface; both list_tools and the docs derive from it.
_TOOL_SPECS: dict[str, tuple[str, dict]] = {
    "reindex": (
        "Rebuild the code property graph index. full=true forces a from-scratch rebuild; otherwise only changed files are re-indexed.",
        {
            "type": "object",
            "properties": {
                "full": {"type": "boolean", "description": "Force a full rebuild."},
            },
        },
    ),
    "find_symbol": (
        "Find declarations of a symbol by name (optionally filtered by kind).",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Symbol name."},
                "kind": {"type": "string", "description": "Optional node kind filter."},
            },
            "required": ["name"],
        },
    ),
    "find_references": (
        "Find references to a symbol by name (optionally filtered by kind).",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Symbol name."},
                "kind": {"type": "string", "description": "Optional node kind filter."},
            },
            "required": ["name"],
        },
    ),
    "find_callers": (
        "Find callers of a class method, transitively up to the given depth.",
        {
            "type": "object",
            "properties": {
                "cls": {"type": "string", "description": "Class name."},
                "method": {"type": "string", "description": "Method name."},
                "depth": {"type": "integer", "description": "Caller depth (default 1)."},
            },
            "required": ["cls", "method"],
        },
    ),
    "resolve_method": (
        "Resolve a method call to its override stack across the source layers (core -> mods), in resolution order.",
        {
            "type": "object",
            "properties": {
                "cls": {"type": "string", "description": "Class name."},
                "method": {"type": "string", "description": "Method name."},
            },
            "required": ["cls", "method"],
        },
    ),
    "get_inheritance": (
        "Get the inheritance chain for a class, optionally scoped to a method.",
        {
            "type": "object",
            "properties": {
                "cls": {"type": "string", "description": "Class name."},
                "method": {"type": "string", "description": "Optional method name."},
            },
            "required": ["cls"],
        },
    ),
    "impact_of_change": (
        "Estimate the blast radius of changing a class member.",
        {
            "type": "object",
            "properties": {
                "cls": {"type": "string", "description": "Class name."},
                "member": {"type": "string", "description": "Member (method/field) name."},
            },
            "required": ["cls", "member"],
        },
    ),
    "get_overview": (
        "Get a structural overview of a file or a class.",
        {
            "type": "object",
            "properties": {
                "file": {"type": "string", "description": "Optional file path."},
                "cls": {"type": "string", "description": "Optional class name."},
            },
        },
    ),
    "audit_overrides": (
        "Corpus-wide override audit: every place a modded layer overrides a method WITHOUT super, silently disabling every earlier layer (a common DayZ modding footgun).",
        {"type": "object", "properties": {}},
    ),
    "mod_surface": (
        "List every method a given source (mod) overrides that is also defined by another source — the mod's footprint on the shared class hierarchy.",
        {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "Source/mod name (as configured in enforce-cpg.toml)."},
            },
            "required": ["source"],
        },
    ),
    "doctor": (
        "Setup + index-health report: which sources resolved, per-source parse coverage, whether a vanilla (core) source is present, diagnostics, and unresolved-reference hotspots (what to ingest next).",
        {"type": "object", "properties": {}},
    ),
    "ingest": (
        "Register a source: an already-extracted directory (always works) or a .pbo (de-rapified if a tool is available). Copies it under .enforce-cpg/sources/ and adds the ordered [[sources]] entry.",
        {
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "Path to a .pbo or an extracted source directory."},
                "name": {"type": "string", "description": "Source name to register."},
                "kind": {"type": "string", "enum": ["core", "mod"], "description": "core (vanilla) or mod."},
                "after": {"type": "string", "description": "Optional: insert after this existing source (load order)."},
            },
            "required": ["input", "name", "kind"],
        },
    ),
}


def build_server(cfg_path: Path):
    """Build (but do not serve) a configured MCP ``Server`` exposing the 12 tools.

    Kept separate from ``_run_stdio`` so the wiring can be exercised
    transport-free in tests.
    """
    from mcp import types
    from mcp.server import Server

    disp = Dispatcher(cfg_path)
    server = Server("enforce-cpg", version=__version__, instructions=ATTRIBUTION)

    @server.list_tools()
    async def _list_tools() -> list[types.Tool]:
        return [
            types.Tool(name=name, description=desc, inputSchema=schema)
            for name, (desc, schema) in _TOOL_SPECS.items()
        ]

    @server.call_tool()
    async def _call_tool(name: str, arguments: dict) -> list[types.TextContent]:
        return [types.TextContent(type="text", text=disp.call(name, arguments or {}))]

    return server


async def _serve(cfg_path: Path) -> None:
    from mcp import types  # noqa: F401 — ensures types import path is valid
    from mcp.server.lowlevel import NotificationOptions
    from mcp.server.models import InitializationOptions
    from mcp.server.stdio import stdio_server

    server = build_server(cfg_path)
    async with stdio_server() as (read, write):
        await server.run(
            read,
            write,
            InitializationOptions(
                server_name="enforce-cpg",
                server_version=__version__,
                instructions=ATTRIBUTION,
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


def _run_stdio(disp: "Dispatcher") -> None:
    """Serve the stdio transport. ``disp`` carries the resolved config path."""
    asyncio.run(_serve(disp.cfg_path))


def main() -> int:
    print(ATTRIBUTION, file=sys.stderr)
    cfg_path = Path(os.environ.get("ENFORCE_CPG_CONFIG", "enforce-cpg.toml"))
    disp = Dispatcher(cfg_path)
    _run_stdio(disp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
