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
path="{FIX/'vanilla'}"
[[sources]]
name="modA"
kind="mod"
path="{FIX/'modA'}"
''')
    return load_config(c)

def test_extends_edge_present_for_subclass(tmp_path):
    # add a subclass fixture inline
    sub = FIX / "modA" / "4_World" / "Dog.c"
    sub.write_text("class Dog : Animal { void Bark() {} }")
    try:
        cfg = _cfg(tmp_path)
        build_index(cfg, full=True)
        st = Store(cfg.db_path)
        dog = next(n for n in st.nodes(kind="class_fragment") if n.name == "Dog")
        extends = [e for e in st.edges(kind="EXTENDS") if e.src_id == dog.id]
        assert extends and extends[0].dst_id is not None
    finally:
        sub.unlink()
