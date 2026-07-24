from pathlib import Path

from enforce_cpg.config import Source
from enforce_cpg.discovery import discover
from enforce_cpg.extract import extract_file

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
