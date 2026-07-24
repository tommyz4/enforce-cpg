import contextlib
import json
import sqlite3
from pathlib import Path

from .model import Edge, Node, Span

_SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes(
  id INTEGER PRIMARY KEY, kind TEXT, name TEXT, owner TEXT,
  source_name TEXT, file TEXT,
  sl INT, sc INT, el INT, ec INT, attrs TEXT);
CREATE TABLE IF NOT EXISTS edges(
  src_id INT, dst_id INT, kind TEXT, attrs TEXT);
CREATE TABLE IF NOT EXISTS files(
  path TEXT PRIMARY KEY, sha1 TEXT, mtime REAL);
CREATE TABLE IF NOT EXISTS diagnostics(
  file TEXT, kind TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_nodes_name ON nodes(name);
CREATE INDEX IF NOT EXISTS ix_nodes_kind ON nodes(kind);
CREATE INDEX IF NOT EXISTS ix_nodes_owner ON nodes(owner);
CREATE INDEX IF NOT EXISTS ix_edges_src ON edges(src_id);
CREATE INDEX IF NOT EXISTS ix_edges_dst ON edges(dst_id);
CREATE INDEX IF NOT EXISTS ix_edges_kind ON edges(kind);
"""

class Store:
    def __init__(self, path: Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        # Multi-session safety: several MCP server processes point at the same
        # index.db. WAL lets readers keep querying while another session writes
        # (they see the last committed snapshot instead of erroring), and a
        # busy_timeout makes a writer wait for the lock rather than immediately
        # raising "database is locked". Requires a local filesystem (our case).
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript(_SCHEMA)
        self._autocommit = True

    def _maybe_commit(self) -> None:
        """Commit now unless we're inside a ``transaction()`` batch."""
        if self._autocommit:
            self.db.commit()

    @contextlib.contextmanager
    def transaction(self):
        """Batch many writes into a single commit.

        High-frequency writers (``add_node``/``add_edge``/``add_diagnostic``/
        ``set_file``/``delete_file_nodes``) normally commit per call. Inside this
        context they defer, and one commit runs at the end — turning thousands of
        fsyncs into one. Rolls back on error. Safe to nest (inner exit commits the
        accumulated batch; the flag is restored on exit)."""
        prev = self._autocommit
        self._autocommit = False
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        finally:
            self._autocommit = prev

    def reset(self) -> None:
        for t in ("nodes", "edges", "files", "diagnostics"):
            self.db.execute(f"DELETE FROM {t}")
        self.db.commit()

    def clear_edges(self) -> None:
        self.db.execute("DELETE FROM edges")
        self.db.commit()

    def add_node(self, n: Node) -> int:
        cur = self.db.execute(
            "INSERT INTO nodes(kind,name,owner,source_name,file,sl,sc,el,ec,attrs)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (n.kind, n.name, n.owner, n.source_name, n.file,
             n.span.start_line, n.span.start_col, n.span.end_line, n.span.end_col,
             json.dumps(n.attrs)))
        self._maybe_commit()
        return cur.lastrowid

    def add_edge(self, e: Edge) -> None:
        self.db.execute("INSERT INTO edges(src_id,dst_id,kind,attrs) VALUES(?,?,?,?)",
                        (e.src_id, e.dst_id, e.kind, json.dumps(e.attrs)))
        self._maybe_commit()

    def add_diagnostic(self, file: str, kind: str, detail: str) -> None:
        self.db.execute("INSERT INTO diagnostics(file,kind,detail) VALUES(?,?,?)",
                        (file, kind, detail))
        self._maybe_commit()

    def _row_to_node(self, r) -> Node:
        return Node(r["id"], r["kind"], r["name"], r["owner"], r["source_name"],
                    r["file"], Span(r["sl"], r["sc"], r["el"], r["ec"]),
                    json.loads(r["attrs"]))

    def nodes(self, kind=None, name=None, owner=None) -> list[Node]:
        q, args = "SELECT * FROM nodes WHERE 1=1", []
        for col, val in (("kind", kind), ("name", name), ("owner", owner)):
            if val is not None:
                q += f" AND {col}=?"; args.append(val)
        return [self._row_to_node(r) for r in self.db.execute(q, args)]

    def edges(self, kind=None, src_id=None, dst_id=None) -> list[Edge]:
        q, args = "SELECT * FROM edges WHERE 1=1", []
        for col, val in (("kind", kind), ("src_id", src_id), ("dst_id", dst_id)):
            if val is not None:
                q += f" AND {col}=?"; args.append(val)
        return [Edge(r["src_id"], r["dst_id"], r["kind"], json.loads(r["attrs"]))
                for r in self.db.execute(q, args)]

    def set_file(self, path: str, sha1: str, mtime: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO files(path,sha1,mtime) VALUES(?,?,?)",
                        (path, sha1, mtime))
        self._maybe_commit()

    def file_sha1(self, path: str) -> str | None:
        r = self.db.execute("SELECT sha1 FROM files WHERE path=?", (path,)).fetchone()
        return r["sha1"] if r else None

    def delete_file_nodes(self, path: str) -> None:
        ids = [r["id"] for r in self.db.execute("SELECT id FROM nodes WHERE file=?", (path,))]
        self.db.execute("DELETE FROM nodes WHERE file=?", (path,))
        for i in ids:
            self.db.execute("DELETE FROM edges WHERE src_id=? OR dst_id=?", (i, i))
        self._maybe_commit()

    def diagnostics(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM diagnostics")]
