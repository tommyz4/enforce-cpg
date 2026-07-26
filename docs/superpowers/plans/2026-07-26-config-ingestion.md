# Config Ingestion — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Teach enforce-cpg to read DayZ/Arma config from PBO archives — including rapified `config.bin` — and answer config override questions with `resolve_config` / `audit_configs`, plus honest coverage reporting.

**Architecture:** Two front-ends, one AST. `cfgparse.py` (config text) and `derap.py` (rapified binary) both emit a shared `ConfigAST`; `pbo.py` supplies bytes from archives. Downstream (`extract` → `resolve` → `query` → `doctor` → `mcp_server`) stays single-path. The Enforce-script path is untouched.

**Tech Stack:** Python 3.11+, pytest, tomllib. No new required dependencies; `paramiko` only as the optional `[remote]` extra.

**Design spec:** `docs/superpowers/specs/2026-07-26-config-ingestion-design.md`

## Global Constraints

- **Do not guess binary formats.** `derap.py`'s entry-kind numbering and the `Cprs` layout MUST be established from real fixtures and recorded in `docs/rapified-notes.md`, mirroring how `docs/grammar-notes.md` pins observed tree-sitter node types. A wrong guess produces a *confidently wrong* resolution chain, which is worse than no answer.
- **`derap.py` MUST assert the format version it understands and raise on anything else.** Never infer an entry layout.
- **Decompressed PBO entries MUST be length-verified (and checksum-verified where the format provides one) and raise on mismatch.** Never return partial bytes.
- **`op` (`"="` vs `"+="`) is the field the whole design turns on.** It must survive both front-ends identically. The equivalence test in Task 3 is load-bearing, not optional.
- **The Enforce-script path must not regress.** `discover()`'s existing `*.c` behaviour, `resolve_method`, and `audit_overrides` keep working unchanged; the full existing suite must stay green.
- **Do not break `ingest.py`.** It already shells out to an external de-rapifier (Tier B) to *copy a PBO into a managed source*. That is a different concern from native reading for indexing. Leave it alone.
- **No required new dependencies.** Pure stdlib for `pbo.py`, `derap.py`, `cfgparse.py`. `paramiko` is lazily imported and only under the `[remote]` extra; its absence must produce a clear config error, never an ImportError crash.
- **Read-only.** No writing config, no extracting to disk.
- **No network and no real mods in CI.** All fixtures synthetic and committed.
- Repo root `/home/tz/enforce-cpg`. Tests: `.venv/bin/python -m pytest` (or `python -m pytest` if that venv is absent — check first). Set the Bash tool `timeout` parameter to `600000` for suite runs.
- Tests live in `tests/`, plain function-based pytest with `tmp_path`, matching `tests/test_discovery.py`. Fixtures in `tests/fixtures/`.

---

## File Structure

| Path | Responsibility |
|---|---|
| `src/enforce_cpg/pbo.py` | CREATE — entry table, lazy entry read, `Cprs` decompression + verification |
| `src/enforce_cpg/cfgast.py` | CREATE — shared `ConfigClass` / `ConfigProperty` dataclasses |
| `src/enforce_cpg/cfgparse.py` | CREATE — config **text** → `ConfigAST` |
| `src/enforce_cpg/derap.py` | CREATE — rapified **binary** → `ConfigAST` |
| `src/enforce_cpg/remote.py` | CREATE — optional SFTP source (Task 7) |
| `docs/rapified-notes.md` | CREATE — observed rapified format, pinned from fixtures |
| `src/enforce_cpg/discovery.py` | MODIFY — discover configs in dirs and PBOs |
| `src/enforce_cpg/nodetypes.py` | MODIFY — `cfg_class`, `cfg_property` |
| `src/enforce_cpg/extract.py` | MODIFY — emit config nodes/edges |
| `src/enforce_cpg/resolve.py` | MODIFY — `resolve_config` |
| `src/enforce_cpg/query.py` | MODIFY — `audit_configs` |
| `src/enforce_cpg/doctor.py` | MODIFY — config coverage + warnings |
| `src/enforce_cpg/mcp_server.py` | MODIFY — expose the two new tools |

---

## Task 1: `pbo.py` — archive reader

**Files:**
- Create: `src/enforce_cpg/pbo.py`
- Create: `tests/test_pbo.py`

**Interfaces:**
- Produces: `PboEntry(name: str, packing: int, data_size: int, original_size: int, offset: int)`; `read_entries(fh) -> tuple[list[PboEntry], int]`; `read_entry(fh, entry, data_start) -> bytes`; `iter_pbo(path, want: Callable[[str], bool]) -> Iterator[tuple[str, bytes]]`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_pbo.py`. Build a minimal PBO in-test so no real mod is needed:

```python
import struct
import pytest
from enforce_cpg import pbo


def _entry(name: bytes, packing: int, orig: int, dsize: int) -> bytes:
    return name + b"\x00" + struct.pack("<5I", packing, orig, 0, 0, dsize)


def _make_pbo(files: list[tuple[bytes, bytes]]) -> bytes:
    """files = [(name, raw_data)] -> a stored-uncompressed PBO."""
    header = _entry(b"", 0x56657273, 0, 0)          # version block ("Vers")
    header += b"\x00"                                # empty property list
    for name, data in files:
        header += _entry(name, 0, len(data), len(data))
    header += _entry(b"", 0, 0, 0)                   # table terminator
    return header + b"".join(d for _, d in files)


def test_reads_entry_table_and_data():
    blob = _make_pbo([(b"config.cpp", b"class X {};"), (b"a\\b.c", b"class Y {}")])
    names = dict(pbo.iter_pbo_bytes(blob, lambda n: True))
    assert names["config.cpp"] == b"class X {};"
    assert names["a\\b.c"] == b"class Y {}"


def test_want_filter_avoids_reading_everything():
    blob = _make_pbo([(b"config.cpp", b"A"), (b"huge.paa", b"B" * 1000)])
    got = dict(pbo.iter_pbo_bytes(blob, lambda n: n.endswith("config.cpp")))
    assert list(got) == ["config.cpp"]


def test_truncated_entry_raises_not_partial():
    blob = _make_pbo([(b"config.cpp", b"0123456789")])
    with pytest.raises(pbo.PboError):
        dict(pbo.iter_pbo_bytes(blob[:-4], lambda n: True))
```

- [ ] **Step 2: Run — expect FAIL**

Run: `cd /home/tz/enforce-cpg && python -m pytest tests/test_pbo.py -v`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement `pbo.py`**

The entry table is: null-terminated path, then five `uint32` (packing, originalSize, reserved, timestamp, dataSize), repeating, terminated by an entry with an empty name. **The FIRST empty-name entry is a properties block** — after it, null-terminated key/value pairs run until an empty string; only then does the real table begin. Data blocks follow the table in header order.

Required behaviour:
- `packing == 0` → stored raw, `data_size` authoritative.
- Compressed entries (`Cprs` magic) → decompress, then **verify the output length equals `original_size`**; raise `PboError` on mismatch. Implement decompression in `_decompress()`; establish the exact scheme against the fixture built in Step 5 and record it in `docs/rapified-notes.md` — **do not guess it.**
- `iter_pbo(path, want)` opens the file, reads only the header, and seeks/reads solely entries where `want(name)` is true. Indexing a 2 GB mod must not read 2 GB.
- `iter_pbo_bytes(blob, want)` is the in-memory variant the tests use.
- All malformed input raises `PboError` (subclass of `Exception`), never returns partial data.

- [ ] **Step 4: Run — expect PASS**

Run: `cd /home/tz/enforce-cpg && python -m pytest tests/test_pbo.py -v`
Expected: PASS (3).

- [ ] **Step 5: Add a real compressed-entry fixture and test**

Real PBOs on this machine can supply a genuine `Cprs` entry. Build a **small committed fixture** (do not commit a whole mod): extract one compressed entry's raw bytes plus its `original_size` into `tests/fixtures/cprs_entry.bin` and a sibling `tests/fixtures/cprs_entry.expected` holding the decompressed bytes, generated once using an external de-rapifier/unpacker for ground truth. Add:

```python
def test_cprs_entry_decompresses_to_expected(fixtures):
    raw = (fixtures / "cprs_entry.bin").read_bytes()
    want = (fixtures / "cprs_entry.expected").read_bytes()
    assert pbo.decompress(raw, len(want)) == want


def test_cprs_length_mismatch_raises():
    raw = (fixtures_dir() / "cprs_entry.bin").read_bytes()
    with pytest.raises(pbo.PboError):
        pbo.decompress(raw, 999999)
```

Add a `fixtures` fixture returning `Path(__file__).parent / "fixtures"`.
Run the file again; expect PASS.

- [ ] **Step 6: Commit**

```bash
cd /home/tz/enforce-cpg
git add src/enforce_cpg/pbo.py tests/test_pbo.py tests/fixtures/cprs_entry.bin tests/fixtures/cprs_entry.expected docs/rapified-notes.md
git commit -m "feat(pbo): native PBO entry reader with verified Cprs decompression"
```

---

## Task 2: `cfgast.py` + `cfgparse.py` — shared AST and text parser

**Files:**
- Create: `src/enforce_cpg/cfgast.py`
- Create: `src/enforce_cpg/cfgparse.py`
- Create: `tests/test_cfgparse.py`

**Interfaces:**
- Produces:
```python
@dataclass
class ConfigProperty:
    name: str; op: str; value: object; line: int      # op is "=" or "+="
@dataclass
class ConfigClass:
    name: str; parent: str | None; line: int
    properties: list[ConfigProperty]
    classes: list["ConfigClass"]
    is_extern: bool = False
    is_delete: bool = False
```
  and `cfgparse.parse_text(text: str) -> list[ConfigClass]` (top-level classes).

- [ ] **Step 1: Write the failing test**

Create `tests/test_cfgparse.py`:

```python
from enforce_cpg import cfgparse


def _by_name(items, name):
    return next(i for i in items if i.name == name)


def test_parses_class_inheritance_and_scalars():
    top = cfgparse.parse_text('class CfgVehicles { class Car : Base { scope = 2; displayName = "A Car"; }; };')
    veh = _by_name(top, "CfgVehicles")
    car = _by_name(veh.classes, "Car")
    assert car.parent == "Base"
    assert _by_name(car.properties, "scope").value == 2
    assert _by_name(car.properties, "displayName").value == "A Car"


def test_distinguishes_array_assign_from_append():
    top = cfgparse.parse_text(
        'class A { attachments[] = {"x","y"}; };'
        'class B { attachments[] += {"z"}; };'
    )
    a = _by_name(_by_name(top, "A").properties, "attachments")
    b = _by_name(_by_name(top, "B").properties, "attachments")
    assert a.op == "=" and a.value == ["x", "y"]
    assert b.op == "+=" and b.value == ["z"]


def test_extern_and_delete():
    top = cfgparse.parse_text("class Base; class Gone; delete Gone;")
    assert _by_name(top, "Base").is_extern
    assert any(c.name == "Gone" and c.is_delete for c in top)


def test_comments_and_braces_inside_strings():
    top = cfgparse.parse_text(
        '// leading\n'
        '/* block { ; } */\n'
        'class S { text = "a{b};c"; n = 3; };'
    )
    s = _by_name(top, "S")
    assert _by_name(s.properties, "text").value == "a{b};c"
    assert _by_name(s.properties, "n").value == 3


def test_nested_classes_and_line_numbers():
    top = cfgparse.parse_text("class Outer {\n  class Inner { v = 1; };\n};")
    inner = _by_name(_by_name(top, "Outer").classes, "Inner")
    assert inner.line == 2
```

- [ ] **Step 2: Run — expect FAIL**

Run: `cd /home/tz/enforce-cpg && python -m pytest tests/test_cfgparse.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement**

`cfgast.py` holds the two dataclasses above (plus `__all__`).

`cfgparse.py` is a hand-written recursive-descent parser — deliberately **not** the Enforce tree-sitter grammar, which does not model `[] =` / `[] +=` and (verified 2026-07-25) reports `has_error = False` on input it does not understand.

Tokenizer must handle: `//` line comments, `/* */` block comments, double-quoted strings (braces and semicolons inside a string are literal), identifiers, integers, floats, and the punctuation `{ } ; , : [ ] = +=`.

Grammar:
```
unit    := (classdecl | deletestmt)*
classdecl := "class" IDENT [":" IDENT] ("{" member* "}")? ";"      # no body => is_extern
deletestmt := "delete" IDENT ";"                                    # is_delete
member  := classdecl | property
property := IDENT ( "[]" ("=" | "+=") arrayval | "=" scalarval ) ";"
arrayval := "{" (value ("," value)*)? "}"                           # may nest
```
Scalars are `int`, `float`, or `str`. Arrays are Python `list` (nested lists allowed). `op` is `"="` for scalars and for `[] =`, and `"+="` for `[] +=`. Record 1-based `line` for every class and property. Raise `CfgParseError` with the line number on malformed input.

- [ ] **Step 4: Run — expect PASS**

Run: `cd /home/tz/enforce-cpg && python -m pytest tests/test_cfgparse.py -v`
Expected: PASS (5).

- [ ] **Step 5: Commit**

```bash
cd /home/tz/enforce-cpg
git add src/enforce_cpg/cfgast.py src/enforce_cpg/cfgparse.py tests/test_cfgparse.py
git commit -m "feat(config): shared ConfigAST + recursive-descent config text parser"
```

---

## Task 3: `derap.py` — rapified binary reader (+ the equivalence test)

**Files:**
- Create: `src/enforce_cpg/derap.py`
- Create: `tests/test_derap.py`
- Modify: `docs/rapified-notes.md`

**Interfaces:**
- Consumes: `cfgast` from Task 2.
- Produces: `derap.parse_bin(data: bytes) -> list[ConfigClass]`; `derap.is_rapified(data: bytes) -> bool`; `DerapError`.

- [ ] **Step 1: Establish the format from real fixtures — DO NOT GUESS**

Rapified configs begin with the magic `\0raP`. Before writing any parser:

1. Take a small real `config.bin`, and produce its de-rapified text with an external tool for ground truth.
2. Record in `docs/rapified-notes.md`: the header layout, the version field and which version(s) this implementation supports, and **the observed entry-kind numbering** — nested class, scalar value, array, **array append**, extern class, delete class. Note explicitly that the append kind is absent from the oldest revision.
3. Commit a **small** fixture pair: `tests/fixtures/sample.bin` and `tests/fixtures/sample.expected.cpp` (its de-rapified text). Keep it minimal — a handful of classes exercising every entry kind, not a whole mod.

This step is research with a written artifact; the numbering in `docs/rapified-notes.md` is what Step 3 implements against.

- [ ] **Step 2: Write the failing tests**

Create `tests/test_derap.py`:

```python
from pathlib import Path
import pytest
from enforce_cpg import derap, cfgparse

FIX = Path(__file__).parent / "fixtures"


def _flatten(classes, prefix=""):
    """(qualified_class_name, prop_name) -> (op, value) for easy comparison."""
    out = {}
    for c in classes:
        q = f"{prefix}{c.name}"
        for p in c.properties:
            out[(q, p.name)] = (p.op, p.value)
        out.update(_flatten(c.classes, q + "."))
    return out


def test_detects_rapified():
    assert derap.is_rapified((FIX / "sample.bin").read_bytes())
    assert not derap.is_rapified(b"class X {};")


def test_unsupported_version_raises():
    data = bytearray((FIX / "sample.bin").read_bytes())
    data[4] = 0xFE                      # corrupt the version field
    with pytest.raises(derap.DerapError):
        derap.parse_bin(bytes(data))


def test_binary_and_text_produce_identical_ast():
    """Load-bearing: the two front-ends must agree, or resolution is unsound."""
    from_bin = derap.parse_bin((FIX / "sample.bin").read_bytes())
    from_txt = cfgparse.parse_text((FIX / "sample.expected.cpp").read_text())
    assert _flatten(from_bin) == _flatten(from_txt)


def test_array_append_survives_binary_roundtrip():
    flat = _flatten(derap.parse_bin((FIX / "sample.bin").read_bytes()))
    ops = {op for op, _ in flat.values()}
    assert "+=" in ops, "the append entry kind must be recovered from binary"
```

The `sample.bin` fixture from Step 1 **must** contain at least one `[] +=` property so the last test is meaningful.

- [ ] **Step 3: Run — expect FAIL, then implement, then PASS**

Run: `cd /home/tz/enforce-cpg && python -m pytest tests/test_derap.py -v` → FAIL.

Implement `derap.py` against `docs/rapified-notes.md`: verify the `\0raP` magic, read the version, **raise `DerapError` unless the version is one recorded as supported**, then walk the entry tree emitting `ConfigClass` / `ConfigProperty` with the same field semantics as `cfgparse`. Map the append entry kind to `op="+="` and the array-assign kind to `op="="`. `line` is not meaningful in binary — set it to `0` and note that in the module docstring.

Run again → PASS (4).

- [ ] **Step 4: Commit**

```bash
cd /home/tz/enforce-cpg
git add src/enforce_cpg/derap.py tests/test_derap.py docs/rapified-notes.md \
        tests/fixtures/sample.bin tests/fixtures/sample.expected.cpp
git commit -m "feat(config): rapified config.bin reader emitting the shared ConfigAST"
```

---

## Task 4: Discovery + extraction of config nodes

**Files:**
- Modify: `src/enforce_cpg/discovery.py`
- Modify: `src/enforce_cpg/nodetypes.py`
- Modify: `src/enforce_cpg/extract.py`
- Modify: `tests/test_discovery.py`
- Modify: `tests/test_extract.py`

**Interfaces:**
- Consumes: `pbo.iter_pbo`, `cfgparse.parse_text`, `derap.parse_bin`.
- Produces: `ConfigEntry(path, source_name, pbo_path | None, inner_name | None, kind)` from `discover_configs(sources, exclude)`; graph nodes `cfg_class` / `cfg_property`.

- [ ] **Step 1: Write failing discovery tests**

Add to `tests/test_discovery.py`:

```python
from enforce_cpg.discovery import discover, discover_configs


def test_discovers_loose_config_cpp(tmp_path):
    (tmp_path / "config.cpp").write_text("class A { v = 1; };")
    (tmp_path / "x.c").write_text("class X {}")
    src = Source("Mod", "mod", tmp_path, 0)
    cfgs = discover_configs([src])
    assert [c.inner_name or c.path.name for c in cfgs] == ["config.cpp"]
    # script discovery must be unaffected
    assert [e.path.name for e in discover([src])] == ["x.c"]


def test_discovers_config_inside_pbo(tmp_path, make_pbo):
    (tmp_path / "mod.pbo").write_bytes(make_pbo([(b"cfg\\config.cpp", b"class A { v = 1; };")]))
    src = Source("Mod", "mod", tmp_path, 0)
    cfgs = discover_configs([src])
    assert len(cfgs) == 1
    assert cfgs[0].inner_name.endswith("config.cpp")
    assert cfgs[0].pbo_path.name == "mod.pbo"
```

Add a shared `make_pbo` fixture to `tests/conftest.py` (extract the builder from `tests/test_pbo.py` so both use one implementation).

- [ ] **Step 2: Run — expect FAIL**

Run: `cd /home/tz/enforce-cpg && python -m pytest tests/test_discovery.py -v`

- [ ] **Step 3: Implement discovery + extraction**

`discovery.py`: add `discover_configs(sources, exclude=())` returning `ConfigEntry`. It finds loose `config.cpp` / `config.bin` on disk **and** entries named `config.cpp` / `config.bin` inside any `*.pbo` under the source root, using `pbo.iter_pbo` with a `want` filter so non-config entries are never read. Apply the same exclude-dir logic as `discover()`. **Leave `discover()` unchanged.**

`nodetypes.py`: add `"cfg_class": "cfg_class"` and `"cfg_property": "cfg_property"` to `NODE_TYPES`.

`extract.py`: add `extract_config(entry, ast) -> (nodes, edges)` emitting one `cfg_class` node per class (attrs: `name`, `parent`, `is_extern`, `is_delete`, `source`, `load_order`, `file`, `line`) and one `cfg_property` node per property (attrs: `name`, `owner_class`, `op`, `value`, `source`, `load_order`, `file`, `line`), with `inherits` and `declares` edges. Nested classes are qualified with a dotted path so `CfgVehicles.Car` is distinguishable from a top-level `Car`.

- [ ] **Step 4: Run — expect PASS, and confirm no script regression**

```bash
cd /home/tz/enforce-cpg
python -m pytest tests/test_discovery.py tests/test_extract.py -v
python -m pytest -q          # full suite, Bash tool timeout 600000
```
Expected: new tests pass; **the pre-existing suite stays green**.

- [ ] **Step 5: Commit**

```bash
cd /home/tz/enforce-cpg
git add src/enforce_cpg/discovery.py src/enforce_cpg/nodetypes.py src/enforce_cpg/extract.py \
        tests/test_discovery.py tests/test_extract.py tests/conftest.py
git commit -m "feat(config): discover configs in dirs and PBOs; emit cfg_class/cfg_property nodes"
```

---

## Task 5: `resolve_config` + `audit_configs`

**Files:**
- Modify: `src/enforce_cpg/resolve.py`
- Modify: `src/enforce_cpg/query.py`
- Create: `tests/test_resolve_config.py`
- Modify: `tests/test_audit.py`

**Interfaces:**
- Produces: `resolve_config(store, cls, prop) -> {"chain": [...], "value": ...}` where each chain item is `{"order", "source", "load_order", "op", "value", "file", "line"}`; `audit_configs(store) -> list[finding]`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_resolve_config.py` with a three-source fixture: source 0 (`vanilla`) sets `attachments[] = {"a"}`; source 1 (`modA`) does `attachments[] += {"b"}`; source 2 (`modB`) does `attachments[] += {"c"}`.

```python
def test_appends_accumulate_in_load_order(store3):
    r = resolve_config(store3, "Plot", "attachments")
    assert r["value"] == ["a", "b", "c"]
    assert [c["source"] for c in r["chain"]] == ["vanilla", "modA", "modB"]
    assert [c["op"] for c in r["chain"]] == ["=", "+=", "+="]


def test_assign_replaces_everything_prior(store_clobber):
    # vanilla "=", modA "+=", modB "=" -> modB wins alone
    r = resolve_config(store_clobber, "Plot", "attachments")
    assert r["value"] == ["z"]


def test_inherits_from_config_parent(store_inherit):
    # Child : Parent, property declared only on Parent
    assert resolve_config(store_inherit, "Child", "scope")["value"] == 2


def test_unset_property_returns_empty_chain(store3):
    r = resolve_config(store3, "Plot", "nosuchprop")
    assert r["chain"] == [] and r["value"] is None
```

Add to `tests/test_audit.py`:

```python
def test_audit_configs_flags_assign_clobbering_append(store_clobber):
    findings = audit_configs(store_clobber)
    assert any(f["class"] == "Plot" and f["property"] == "attachments"
               and f["source"] == "modB" and f["discarded_layers"] == 2
               for f in findings)


def test_audit_configs_ignores_pure_appends(store3):
    assert audit_configs(store3) == []
```

- [ ] **Step 2: Run — expect FAIL**

Run: `cd /home/tz/enforce-cpg && python -m pytest tests/test_resolve_config.py tests/test_audit.py -v`

- [ ] **Step 3: Implement**

`resolve_config(store, cls, prop)`:
1. Gather every `cfg_property` named `prop` whose `owner_class` is `cls` **or any ancestor of `cls`** via `inherits` edges (own declarations take precedence over inherited ones at the same load order).
2. Sort by `load_order`, then file order.
3. Fold: `op == "="` replaces the accumulator entirely; `op == "+="` extends it (scalars: `+=` on a non-list accumulator is a diagnostic, not a crash — record it and treat as replace).
4. Return `{"chain": [...], "value": accumulator}`; `{"chain": [], "value": None}` when unset.

`audit_configs(store)`: for every `(class, property)` with more than one contributing layer, report any layer whose `op == "="` that is **not** the first contributor — i.e. it discards earlier layers. Finding shape: `{"class", "property", "source", "file", "line", "discarded_layers"}`, mirroring `audit_overrides`.

- [ ] **Step 4: Run — expect PASS**

Run: `cd /home/tz/enforce-cpg && python -m pytest tests/test_resolve_config.py tests/test_audit.py -v`

- [ ] **Step 5: Commit**

```bash
cd /home/tz/enforce-cpg
git add src/enforce_cpg/resolve.py src/enforce_cpg/query.py \
        tests/test_resolve_config.py tests/test_audit.py
git commit -m "feat(config): resolve_config chain + audit_configs clobber detection"
```

---

## Task 6: `doctor` coverage + MCP exposure

**Files:**
- Modify: `src/enforce_cpg/doctor.py`
- Modify: `src/enforce_cpg/mcp_server.py`
- Modify: `tests/test_doctor.py`
- Modify: `tests/test_mcp_server.py`
- Modify: `README.md`

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_doctor.py`:

```python
def test_reports_config_counts_per_source(project_with_configs):
    rep = doctor.report(project_with_configs)
    s = rep["sources"][0]
    assert s["cfg_cpp"] == 1 and s["cfg_bin"] == 0 and s["cfg_parse_ok"] == 1


def test_warns_when_source_has_scripts_but_no_configs(project_scripts_only):
    rep = doctor.report(project_scripts_only)
    assert any("no configs" in w.lower() for w in rep["warnings"])


def test_reports_skipped_unsupported_config_bin(project_bad_bin):
    rep = doctor.report(project_bad_bin)
    assert rep["sources"][0]["cfg_bin_skipped"] == 1
    assert any("rapified" in w.lower() or "config.bin" in w.lower() for w in rep["warnings"])
```

Add to `tests/test_mcp_server.py` assertions that `resolve_config` and `audit_configs` appear in the registered tool list with the documented parameter names.

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement**

`doctor.py`: per source add `cfg_cpp`, `cfg_bin`, `cfg_parse_ok`, `cfg_bin_skipped`, `pbos_opened`, and `cfg_parse_rate`. New warnings — a source with `scripts > 0` and zero configs indexed; any `cfg_bin_skipped > 0` (name the unsupported version); a `pbo` source where no PBO could be opened. Extend the human-readable summary line with config counts.

`mcp_server.py`: register `resolve_config(cls, property)` and `audit_configs()`. **In `audit_overrides`' description, state plainly that it covers script methods only and is not evidence about config** — pointing at `audit_configs`. That documentation gap is what made a clean result misleading on 2026-07-25.

`README.md`: document both new tools and the config source kinds.

- [ ] **Step 4: Run — expect PASS + full suite**

```bash
cd /home/tz/enforce-cpg
python -m pytest -q          # Bash tool timeout 600000
```

- [ ] **Step 5: Commit**

```bash
cd /home/tz/enforce-cpg
git add src/enforce_cpg/doctor.py src/enforce_cpg/mcp_server.py README.md \
        tests/test_doctor.py tests/test_mcp_server.py
git commit -m "feat(config): doctor config coverage warnings + MCP resolve_config/audit_configs"
```

---

## Task 7: Optional SFTP source

**Files:**
- Create: `src/enforce_cpg/remote.py`
- Create: `tests/test_remote.py`
- Modify: `src/enforce_cpg/config.py`
- Modify: `pyproject.toml`

- [ ] **Step 1: Write the failing test (mock transport only — NO network in CI)**

Create `tests/test_remote.py` with a fake SFTP object exposing `listdir_attr` / `open` / `stat`, asserting: `remote.list_pbos(fake, "root")` returns only `*.pbo`; a dropped connection triggers exactly one backoff retry then succeeds; and `remote.open_source(...)` raises a clear `RemoteUnavailable` (not `ImportError`) when `paramiko` is absent — simulate via `monkeypatch.setitem(sys.modules, "paramiko", None)`.

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement**

`remote.py` imports `paramiko` **lazily inside the function**, raising `RemoteUnavailable` with an install hint if missing. Access is **sequential**, with one bounded retry and backoff on a dropped connection.

Add a module docstring stating plainly: this targets live game servers; parallel scanning has destabilised a production host's SFTP, so access is deliberately sequential and bounded.

`config.py`: `Source.kind` accepts `"sftp"`, with connection details read from the source's TOML block.

`pyproject.toml`: add `[project.optional-dependencies] remote = ["paramiko>=3"]`.

- [ ] **Step 4: Run — expect PASS + full suite**

- [ ] **Step 5: Commit**

```bash
cd /home/tz/enforce-cpg
git add src/enforce_cpg/remote.py src/enforce_cpg/config.py pyproject.toml tests/test_remote.py
git commit -m "feat(config): optional SFTP source behind the [remote] extra"
```

---

## Self-Review Notes

**Spec coverage:** PBO reading + verified `Cprs` → Task 1; shared AST + text parser → Task 2; rapified reader + the load-bearing equivalence test + `docs/rapified-notes.md` → Task 3; discovery/extraction of config nodes → Task 4; `resolve_config` + `audit_configs` → Task 5; doctor coverage warnings + MCP exposure + the `audit_overrides` documentation fix → Task 6; optional SFTP → Task 7. Non-goals (writing config, de-rapify to disk, AURA paths, required network deps) are untouched.

**Type/name consistency:** `ConfigClass` / `ConfigProperty` defined in Task 2 and consumed unchanged by Tasks 3–5. `op` is `"="` / `"+="` in the parser, the binary reader, the graph node attrs, the resolution fold, and the audit — one spelling throughout. `PboError` (Task 1), `CfgParseError` (Task 2), `DerapError` (Task 3), `RemoteUnavailable` (Task 7) are each defined where first used. `discover_configs` is introduced in Task 4 and used by Task 6's doctor counters. `make_pbo` moves to `tests/conftest.py` in Task 4 so Tasks 1 and 4 share one builder.

**Placeholder scan:** no TBD/TODO. The one genuinely unknown item — rapified entry-kind numbering — is handled as an explicit research step (Task 3 Step 1) producing a committed artifact (`docs/rapified-notes.md` + fixture pair) that Step 3 implements against, with a mandated `DerapError` on unsupported versions. That is a gated investigation with a defined output, not an open question.

**Ordering risk:** Task 3 Step 1 depends on an external de-rapifier being available to generate ground truth. `ingest.py` already probes for `DePbo`/`ExtractPbo`/`pbounpack`/`derapify` and Mikero's DePboTools is present on this machine. If none is available, the implementer must report that rather than hand-write a fixture from memory — a fabricated fixture would make the equivalence test prove nothing.
