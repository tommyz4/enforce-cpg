"""Index orchestrator: discover -> parse -> extract -> stamp load_order -> store.

Never crashes on a single bad file: parse errors and extract exceptions are
recorded as diagnostics and the pass continues. Edges are added in later
tasks; this task stores declaration nodes and (if resolve.py exists yet)
runs resolution over them.

## Config wiring (config-ingestion Task 6)

``build_index`` also runs the config pipeline —
``discovery.discover_configs`` -> ``extract.parse_config_entry`` ->
``extract.extract_config`` — over every discovered ``config.cpp``/
``config.bin`` (loose or PBO-embedded), exactly mirroring the Enforce
Script loop above's per-file tolerance: a corrupt PBO (caught by
``discover_configs`` itself, forwarded here as a diagnostic), an
unparseable config document (``PboError``/``OSError``/``DerapError``/
``CfgParseError``, caught per entry around ``parse_config_entry``), or an
extraction failure never aborts the run — it is recorded via
``store.add_diagnostic`` and the loop continues to the next entry, so the
other, good configs still land in the store. This is the same tolerance
contract ``tests/test_extract.py::test_indexing_loop_tolerates_corrupt_
config_among_good_ones`` proved by hand; here it runs on the real path a
user's ``enforce-cpg index`` actually hits.

**Edge remap.** ``extract_config`` returns edges whose ``src_id``/``dst_id``
are *local positions* in its own returned ``nodes`` list, not database ids
(see that function's docstring). Nodes for one config entry are inserted in
order, and ``store.add_node``'s returned id is recorded per position in
``id_map`` *before* any of that entry's edges are written, so every edge
written to the store carries real database ids.

**Ordering vs. ``resolve_all``.** ``resolve.resolve_all`` (run below, right
after the Enforce Script loop) unconditionally calls ``store.clear_edges()``
before rebuilding Script-only edge kinds (``DECLARES``/``EXTENDS``/
``REFERENCES_TYPE``/``CALLS``/``OVERRIDES``/``SUPER_CALL`` over
``class_fragment``/``method_def``/``field``/``enum``/``global_function``
nodes) — it knows nothing about ``cfg_class``/``cfg_property`` nodes and
never re-adds their ``DECLARES``/``INHERITS`` edges. So config nodes+edges
are written in a *second* pass, after ``resolve_all`` has already run and
cleared/rebuilt the Script-edge table — writing them any earlier would have
them silently wiped by that ``clear_edges()`` call. Every config entry is
unconditionally deleted-and-reinserted (not skip-on-unchanged) on every
call, ``full`` or incremental, which sidesteps needing that ordering
constraint to also interact with a content-hash skip path — a known,
accepted inefficiency (see the module's config docstring in ``extract.py``
about the double-read; this adds a re-extract-on-every-run cost in the same
spirit, not fixed here since Task 6 is integration, not optimisation).
"""

import hashlib

from . import pbo as pbo_mod
from .cfgparse import CfgParseError
from .config import Config
from .derap import DerapError
from .discovery import discover, discover_configs
from .extract import extract_config, extract_file, parse_config_entry
from .model import Edge
from .parser import parse
from .store import Store


def _cfg_file_key(entry) -> str:
    """The same ``file`` identity string ``extract_config`` stamps on the
    nodes it returns for this entry (see ``extract.py``'s private
    ``_config_file_str`` — duplicated here in 3 lines rather than imported
    so ``extract.py`` stays untouched). Used to target ``delete_file_nodes``
    at exactly the rows a previous run for this entry produced."""
    if entry.inner_name:
        return f"{entry.pbo_path}!{entry.inner_name}"
    return str(entry.path)


def build_index(cfg: Config, *, full: bool = True) -> dict:
    st = Store(cfg.db_path)
    if full:
        st.reset()
    order = {s.name: s.load_order for s in cfg.sources}
    entries = discover(cfg.sources, cfg.exclude)
    config_entries, config_diagnostics = discover_configs(cfg.sources, cfg.exclude)
    n_nodes = 0
    reparsed = 0
    skipped = 0
    n_configs = 0
    n_config_failures = 0
    # Batch all node/diagnostic/file writes into one commit (issue #2) instead
    # of one fsync per row. delete_file_nodes/add_node/set_file/add_diagnostic
    # all defer inside the transaction and flush once at the end.
    with st.transaction():
        # discover_configs's own scan-time failures (a *.pbo whose entry
        # table couldn't even be opened) -- its dict shape matches
        # add_diagnostic's positional args exactly (see discovery.py).
        for d in config_diagnostics:
            st.add_diagnostic(d["file"], d["kind"], d["detail"])

        # kind="sftp" sources (config-ingestion Task 7's [remote] extra) are
        # never consulted by discover()/discover_configs() above -- neither
        # function looks at Source.kind at all, so a configured sftp source
        # silently contributes 0 files/configs and 0 diagnostics, with no
        # signal that anything was ever expected from it. Record this
        # honestly rather than pretending the source was indexed; doctor.py
        # also warns on this directly from cfg.sources (not from this
        # diagnostic), so the warning still fires even before a first index.
        for s in cfg.sources:
            if s.kind == "sftp":
                st.add_diagnostic(
                    str(s.path), "sftp_source_not_indexed",
                    f"source '{s.name}' has kind=\"sftp\" -- sftp sources are not "
                    "yet consumed by indexing (see README's [remote] extra section)."
                )

        for e in entries:
            try:
                src = e.path.read_bytes()
            except OSError as ex:  # unreadable path must not crash the index
                st.add_diagnostic(str(e.path), "read_error", str(ex))
                continue
            if not full:
                sha1 = hashlib.sha1(src).hexdigest()
                if st.file_sha1(str(e.path)) == sha1:
                    skipped += 1
                    continue
                st.delete_file_nodes(str(e.path))
            tree = parse(src)
            if tree.root_node.has_error:
                st.add_diagnostic(str(e.path), "parse_error", "tree-sitter ERROR node present")
            try:
                nodes = extract_file(src, e)
            except Exception as ex:  # noqa: BLE001 — never crash the index
                st.add_diagnostic(str(e.path), "extract_error", str(ex))
                continue
            for n in nodes:
                n.attrs["load_order"] = order.get(e.source_name, 0)
                st.add_node(n)
                n_nodes += 1
            st.set_file(str(e.path),
                        hashlib.sha1(src).hexdigest(),
                        e.path.stat().st_mtime)
            if not full:
                reparsed += 1
    try:
        from .resolve import resolve_all
        resolve_all(st, cfg)
    except ImportError:
        pass

    # Config documents: written AFTER resolve_all (see module docstring —
    # resolve_all's clear_edges() knows nothing about cfg_class/cfg_property
    # edges and would otherwise wipe them).
    with st.transaction():
        for ce in config_entries:
            file_key = _cfg_file_key(ce)
            st.delete_file_nodes(file_key)
            try:
                ast = parse_config_entry(ce)
            except (pbo_mod.PboError, OSError, DerapError, CfgParseError) as ex:
                # file_key (not str(ce.path)) so a PBO-embedded entry's
                # diagnostic carries its inner name (`pbo!inner`), not just
                # the containing .pbo's path -- doctor's cfg_bin_skipped
                # coverage keys off this suffix (see doctor.py's _config_counts).
                st.add_diagnostic(file_key, "config_parse_error", str(ex))
                n_config_failures += 1
                continue
            try:
                nodes, edges = extract_config(ce, ast)
            except Exception as ex:  # noqa: BLE001 — never crash the index
                st.add_diagnostic(file_key, "config_extract_error", str(ex))
                n_config_failures += 1
                continue
            # extract_config's edges are LOCAL indices into `nodes` (its
            # docstring's "Edge id convention") -- remap position -> real db
            # id as each node is inserted, in order, before any edge write.
            id_map: dict[int, int] = {}
            for i, n in enumerate(nodes):
                n.attrs["load_order"] = order.get(ce.source_name, 0)
                id_map[i] = st.add_node(n)
                n_nodes += 1
            for edge in edges:
                try:
                    src_id = id_map[edge.src_id]
                    dst_id = id_map[edge.dst_id] if edge.dst_id is not None else None
                except KeyError:
                    # A local index outside id_map's range means extract_config
                    # returned an edge that doesn't correspond to any node it
                    # also returned — never trust it enough to write a wrong
                    # (or crashing) edge; record and skip just this edge, not
                    # the whole entry (its nodes are still good).
                    st.add_diagnostic(
                        file_key, "config_edge_error",
                        f"edge {edge.kind} (src={edge.src_id!r}, dst={edge.dst_id!r}) "
                        "references a local node index out of range for this entry's "
                        f"{len(nodes)} extracted node(s) — skipped")
                    continue
                st.add_edge(Edge(src_id, dst_id, edge.kind, edge.attrs))
            n_configs += 1

    return {"files": len(entries), "nodes": n_nodes,
            "diagnostics": len(st.diagnostics()),
            "reparsed": reparsed, "skipped": skipped,
            "configs": n_configs, "config_failures": n_config_failures}
