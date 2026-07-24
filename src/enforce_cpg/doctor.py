"""Setup + index-health report (issue #8).

``run(cfg)`` returns a structured report the CLI and MCP tool render: which
sources resolved and their live parse coverage, whether a vanilla (core) source
is configured, a diagnostics breakdown, and the unresolved-reference hotspots
that usually mean a source still needs ingesting. Read-only; never raises on a
bad file (parse failures are counted, not propagated).
"""

from collections import Counter
from pathlib import Path

from .config import Config
from .discovery import discover
from .parser import parse
from .store import Store


def _parse_coverage(entries) -> tuple[int, int]:
    ok = err = 0
    for e in entries:
        try:
            if parse(e.path.read_bytes()).root_node.has_error:
                err += 1
            else:
                ok += 1
        except Exception:  # noqa: BLE001 — coverage probe must never crash
            err += 1
    return ok, err


def run(cfg: Config) -> dict:
    report: dict = {"project": cfg.name, "warnings": [], "sources": [], "index": {}}

    if not any(s.kind == "core" for s in cfg.sources):
        report["warnings"].append(
            "No core (vanilla) source configured — inheritance/override chains "
            "will dangle at base classes. Extract the game's scripts.pbo and add "
            'a [[sources]] kind="core" entry (see docs/vanilla-extraction.md).'
        )

    for s in cfg.sources:
        entries = discover([s], cfg.exclude)
        ok, err = _parse_coverage(entries)
        total = ok + err
        report["sources"].append({
            "name": s.name,
            "kind": s.kind,
            "path": str(s.path),
            "resolved": s.path.exists(),
            "load_order": s.load_order,
            "files": total,
            "parse_ok": ok,
            "parse_rate": round(ok / total, 4) if total else None,
        })

    db = Path(cfg.db_path)
    if not db.exists():
        report["index"] = {"indexed": False,
                           "note": "not indexed yet — run `enforce-cpg index --full`"}
        return report

    store = Store(cfg.db_path)
    diags = store.diagnostics()
    raws: Counter = Counter()
    for e in store.edges():
        if e.dst_id is None:
            raw = e.attrs.get("raw")
            if raw:
                raws[raw] += 1
    report["index"] = {
        "indexed": True,
        "nodes": len(store.nodes()),
        "diagnostics": dict(Counter(d["kind"] for d in diags)),
        "diagnostic_files_top": [f for f, _ in Counter(d["file"] for d in diags).most_common(10)],
        "unresolved_top": raws.most_common(10),
    }
    return report


def format_report(report: dict) -> str:
    """Human-readable summary of ``run``'s dict for the CLI."""
    lines = [f"enforce-cpg doctor — project '{report['project']}'", ""]
    for w in report["warnings"]:
        lines.append(f"  ⚠ {w}")
    if report["warnings"]:
        lines.append("")
    lines.append("Sources (load order):")
    for s in report["sources"]:
        rate = "n/a" if s["parse_rate"] is None else f"{s['parse_rate']:.1%}"
        mark = "ok" if s["resolved"] else "MISSING"
        lines.append(f"  [{s['load_order']}] {s['name']} ({s['kind']}) — {mark}, "
                     f"{s['files']} files, parse {rate}")
    idx = report["index"]
    lines.append("")
    if not idx.get("indexed"):
        lines.append(f"Index: {idx['note']}")
    else:
        lines.append(f"Index: {idx['nodes']} nodes; diagnostics {idx['diagnostics']}")
        if idx["unresolved_top"]:
            top = ", ".join(f"{n}×{c}" for n, c in idx["unresolved_top"][:5])
            lines.append(f"  Top unresolved refs (ingest a source that defines these?): {top}")
    return "\n".join(lines)
