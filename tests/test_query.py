from pathlib import Path

from enforce_cpg import query
from enforce_cpg.config import Source, load_config
from enforce_cpg.discovery import discover
from enforce_cpg.extract import extract_file
from enforce_cpg.index import build_index
from enforce_cpg.store import Store

FIX = Path(__file__).parent / "fixtures" / "mini"


def _build_store(tmp_path):
    st = Store(tmp_path / "db.sqlite")
    sources = [
        Source("vanilla", "core", FIX / "vanilla", 0),
        Source("modA", "mod", FIX / "modA", 1),
        Source("modB", "mod", FIX / "modB", 2),
    ]
    for entry in discover(sources):
        src = entry.path.read_bytes()
        for n in extract_file(src, entry):
            n.attrs["load_order"] = {"vanilla": 0, "modA": 1, "modB": 2}[entry.source_name]
            st.add_node(n)
    return st


def test_find_symbol_returns_all_matches_across_sources(tmp_path):
    st = _build_store(tmp_path)
    rows = query.find_symbol(st, "Speak")
    assert len(rows) == 3
    assert {r["source"] for r in rows} == {"vanilla", "modA", "modB"}
    for r in rows:
        assert r["name"] == "Speak"
        assert r["kind"] == "method_def"
        assert r["owner"] == "Animal"


def test_find_symbol_filters_by_kind(tmp_path):
    st = _build_store(tmp_path)
    rows = query.find_symbol(st, "Animal", kind="class_fragment")
    assert len(rows) == 3
    assert all(r["kind"] == "class_fragment" for r in rows)
    assert query.find_symbol(st, "Animal", kind="method_def") == []


def test_find_symbol_no_match_returns_empty_list(tmp_path):
    st = _build_store(tmp_path)
    assert query.find_symbol(st, "NoSuchSymbol") == []


def test_get_overview_by_file(tmp_path):
    st = _build_store(tmp_path)
    vanilla_file = str(FIX / "vanilla" / "3_Game" / "Animal.c")
    rows = query.get_overview(st, file=vanilla_file)
    names = [r["name"] for r in rows]
    assert names == ["Animal", "m_Age", "Speak", "GetAge"]
    lines = [r["line"] for r in rows]
    assert lines == sorted(lines)


def test_get_overview_by_class_spans_sources(tmp_path):
    st = _build_store(tmp_path)
    rows = query.get_overview(st, cls="Animal")
    # class_fragment nodes (owner="") + member nodes owned by "Animal", across
    # all three sources.
    assert sum(1 for r in rows if r["kind"] == "class_fragment") == 3
    assert sum(1 for r in rows if r["name"] == "Speak") == 3


def _cfg(tmp_path, extra=""):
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
{extra}
''')
    return load_config(c)


def test_find_callers_of_speak(tmp_path):
    caller = FIX / "vanilla" / "3_Game" / "Caller.c"
    caller.write_text("class Zoo { void Tour(Animal a) { a.Speak(); } }")
    try:
        cfg = _cfg(tmp_path)
        build_index(cfg, full=True)
        st = Store(cfg.db_path)
        callers = query.find_callers(st, "Animal", "Speak", depth=1)
        assert any(c["caller_method"] == "Tour" for c in callers)
    finally:
        caller.unlink()


def test_find_references_to_speak(tmp_path):
    caller = FIX / "vanilla" / "3_Game" / "Caller.c"
    caller.write_text("class Zoo { void Tour(Animal a) { a.Speak(); } }")
    try:
        cfg = _cfg(tmp_path)
        build_index(cfg, full=True)
        st = Store(cfg.db_path)
        refs = query.find_references(st, "Speak")
        assert refs, "expected at least one reference to Speak"
        for r in refs:
            assert set(r.keys()) == {"file", "line", "via", "from"}
        # the actual call site a.Speak() inside Zoo::Tour must show up as a
        # CALLS reference — this is the behavior find_references exists for.
        call_rows = [r for r in refs if r["via"] == "CALLS"]
        assert any(r["from"] == "Zoo::Tour" for r in call_rows)
        assert all(r["file"].endswith("Caller.c") for r in call_rows)
        # the class's own DECLARES edge to its Speak method also resolves by
        # name, per find_references' documented "any edge whose resolved dst
        # node has that name" behavior.
        declares_rows = [r for r in refs if r["via"] == "DECLARES"]
        assert any(r["from"] == "Animal" for r in declares_rows)
    finally:
        caller.unlink()


def test_inheritance_and_impact(tmp_path):
    dog = FIX / "vanilla" / "3_Game" / "Dog.c"
    dog.write_text("class Dog : Animal { override void Speak() { super.Speak(); } }")
    try:
        cfg = _cfg(tmp_path)
        build_index(cfg, full=True)
        st = Store(cfg.db_path)
        inh = query.get_inheritance(st, "Dog")
        assert "Animal" in inh["ancestors"]
        ov = query.get_inheritance(st, "Animal", method="Speak")
        assert any(o["class"] == "Dog" for o in ov["overrides"])
        imp = query.impact_of_change(st, "Animal", "Speak")
        assert "callers" in imp and "type_refs" in imp
    finally:
        dog.unlink()
