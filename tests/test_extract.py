from pathlib import Path

from enforce_cpg import cfgparse, derap
from enforce_cpg.cfgparse import CfgParseError
from enforce_cpg.config import Source
from enforce_cpg.discovery import discover, discover_configs
from enforce_cpg.extract import extract_config, extract_file, parse_config_entry

FIX = Path(__file__).parent / "fixtures" / "mini"

def _entry(name):
    src = Source(name, "mod", FIX / name, 0)
    return {e.path.name: e for e in discover([src])}

def test_extracts_base_class_and_methods():
    e = _entry("vanilla")["Animal.c"]
    nodes = extract_file(e.path.read_bytes(), e)
    frags = [n for n in nodes if n.kind == "class_fragment"]
    methods = [n for n in nodes if n.kind == "method_def"]
    fields = [n for n in nodes if n.kind == "field"]
    assert [f.name for f in frags] == ["Animal"]
    assert frags[0].attrs["is_modded"] is False
    assert {m.name for m in methods} == {"Speak", "GetAge"}
    assert {f.name for f in fields} == {"m_Age"}

def test_extracts_modded_and_super_flag():
    ea = _entry("modA")["Animal.c"]
    nodes = extract_file(ea.path.read_bytes(), ea)
    frag = next(n for n in nodes if n.kind == "class_fragment")
    speak = next(n for n in nodes if n.kind == "method_def" and n.name == "Speak")
    assert frag.attrs["is_modded"] is True
    assert "override" in speak.attrs["modifiers"]
    assert speak.attrs["calls_super"] is True

def test_modded_without_super_flagged():
    eb = _entry("modB")["Animal.c"]
    nodes = extract_file(eb.path.read_bytes(), eb)
    speak = next(n for n in nodes if n.kind == "method_def" and n.name == "Speak")
    assert speak.attrs["calls_super"] is False
    assert any(n.kind == "enum" and n.name == "Mood" for n in nodes)


class _FakeEntry:
    def __init__(self, src_name="s", layer=0, path="mem.c"):
        self.source_name = src_name
        self.layer = layer
        self.path = path


def test_method_signature_includes_params():
    src = b"class C { int Compute(int a, string b) { return a; } }"
    nodes = extract_file(src, _FakeEntry())
    m = next(n for n in nodes if n.kind == "method_def" and n.name == "Compute")
    assert m.attrs["signature"] != ""
    assert "int a" in m.attrs["signature"]
    assert "string b" in m.attrs["signature"]


def test_typedef_emits_single_node():
    src = b"typedef int MyInt;"
    nodes = extract_file(src, _FakeEntry())
    typedefs = [n for n in nodes if n.kind == "typedef"]
    assert len(typedefs) == 1
    assert typedefs[0].name == "MyInt"
    # No spurious empty-named typedef from the anon `typedef` keyword token.
    assert all(n.name for n in typedefs)


# --- extract_config (config-ingestion Task 4) -------------------------------


class _FakeConfigEntry:
    def __init__(self, source_name="Mod", path="config.cpp", pbo_path=None, inner_name=None):
        self.source_name = source_name
        self.path = Path(path)
        self.pbo_path = pbo_path
        self.inner_name = inner_name


def test_extract_config_qualifies_nested_classes():
    ast = cfgparse.parse_text(
        'class CfgVehicles { class Car : Base { scope = 2; attachments[] = {"x"}; }; };'
    )
    nodes, _edges = extract_config(_FakeConfigEntry(), ast)
    classes = {n.name: n for n in nodes if n.kind == "cfg_class"}
    assert set(classes) == {"CfgVehicles", "CfgVehicles.Car"}
    assert classes["CfgVehicles"].owner == ""
    assert classes["CfgVehicles.Car"].owner == "CfgVehicles"
    assert classes["CfgVehicles.Car"].attrs["name"] == "Car"  # unqualified in attrs
    assert classes["CfgVehicles.Car"].attrs["parent"] == "Base"  # parent never qualified


def test_extract_config_properties_preserve_op_and_value():
    ast = cfgparse.parse_text(
        'class A { attachments[] = {"x","y"}; };'
        'class B { attachments[] += {"z"}; };'
    )
    nodes, _ = extract_config(_FakeConfigEntry(), ast)
    props = {(n.owner, n.name): n for n in nodes if n.kind == "cfg_property"}
    assert props[("A", "attachments")].attrs["op"] == "="
    assert props[("A", "attachments")].attrs["value"] == ["x", "y"]
    assert props[("B", "attachments")].attrs["op"] == "+="
    assert props[("B", "attachments")].attrs["value"] == ["z"]
    assert props[("A", "attachments")].attrs["owner_class"] == "A"


def test_extract_config_inherits_edge_always_raw_even_when_parent_in_same_document():
    """Config's parent lookup follows the lexical enclosing-scope chain, not
    a flat same-document name match -- a same-document match previously
    used here was wrong in a way that mattered (see the next test). So even
    when the parent IS declared in this exact document, extract_config must
    still leave the edge unresolved (dst_id=None, raw name in attrs) and
    let Task 5's cross-source fold be the sole authority."""
    ast = cfgparse.parse_text("class Base; class Car : Base { scope = 2; };")
    nodes, edges = extract_config(_FakeConfigEntry(), ast)
    by_name = {n.name: i for i, n in enumerate(nodes) if n.kind == "cfg_class"}

    inherits = [e for e in edges if e.kind == "INHERITS"]
    assert len(inherits) == 1
    assert inherits[0].src_id == by_name["Car"]
    assert inherits[0].dst_id is None
    assert inherits[0].attrs == {"raw": "Base"}

    prop_id = next(i for i, n in enumerate(nodes) if n.kind == "cfg_property" and n.name == "scope")
    declares = [e for e in edges if e.kind == "DECLARES"]
    assert (by_name["Car"], prop_id) in {(e.src_id, e.dst_id) for e in declares}


def test_extract_config_inherits_never_resolves_across_unrelated_namespaces():
    """Regression for the scope-blind heuristic bug: a flat same-document
    {simple_name: id} map (first-occurrence-wins) resolved
    CfgWeapons.Gun's parent "Base" to the unrelated CfgVehicles.Base just
    because it appeared first in the document -- on real vanilla content
    this produced 152 confidently-wrong edges. There must be no locally
    resolved edge at all: every INHERITS edge is raw, regardless of how
    many same-named classes exist elsewhere in the document."""
    ast = cfgparse.parse_text(
        "class CfgVehicles { class Base { a = 1; }; };"
        "class CfgWeapons { class Gun : Base { b = 2; }; };"
    )
    nodes, edges = extract_config(_FakeConfigEntry(), ast)
    by_name = {n.name: i for i, n in enumerate(nodes) if n.kind == "cfg_class"}
    gun_id = by_name["CfgWeapons.Gun"]
    vehicles_base_id = by_name["CfgVehicles.Base"]

    inherits = [e for e in edges if e.kind == "INHERITS" and e.src_id == gun_id]
    assert len(inherits) == 1
    assert inherits[0].dst_id is None  # never CfgVehicles.Base's id
    assert inherits[0].dst_id != vehicles_base_id
    assert inherits[0].attrs == {"raw": "Base"}


def test_extract_config_unresolved_parent_gets_raw_edge():
    # SomeVanillaBase is not declared anywhere in this document (the common
    # case: a mod overrides a class whose real parent lives in vanilla).
    ast = cfgparse.parse_text("class Car : SomeVanillaBase { scope = 2; };")
    _nodes, edges = extract_config(_FakeConfigEntry(), ast)
    inherits = [e for e in edges if e.kind == "INHERITS"]
    assert len(inherits) == 1
    assert inherits[0].dst_id is None
    assert inherits[0].attrs == {"raw": "SomeVanillaBase"}


def test_extract_config_nested_class_declares_edge_to_parent():
    ast = cfgparse.parse_text("class CfgVehicles { class Car { scope = 2; }; };")
    nodes, edges = extract_config(_FakeConfigEntry(), ast)
    by_name = {n.name: i for i, n in enumerate(nodes) if n.kind == "cfg_class"}
    declares = [e for e in edges if e.kind == "DECLARES"]
    assert (by_name["CfgVehicles"], by_name["CfgVehicles.Car"]) in {
        (e.src_id, e.dst_id) for e in declares
    }


def test_extract_config_records_is_extern_and_is_delete_faithfully():
    ast = cfgparse.parse_text(
        "class CfgVehicles { class Base; class Gone; delete Gone; };"
    )
    nodes, _ = extract_config(_FakeConfigEntry(), ast)
    base = next(n for n in nodes if n.kind == "cfg_class" and n.attrs["name"] == "Base")
    assert base.attrs["is_extern"] is True
    assert base.attrs["is_delete"] is False

    gone_nodes = [n for n in nodes if n.kind == "cfg_class" and n.attrs["name"] == "Gone"]
    assert len(gone_nodes) == 2  # the forward decl AND the delete marker
    flags = {(n.attrs["is_extern"], n.attrs["is_delete"]) for n in gone_nodes}
    assert flags == {(True, False), (False, True)}


def test_extract_config_file_string_distinguishes_pbo_entries():
    ast = cfgparse.parse_text("class A {};")
    entry = _FakeConfigEntry(pbo_path=Path("mod.pbo"), inner_name="cfg\\config.cpp")
    nodes, _ = extract_config(entry, ast)
    assert nodes[0].file == "mod.pbo!cfg\\config.cpp"

    loose_entry = _FakeConfigEntry(path="somewhere/config.cpp")
    nodes2, _ = extract_config(loose_entry, ast)
    assert nodes2[0].file == str(Path("somewhere/config.cpp"))


def test_extract_config_edge_ids_are_local_indices_into_nodes():
    """Edge.src_id/dst_id are positions in the returned `nodes` list (no
    database ids exist yet at extraction time) -- every non-None endpoint
    must be a valid index."""
    ast = cfgparse.parse_text(
        'class CfgVehicles { class Car : Base { scope = 2; }; class Base; };'
    )
    nodes, edges = extract_config(_FakeConfigEntry(), ast)
    for e in edges:
        assert 0 <= e.src_id < len(nodes)
        assert e.dst_id is None or 0 <= e.dst_id < len(nodes)


# --- discover_configs + parse_config_entry + extract_config composition ----


def test_parse_config_entry_reads_loose_and_pbo_sources(tmp_path, make_pbo):
    (tmp_path / "config.cpp").write_text("class Loose { v = 1; };")
    src = Source("Mod", "mod", tmp_path, 0)
    loose_entry = discover_configs([src])[0][0]
    ast = parse_config_entry(loose_entry)
    assert [c.name for c in ast] == ["Loose"]

    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "mod.pbo").write_bytes(
        make_pbo([(b"config.cpp", b"class InPbo { v = 2; };")])
    )
    pbo_entry = discover_configs([Source("Mod2", "mod", tmp_path / "sub", 0)])[0][0]
    ast2 = parse_config_entry(pbo_entry)
    assert [c.name for c in ast2] == ["InPbo"]


def test_parse_config_entry_autodetects_rapified_binary(tmp_path):
    data = (Path(__file__).parent / "fixtures" / "sample.bin").read_bytes()
    (tmp_path / "config.bin").write_bytes(data)
    src = Source("Mod", "mod", tmp_path, 0)
    entry = discover_configs([src])[0][0]
    assert entry.kind == "bin"
    ast = parse_config_entry(entry)
    assert len(ast) >= 1


def test_parse_config_entry_ignores_wrong_extension_hint(tmp_path):
    """A rapified binary saved with a '.cpp' name must still parse -- entry.kind
    is only a filename hint from discovery, never authoritative."""
    data = (Path(__file__).parent / "fixtures" / "sample.bin").read_bytes()
    (tmp_path / "config.cpp").write_bytes(data)
    src = Source("Mod", "mod", tmp_path, 0)
    entry = discover_configs([src])[0][0]
    assert entry.kind == "cpp"  # filename hint says text...
    ast = parse_config_entry(entry)  # ...but content-sniffing finds the real format
    assert len(ast) >= 1


def test_indexing_loop_tolerates_corrupt_config_among_good_ones(tmp_path):
    """The critical robustness property (Task 3's review + Task 4 brief):
    one malformed config among several good ones must not lose the good
    ones. This drives discover_configs -> parse_config_entry ->
    extract_config exactly as a future indexing pass will, catching the
    parse-layer exceptions per file."""
    (tmp_path / "good1").mkdir()
    (tmp_path / "good1" / "config.cpp").write_text("class A { v = 1; };")
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "config.cpp").write_text("class A { v = ; };")  # malformed value
    (tmp_path / "good2").mkdir()
    (tmp_path / "good2" / "config.cpp").write_text("class B { v = 2; };")

    src = Source("Mod", "mod", tmp_path, 0)
    entries, _diagnostics = discover_configs([src])
    assert len(entries) == 3

    all_class_names = []
    failures = []
    for e in entries:
        try:
            ast = parse_config_entry(e)
            nodes, _edges = extract_config(e, ast)
        except (CfgParseError, derap.DerapError) as ex:
            failures.append((str(e.path), str(ex)))
            continue
        all_class_names.extend(n.attrs["name"] for n in nodes if n.kind == "cfg_class")

    assert len(failures) == 1
    assert "bad" in failures[0][0]
    assert set(all_class_names) == {"A", "B"}  # both good configs still indexed
