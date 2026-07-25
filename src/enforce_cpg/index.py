"""Index orchestrator: discover -> parse -> extract -> stamp load_order -> store.

Never crashes on a single bad file: parse errors and extract exceptions are
recorded as diagnostics and the pass continues. Edges are added in later
tasks; this task stores declaration nodes and (if resolve.py exists yet)
runs resolution over them.
"""

import hashlib

from .config import Config
from .discovery import discover
from .extract import extract_file
from .parser import parse
from .store import Store


def build_index(cfg: Config, *, full: bool = True) -> dict:
    st = Store(cfg.db_path)
    if full:
        st.reset()
    order = {s.name: s.load_order for s in cfg.sources}
    entries = discover(cfg.sources, cfg.exclude)
    n_nodes = 0
    reparsed = 0
    skipped = 0
    # Batch all node/diagnostic/file writes into one commit (issue #2) instead
    # of one fsync per row. delete_file_nodes/add_node/set_file/add_diagnostic
    # all defer inside the transaction and flush once at the end.
    with st.transaction():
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
    return {"files": len(entries), "nodes": n_nodes,
            "diagnostics": len(st.diagnostics()),
            "reparsed": reparsed, "skipped": skipped}
