"""enforce-cpg CLI: index / find-symbol / overview / audit / mod-surface / doctor / ingest."""

import argparse
import json
import os
from pathlib import Path

from . import ATTRIBUTION, __version__, query
from .config import load_config
from .index import build_index
from .store import Store


def main(argv=None) -> int:
    # Match the MCP server (mcp_server.py): honor ENFORCE_CPG_CONFIG, falling back to the
    # cwd-relative default. Keeps `enforce-cpg reindex` and the MCP pointed at the SAME
    # config instead of silently diverging when run outside the project directory. An
    # explicit `--config` still overrides.
    default_config = os.environ.get("ENFORCE_CPG_CONFIG", "enforce-cpg.toml")
    p = argparse.ArgumentParser(prog="enforce-cpg")
    p.add_argument("--version", action="store_true")
    sub = p.add_subparsers(dest="cmd")

    pi = sub.add_parser("index")
    pi.add_argument("--config", default=default_config)
    pi.add_argument("--full", action="store_true")

    pr = sub.add_parser("reindex")
    pr.add_argument("--config", default=default_config)
    pr.add_argument("--full", action="store_true")

    pf = sub.add_parser("find-symbol")
    pf.add_argument("name")
    pf.add_argument("--kind")
    pf.add_argument("--config", default=default_config)

    po = sub.add_parser("overview")
    po.add_argument("--file")
    po.add_argument("--class", dest="cls")
    po.add_argument("--config", default=default_config)

    pa = sub.add_parser("audit")
    pa.add_argument("--config", default=default_config)

    pm = sub.add_parser("mod-surface")
    pm.add_argument("--source", required=True)
    pm.add_argument("--config", default=default_config)

    pd = sub.add_parser("doctor")
    pd.add_argument("--config", default=default_config)
    pd.add_argument("--json", action="store_true", help="Emit the raw report as JSON.")

    pin = sub.add_parser("ingest")
    pin.add_argument("input", help="A .pbo file or an already-extracted source directory.")
    pin.add_argument("--name", required=True)
    pin.add_argument("--kind", choices=["core", "mod"], required=True)
    pin.add_argument("--after", help="Insert after this existing source (load order).")
    pin.add_argument("--config", default=default_config)

    args = p.parse_args(argv)
    if args.version:
        print(f"enforce-cpg {__version__}\n{ATTRIBUTION}")
        return 0
    if args.cmd == "index":
        cfg = load_config(Path(args.config))
        print(ATTRIBUTION)
        print(json.dumps(build_index(cfg, full=args.full)))
        return 0
    if args.cmd == "reindex":
        cfg = load_config(Path(args.config))
        print(ATTRIBUTION)
        print(json.dumps(build_index(cfg, full=args.full)))
        return 0
    if args.cmd == "doctor":
        from . import doctor
        cfg = load_config(Path(args.config))
        report = doctor.run(cfg)
        print(json.dumps(report, indent=2) if args.json else doctor.format_report(report))
        return 0
    if args.cmd == "ingest":
        from . import ingest as ingest_mod
        res = ingest_mod.ingest(args.config, args.input, args.name, args.kind, args.after)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd in ("find-symbol", "overview", "audit", "mod-surface"):
        cfg = load_config(Path(args.config))
        st = Store(cfg.db_path)
        if args.cmd == "find-symbol":
            result = query.find_symbol(st, args.name, args.kind)
        elif args.cmd == "overview":
            result = query.get_overview(st, file=args.file, cls=args.cls)
        elif args.cmd == "audit":
            result = query.audit_overrides(st)
        else:
            result = query.mod_surface(st, args.source)
        print(json.dumps(result, indent=2))
        return 0
    p.print_help()
    return 1
