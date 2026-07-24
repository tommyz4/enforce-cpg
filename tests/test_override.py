from pathlib import Path

from enforce_cpg import query
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index
from enforce_cpg.model import Node, Span
from enforce_cpg.resolve import override_stack
from enforce_cpg.store import Store

FIX = Path(__file__).parent / "fixtures" / "mini"


def _cfg(tmp_path):
    db = tmp_path / "db.sqlite"
    c = tmp_path / "c.toml"
    c.write_text(f'''
[project]
name="mini"
db_path="{db}"
[[sources]]
name="vanilla"
kind="core"
path="{FIX/'vanilla'}"
[[sources]]
name="modA"
kind="mod"
path="{FIX/'modA'}"
[[sources]]
name="modB"
kind="mod"
path="{FIX/'modB'}"
''')
    return load_config(c)


def test_override_stack_order_and_cut_chain(tmp_path):
    cfg = _cfg(tmp_path)
    build_index(cfg, full=True)
    st = Store(cfg.db_path)
    res = query.resolve_method(st, "Animal", "Speak")
    order = [(e["source"], e["is_base"]) for e in res["stack"]]
    # vanilla base first, then modA (load 1), then modB (load 2)
    assert order == [("vanilla", True), ("modA", False), ("modB", False)]
    # modB overrides without super -> cut chain reported
    assert any(cc["source"] == "modB" for cc in res["cut_chains"])


def test_method_def_layer_is_stamped(tmp_path):
    """Regression lock for the inert-tiebreak bug: ``method_def`` nodes must
    carry ``layer`` (from their source folder) so the ``override_stack`` sort
    key's third clause is live. Reuses the mini fixture — vanilla=3_Game (3),
    modA/modB=4_World (4). FAILS if ``_method_def`` doesn't stamp ``layer``
    (every entry would report layer 0); PASSES once it does.
    """
    cfg = _cfg(tmp_path)
    build_index(cfg, full=True)
    st = Store(cfg.db_path)
    res = query.resolve_method(st, "Animal", "Speak")
    assert [e["layer"] for e in res["stack"]] == [3, 4, 4]


def _span():
    return Span(1, 0, 1, 0)


def test_override_stack_layer_tiebreak(tmp_path):
    """Two modded defs with the SAME load_order must order by ``layer`` — the
    documented third sort clause. Fails if ``layer`` is not stamped onto
    method_def nodes (inert tiebreak falls through to insertion order).
    """
    st = Store(tmp_path / "db.sqlite")
    # Two modded fragments of the same class, same source (same load_order),
    # in different layer folders. Add the higher layer FIRST so a broken
    # tiebreak (insertion order) would put it ahead and fail the assertion.
    st.add_node(Node(None, "class_fragment", "Widget", "", "modX",
                     "/modX/5_Mission/Widget.c", _span(), {"is_modded": True}))
    st.add_node(Node(None, "class_fragment", "Widget", "", "modX",
                     "/modX/4_World/Widget.c", _span(), {"is_modded": True}))
    st.add_node(Node(None, "method_def", "Tick", "Widget", "modX",
                     "/modX/5_Mission/Widget.c", _span(),
                     {"load_order": 1, "layer": 5, "calls_super": True}))
    st.add_node(Node(None, "method_def", "Tick", "Widget", "modX",
                     "/modX/4_World/Widget.c", _span(),
                     {"load_order": 1, "layer": 4, "calls_super": True}))
    layers = [m.attrs["layer"] for m in override_stack(st, "Widget", "Tick")]
    assert layers == [4, 5]  # lower layer first, via the tiebreak
