"""Multi-session safety: several MCP server processes share one index.db.

WAL + busy_timeout let readers keep querying while another connection writes,
instead of hitting "database is locked". These tests pin that configuration and
the reader-during-open-write behaviour.
"""

from enforce_cpg.model import Node, Span
from enforce_cpg.store import Store


def _node(name):
    return Node(None, "class_fragment", name, "", "s", "f.c", Span(1, 0, 2, 0), {})


def test_wal_and_busy_timeout_enabled(tmp_path):
    st = Store(tmp_path / "db.sqlite")
    mode = st.db.execute("PRAGMA journal_mode").fetchone()[0]
    timeout = st.db.execute("PRAGMA busy_timeout").fetchone()[0]
    assert mode.lower() == "wal"
    assert timeout == 5000


def test_reader_not_blocked_by_open_write_transaction(tmp_path):
    """A second connection can read while the first holds an open write
    transaction — it sees the last committed snapshot, no lock error."""
    db = tmp_path / "db.sqlite"
    writer = Store(db)
    writer.add_node(_node("A"))  # committed

    reader = Store(db)
    with writer.transaction():
        writer.add_node(_node("B"))  # uncommitted write held open
        # Reader keeps working and sees only the committed snapshot (A), not B.
        names = {n.name for n in reader.nodes()}
        assert names == {"A"}

    # After the writer commits, the reader sees B too.
    assert {n.name for n in reader.nodes()} == {"A", "B"}
