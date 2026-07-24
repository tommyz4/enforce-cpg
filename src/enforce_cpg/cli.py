"""enforce-cpg command-line interface: index / find-symbol / overview."""

import argparse
import json
from pathlib import Path

from . import ATTRIBUTION, __version__, query
from .config import load_config
from .index import build_index
from .store import Store


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="enforce-cpg")
    p.add_argument("--version", action="store_true")
    sub = p.add_subparsers(dest="cmd")

    pi = sub.add_parser("index")
    pi.add_argument("--config", default="enforce-cpg.toml")
    pi.add_argument("--full", action="store_true")

    pr = sub.add_parser("reindex")
    pr.add_argument("--config", default="enforce-cpg.toml")
    pr.add_argument("--full", action="store_true")

    pf = sub.add_parser("find-symbol")
    pf.add_argument("name")
    pf.add_argument("--kind")
    pf.add_argument("--config", default="enforce-cpg.toml")

    po = sub.add_parser("overview")
    po.add_argument("--file")
    po.add_argument("--class", dest="cls")
    po.add_argument("--config", default="enforce-cpg.toml")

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
    if args.cmd in ("find-symbol", "overview"):
        cfg = load_config(Path(args.config))
        st = Store(cfg.db_path)
        if args.cmd == "find-symbol":
            print(json.dumps(query.find_symbol(st, args.name, args.kind), indent=2))
        else:
            print(json.dumps(query.get_overview(st, file=args.file, cls=args.cls), indent=2))
        return 0
    p.print_help()
    return 1
