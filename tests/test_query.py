from pathlib import Path

from enforce_cpg import query
from enforce_cpg.config import Source
from enforce_cpg.discovery import discover
from enforce_cpg.extract import extract_file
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
