"""Config-ingestion Task 6: build_index wiring for config.cpp/config.bin.

Covers the two gaps a real ``enforce-cpg index`` run would otherwise hit
silently: (1) the local-index -> real-db-id edge remap extract_config's
docstring promises, proven against a store that already holds other nodes
so a remap bug can't hide behind coincidentally-matching ids; (2) the
actual index entry point (``build_index``, exactly what ``enforce-cpg
index``/``reindex`` call) tolerating a corrupt PBO and a corrupt
config.bin among good configs -- Task 4 proved this in a hand-rolled loop
(``tests/test_extract.py``), this proves it on the real path.
"""

import struct
from pathlib import Path

from enforce_cpg.config import Config, Source
from enforce_cpg.index import build_index
from enforce_cpg.query import audit_configs, resolve_config
from enforce_cpg.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def _pbo_entry(name: bytes, packing: int, orig: int, dsize: int) -> bytes:
    return name + b"\x00" + struct.pack("<5I", packing, orig, 0, 0, dsize)


def _make_pbo(files: list[tuple[bytes, bytes]]) -> bytes:
    header = _pbo_entry(b"", 0x56657273, 0, 0)
    header += b"\x00"
    for name, data in files:
        header += _pbo_entry(name, 0, len(data), len(data))
    header += _pbo_entry(b"", 0, 0, 0)
    return header + b"".join(d for _, d in files)


def _cfg(tmp_path, sources: list[Source]) -> Config:
    return Config(name="t", db_path=tmp_path / "db.sqlite", sources=sources)


def test_build_index_writes_config_nodes_and_resolved_edges(tmp_path):
    """Basic wiring: discover_configs + extract_config land in the store,
    and their DECLARES/INHERITS edges resolve to real (non-None-except-
    for-INHERITS) database ids reachable via store.edges()."""
    src = tmp_path / "modC"
    src.mkdir()
    (src / "config.cpp").write_text(
        'class CfgVehicles { class Car : Base { scope[] = {"x"}; }; };'
    )
    cfg = _cfg(tmp_path, [Source("modC", "mod", src, 0)])
    stats = build_index(cfg, full=True)
    assert stats["configs"] == 1
    assert stats["config_failures"] == 0

    st = Store(cfg.db_path)
    car = next(n for n in st.nodes(kind="cfg_class") if n.name == "CfgVehicles.Car")
    prop = next(n for n in st.nodes(kind="cfg_property")
                if n.owner == "CfgVehicles.Car" and n.name == "scope")
    assert car.id is not None and prop.id is not None

    declares = [e for e in st.edges(kind="DECLARES") if e.src_id == car.id]
    assert any(e.dst_id == prop.id for e in declares)

    inherits = [e for e in st.edges(kind="INHERITS") if e.src_id == car.id]
    assert len(inherits) == 1
    assert inherits[0].dst_id is None  # Base isn't declared anywhere -- unresolved on disk
    assert inherits[0].attrs == {"raw": "Base"}


def test_build_index_remaps_local_edge_indices_to_real_db_ids(tmp_path):
    """Regression for the exact bug the remap contract exists to prevent:
    a script source is indexed FIRST so class_fragment/method_def nodes
    already occupy the low autoincrement ids (1, 2, ...) before any config
    node exists. If extract_config's local list-index edge ids were ever
    written to the store unremapped, this DECLARES edge would silently
    point at an unrelated early script node (id collision) instead of the
    real cfg_property -- or, once ids diverge further, at nothing at all."""
    src = tmp_path / "modD"
    src.mkdir()
    (src / "Dummy.c").write_text("class Dummy { void Foo() {} void Bar() {} }")
    (src / "config.cpp").write_text(
        'class CfgVehicles { class Car { scope = 2; }; };'
    )
    cfg = _cfg(tmp_path, [Source("modD", "mod", src, 0)])
    build_index(cfg, full=True)

    st = Store(cfg.db_path)
    script_ids = {n.id for n in st.nodes() if n.kind in ("class_fragment", "method_def")}
    assert script_ids, "fixture must actually produce script nodes with low ids first"

    car = next(n for n in st.nodes(kind="cfg_class") if n.name == "CfgVehicles.Car")
    prop = next(n for n in st.nodes(kind="cfg_property") if n.owner == "CfgVehicles.Car")
    # The config nodes' own ids must not collide with the script nodes' ids
    # (autoincrement guarantees this) -- and the DECLARES edge must point at
    # the real prop id, never at a coincidentally-numbered script node.
    assert car.id not in script_ids and prop.id not in script_ids
    declares = [e for e in st.edges(kind="DECLARES") if e.src_id == car.id]
    assert declares and declares[0].dst_id == prop.id
    assert declares[0].dst_id not in script_ids


def test_build_index_tolerates_corrupt_pbo_and_corrupt_config_bin(tmp_path):
    """The real end-to-end proof: run the actual index entry point
    (build_index, what `enforce-cpg index`/`reindex` call) over a
    directory holding one corrupt PBO and one corrupt config.bin among
    good configs. The run must complete, the good configs must be
    indexed, and both failures must be recorded in diagnostics."""
    root = tmp_path / "mixed"
    root.mkdir()

    good1 = root / "good1"
    good1.mkdir()
    (good1 / "config.cpp").write_text('class A { v = 1; };')

    good2 = root / "good2"
    good2.mkdir()
    (good2 / "good.pbo").write_bytes(
        _make_pbo([(b"config.cpp", b'class B { v = 2; };')])
    )

    bad_bin_dir = root / "bad_bin"
    bad_bin_dir.mkdir()
    bad_bin = bytearray((FIXTURES / "sample.bin").read_bytes())
    bad_bin[4] = 0xFE  # corrupt the rapified version field -> DerapError
    (bad_bin_dir / "config.bin").write_bytes(bytes(bad_bin))

    (root / "bad.pbo").write_bytes(b"not a real pbo header at all, way too short")

    cfg = _cfg(tmp_path, [Source("mixed", "mod", root, 0)])
    stats = build_index(cfg, full=True)  # must not raise

    assert stats["configs"] == 2          # good1 + good2 (inside good.pbo)
    assert stats["config_failures"] == 1  # bad_bin/config.bin

    st = Store(cfg.db_path)
    names = {n.attrs["name"] for n in st.nodes(kind="cfg_class")}
    assert names == {"A", "B"}

    diags = st.diagnostics()
    assert any(d["file"].endswith("bad.pbo") and d["kind"] == "pbo_error" for d in diags)
    assert any("bad_bin" in d["file"] and d["kind"] == "config_parse_error" for d in diags)


def test_build_index_config_from_pbo_reachable_via_resolve_and_audit(tmp_path):
    """The full pipeline through the real query layer: two mod sources'
    PBO-embedded configs, folded through resolve_config/audit_configs
    exactly as an MCP client would see them after `enforce-cpg index`."""
    modA = tmp_path / "modA"
    modA.mkdir()
    (modA / "a.pbo").write_bytes(
        _make_pbo([(b"config.cpp", b'class Plot { attachments[] = {"x"}; };')])
    )
    modB = tmp_path / "modB"
    modB.mkdir()
    (modB / "b.pbo").write_bytes(
        _make_pbo([(b"config.cpp", b'class Plot { attachments[] = {"y"}; };')])
    )
    cfg = _cfg(tmp_path, [Source("modA", "mod", modA, 0), Source("modB", "mod", modB, 1)])
    build_index(cfg, full=True)

    st = Store(cfg.db_path)
    r = resolve_config(st, "Plot", "attachments")
    assert r["value"] == ["y"]  # modB (load_order 1) wins, "=" replaces

    findings = audit_configs(st)
    hit = next(f for f in findings if f["class"] == "Plot" and f["property"] == "attachments")
    assert hit["source"] == "modB"
    assert hit["discards_append"] is False
    assert hit["value_changed"] is True


def test_build_index_incremental_reprocesses_configs_without_duplicating(tmp_path):
    """Config entries are always deleted-and-reinserted (see index.py's
    module docstring) rather than skip-on-unchanged -- an incremental
    build_index call must still leave exactly one copy of each config
    node, not accumulate duplicates."""
    src = tmp_path / "modE"
    src.mkdir()
    (src / "config.cpp").write_text('class A { v = 1; };')
    cfg = _cfg(tmp_path, [Source("modE", "mod", src, 0)])
    build_index(cfg, full=True)
    build_index(cfg, full=False)

    st = Store(cfg.db_path)
    a_nodes = [n for n in st.nodes(kind="cfg_class") if n.attrs["name"] == "A"]
    assert len(a_nodes) == 1


# --- final review round (2026-07-26): F5, kind="sftp" honesty --------------


def test_build_index_records_diagnostic_for_unwired_sftp_source(tmp_path):
    """discover()/discover_configs() never consult Source.kind at all -- an
    sftp source silently yields 0 files/configs with no signal. build_index
    must at least record that this source was never actually consulted, so
    the diagnostics table (and hence doctor's report) isn't simply silent
    about it."""
    cfg = _cfg(tmp_path, [Source("live-server", "sftp", tmp_path / "nowhere", 0)])
    stats = build_index(cfg, full=True)  # must not raise despite no local path existing
    assert stats["files"] == 0
    assert stats["configs"] == 0

    st = Store(cfg.db_path)
    diags = st.diagnostics()
    assert any(d["kind"] == "sftp_source_not_indexed" and "live-server" in d["detail"]
               for d in diags)


# --- code-review round 2 (2026-07-26): defensive edge-remap guard ----------


def test_build_index_guards_malformed_local_edge_index(tmp_path, monkeypatch):
    """extract_config's contract promises every returned edge's src_id/
    dst_id is a valid local index into its own returned nodes list -- but
    index.py must not simply trust that blindly. Before this guard, a
    KeyError on ``id_map[edge.dst_id]`` would propagate out of the whole
    config loop (not just skip one bad edge), rolling back the entire
    st.transaction() and breaching this module's documented "never
    crashes on bad input" posture. Simulate a buggy extract_config
    returning out-of-range edges alongside good nodes and one good edge:
    build_index must not raise, the nodes must still land, the good edge
    must still land, and each bad edge must be recorded as a diagnostic
    instead of silently dropped or fatal."""
    import enforce_cpg.index as index_mod
    from enforce_cpg.model import Edge, Node, Span

    src = tmp_path / "modZ"
    src.mkdir()
    (src / "config.cpp").write_text("class A { v = 1; };")

    def _fake_extract_config(entry, ast):
        n0 = Node(id=None, kind="cfg_class", name="A", owner="", source_name=entry.source_name,
                   file="fake", span=Span(1, 0, 1, 0), attrs={"load_order": 0})
        n1 = Node(id=None, kind="cfg_property", name="v", owner="A", source_name=entry.source_name,
                   file="fake", span=Span(1, 0, 1, 0), attrs={"load_order": 0})
        nodes = [n0, n1]
        edges = [
            Edge(0, 1, "DECLARES", {}),   # valid
            Edge(0, 99, "DECLARES", {}),  # out-of-range dst -- must not crash
            Edge(99, 1, "DECLARES", {}),  # out-of-range src -- must not crash
        ]
        return nodes, edges

    monkeypatch.setattr(index_mod, "extract_config", _fake_extract_config)

    cfg = _cfg(tmp_path, [Source("modZ", "mod", src, 0)])
    stats = build_index(cfg, full=True)  # must not raise
    assert stats["configs"] == 1

    st = Store(cfg.db_path)
    cfg_class = next(n for n in st.nodes(kind="cfg_class") if n.name == "A")
    cfg_prop = next(n for n in st.nodes(kind="cfg_property") if n.name == "v")

    declares = [e for e in st.edges(kind="DECLARES")
                if e.src_id == cfg_class.id or e.dst_id == cfg_class.id
                or e.src_id == cfg_prop.id or e.dst_id == cfg_prop.id]
    assert len(declares) == 1  # only the one valid edge landed
    assert declares[0].src_id == cfg_class.id and declares[0].dst_id == cfg_prop.id

    bad_edge_diags = [d for d in st.diagnostics() if d["kind"] == "config_edge_error"]
    assert len(bad_edge_diags) == 2
