from enforce_cpg.model import Edge, Node, Span
from enforce_cpg.store import Store


def _node(**kw):
    base = {"id": None, "kind": "class", "name": "X", "owner": "", "source_name": "s",
            "file": "f.c", "span": Span(1, 0, 2, 0), "attrs": {}}
    base.update(kw)
    return Node(**base)

def test_roundtrip_nodes_and_edges(tmp_path):
    st = Store(tmp_path / "db.sqlite")
    a = st.add_node(_node(name="Animal"))
    b = st.add_node(_node(kind="method", name="Speak", owner="Animal"))
    st.add_edge(Edge(src_id=a, dst_id=b, kind="DECLARES", attrs={}))
    assert [n.name for n in st.nodes(kind="method")] == ["Speak"]
    assert st.edges(kind="DECLARES")[0].src_id == a
    st.add_edge(Edge(src_id=b, dst_id=None, kind="CALLS", attrs={"raw": "Ghost"}))
    assert st.edges(kind="CALLS")[0].dst_id is None
    assert st.edges(kind="CALLS")[0].attrs["raw"] == "Ghost"

def test_reset_clears(tmp_path):
    st = Store(tmp_path / "db.sqlite")
    st.add_node(_node())
    st.reset()
    assert st.nodes() == []
