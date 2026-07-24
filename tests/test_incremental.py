from pathlib import Path

from enforce_cpg.config import load_config
from enforce_cpg.index import build_index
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
path="{FIX / 'vanilla'}"
''')
    return load_config(c)


def test_incremental_skips_unchanged(tmp_path):
    cfg = _cfg(tmp_path)
    build_index(cfg, full=True)
    stats = build_index(cfg, full=False)
    assert stats["skipped"] >= 1
    assert stats["reparsed"] == 0


def test_incremental_reparses_changed_file(tmp_path):
    cfg = _cfg(tmp_path)
    build_index(cfg, full=True)

    st = Store(cfg.db_path)
    target = FIX / "vanilla" / "3_Game" / "Animal.c"
    original = target.read_text()
    before_nodes = st.nodes()
    before_ids = {n.id for n in before_nodes if n.file == str(target)}
    assert before_ids, "expected Animal.c to have produced nodes on the full build"

    try:
        target.write_text(original + "\nclass Zebra {};\n")
        stats = build_index(cfg, full=False)
        assert stats["reparsed"] == 1
        assert stats["skipped"] == 0  # single-file fixture: the only file changed

        st2 = Store(cfg.db_path)
        after_nodes = [n for n in st2.nodes() if n.file == str(target)]
        # exactly one extra node (the new Zebra class) — if delete_file_nodes
        # had failed to purge the old rows we'd see the old Animal-file nodes
        # duplicated alongside the new extraction instead of a clean +1.
        assert len(after_nodes) == len(before_ids) + 1
        # new class Zebra must be present (re-extraction worked) exactly once
        zebra_nodes = [n for n in after_nodes if n.name == "Zebra"]
        assert len(zebra_nodes) == 1
        # old declarations (e.g. Animal) still present exactly once, not duplicated
        animal_nodes = [n for n in after_nodes if n.name == "Animal"]
        assert len(animal_nodes) == 1
        # resolve_all reran cleanly and produced edges again (no stale links)
        assert st2.edges()
    finally:
        target.write_text(original)
