"""Setup + index-health report (issue #8).

``run(cfg)`` returns a structured report the CLI and MCP tool render: which
sources resolved and their live parse coverage, whether a vanilla (core) source
is configured, a diagnostics breakdown, and the unresolved-reference hotspots
that usually mean a source still needs ingesting. Read-only; never raises on a
bad file (parse failures are counted, not propagated).

## Config coverage (config-ingestion Task 6)

Per-source ``cfg_cpp``/``cfg_bin``/``cfg_parse_ok``/``cfg_bin_skipped``/
``pbos_opened``/``pbos_failed``/``cfg_parse_rate`` are added once the project
is indexed. Unlike the Script-side ``files``/``parse_ok``/``parse_rate``
above (a deliberate *live* re-scan+re-parse, unaffected by whatever the last
index run did), the config counters are read **only** from the store's
actual last ``build_index`` run — ``cfg_class`` node counts and the
``diagnostics`` table — never from a fresh ``discover_configs``/
``parse_config_entry`` walk of the filesystem. A parallel walk here could
disagree with what was actually indexed (a file that fails to parse looks
identical to one that hasn't been scanned yet, from a filesystem-only pass);
reading the real run's own record of what happened is the only way these
counters can't lie about what a caller would actually get back from
``resolve_config``/``audit_configs``.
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


def _diag_source(file_field: str, sources) -> str | None:
    """Which configured source a diagnostics-table ``file`` value belongs
    to, by path containment (the diagnostics table has no source_name
    column). ``file_field`` may carry a ``pbo_path!inner_name`` suffix —
    only the path portion before ``!`` is meaningful for this. Picks the
    longest (most specific) matching source root, for the unlikely case of
    nested source roots."""
    base = Path(file_field.split("!", 1)[0])
    best = None
    for s in sources:
        try:
            base.relative_to(s.path)
        except ValueError:
            continue
        if best is None or len(str(s.path)) > len(str(best.path)):
            best = s
    return best.name if best else None


def _config_counts(sources, store) -> dict[str, dict]:
    """Per-source config coverage, derived entirely from what the store's
    last ``build_index`` run actually recorded (see module docstring).

    Both failure tallies below key on the **distinct failing file path**
    (a ``set``), not a per-diagnostic-row count. ``build_index`` only clears
    the diagnostics table on a ``full=True`` rebuild (``store.reset()``);
    an incremental (``full=False``) reindex — the MCP ``reindex`` tool's
    default — re-runs config discovery/parsing every time without clearing
    prior diagnostics, so the *same* still-broken file accumulates a fresh
    diagnostic row on every call. Counting rows would make
    ``cfg_bin_skipped``/``pbos_failed`` (and the ``cfg_parse_rate`` derived
    from them) grow without bound for an unchanged corpus; counting
    distinct paths reports the true, stable "how many files are broken"
    regardless of how many times doctor's last reindex happened to run.
    """
    files_by_source: dict[str, set[str]] = {}
    pbos_opened_by_source: dict[str, set[str]] = {}
    for n in store.nodes(kind="cfg_class"):
        files_by_source.setdefault(n.source_name, set()).add(n.file)
        base, sep, _inner = n.file.partition("!")
        if sep:
            pbos_opened_by_source.setdefault(n.source_name, set()).add(base)

    bin_skipped_files: dict[str, set[str]] = {}
    pbo_failed_files: dict[str, set[str]] = {}
    for d in store.diagnostics():
        src_name = _diag_source(d["file"], sources)
        if src_name is None:
            continue
        base = d["file"].split("!", 1)[0]
        # The `.bin` suffix test must run on the POST-`!` portion (the inner
        # entry name for a PBO-embedded config, e.g. "config.bin") -- the
        # pre-`!` portion is the *container* .pbo's path, which never ends
        # in ".bin". Mirrors the node-side cfg_bin count above
        # (`f.split("!")[-1]`); getting this wrong makes a PBO-embedded
        # unsupported-version config.bin invisible to doctor entirely (the
        # identical loose-file case still worked, since there's no "!" to
        # split on there).
        inner = d["file"].split("!", 1)[-1]
        if d["kind"] == "config_parse_error" and inner.lower().endswith(".bin"):
            bin_skipped_files.setdefault(src_name, set()).add(d["file"])
        if d["kind"] == "pbo_error":
            pbo_failed_files.setdefault(src_name, set()).add(base)

    out = {}
    for s in sources:
        files = files_by_source.get(s.name, set())
        cfg_cpp = sum(1 for f in files if f.split("!")[-1].lower().endswith(".cpp"))
        cfg_bin = sum(1 for f in files if f.split("!")[-1].lower().endswith(".bin"))
        cfg_parse_ok = cfg_cpp + cfg_bin
        skipped = sorted(bin_skipped_files.get(s.name, set()))
        failed_pbos = pbo_failed_files.get(s.name, set())
        total_attempts = cfg_parse_ok + len(skipped)
        out[s.name] = {
            "cfg_cpp": cfg_cpp,
            "cfg_bin": cfg_bin,
            "cfg_parse_ok": cfg_parse_ok,
            "cfg_bin_skipped": len(skipped),
            "cfg_bin_skipped_files": skipped,
            "pbos_opened": len(pbos_opened_by_source.get(s.name, set())),
            "pbos_failed": len(failed_pbos),
            "cfg_parse_rate": round(cfg_parse_ok / total_attempts, 4) if total_attempts else None,
        }
    return out


def run(cfg: Config) -> dict:
    report: dict = {"project": cfg.name, "warnings": [], "sources": [], "index": {}}

    if not any(s.kind == "core" for s in cfg.sources):
        report["warnings"].append(
            "No core (vanilla) source configured — inheritance/override chains "
            "will dangle at base classes. Extract the game's scripts.pbo and add "
            'a [[sources]] kind="core" entry (see docs/vanilla-extraction.md).'
        )

    # kind="sftp" sources (the optional [remote] extra) are not consulted by
    # discovery at all yet -- checked directly from cfg here (not from a
    # diagnostic) so the warning fires even before the project has ever been
    # indexed, exactly like the no-core warning above.
    for s in cfg.sources:
        if s.kind == "sftp":
            report["warnings"].append(
                f"Source '{s.name}': kind=\"sftp\" is not yet consumed by indexing — "
                "it will contribute 0 files and 0 configs until sftp sources are "
                "wired into discovery (see README's [remote] extra section)."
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
    all_nodes = store.nodes()
    diags = store.diagnostics()
    raws: Counter = Counter()
    for e in store.edges():
        if e.dst_id is None:
            raw = e.attrs.get("raw")
            if raw:
                raws[raw] += 1
    report["index"] = {
        "indexed": True,
        "nodes": len(all_nodes),
        "diagnostics": dict(Counter(d["kind"] for d in diags)),
        "diagnostic_files_top": [f for f, _ in Counter(d["file"] for d in diags).most_common(10)],
        "unresolved_top": raws.most_common(10),
    }

    # Sources that have actually produced at least one node (script or
    # config) in the store -- i.e. build_index has actually run for them at
    # least once. A source can be freshly added to enforce-cpg.toml and
    # doctor run before the next reindex; its live filesystem scan above
    # (`files`) would then find real script files while the store has
    # nothing at all for it yet. That's "not indexed yet", not "indexed with
    # 0 configs" -- the warning below must not conflate the two.
    indexed_source_names = {n.source_name for n in all_nodes}

    # Config coverage + warnings (config-ingestion Task 6) -- entirely from
    # the store's real last build_index run, see module docstring.
    cfg_counts = _config_counts(cfg.sources, store)
    for s_dict in report["sources"]:
        s_dict.update(cfg_counts.get(s_dict["name"], {}))

        if (s_dict["files"] > 0 and s_dict["cfg_parse_ok"] == 0
                and s_dict["name"] in indexed_source_names):
            report["warnings"].append(
                f"Source '{s_dict['name']}' has {s_dict['files']} script file(s) but 0 "
                "configs indexed — if this source ships a config.cpp/config.bin, "
                "confirm it's discoverable (not excluded, not inside an unopenable PBO)."
            )
        skipped_files = s_dict.get("cfg_bin_skipped_files") or []
        if skipped_files:
            names = ", ".join(skipped_files)
            report["warnings"].append(
                f"Source '{s_dict['name']}': {len(skipped_files)} config.bin file(s) "
                f"skipped (unrapifiable/unsupported rapified version): {names}."
            )
        if s_dict.get("pbos_failed", 0) > 0:
            report["warnings"].append(
                f"Source '{s_dict['name']}': {s_dict['pbos_failed']} PBO(s) could not be "
                f"opened ({s_dict['pbos_opened']} opened successfully) — the source may be "
                "corrupt or not a real PBO."
            )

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
        line = (f"  [{s['load_order']}] {s['name']} ({s['kind']}) — {mark}, "
                f"{s['files']} files, parse {rate}")
        if "cfg_parse_ok" in s:
            cfg_rate = "n/a" if s["cfg_parse_rate"] is None else f"{s['cfg_parse_rate']:.1%}"
            line += (f"; configs {s['cfg_parse_ok']} ok ({s['cfg_cpp']} cpp, {s['cfg_bin']} bin)"
                     f", {s['cfg_bin_skipped']} skipped, parse {cfg_rate}")
        lines.append(line)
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
