# enforce-cpg Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a standalone, public, codebase-agnostic Code Property Graph MCP server for DayZ Enforce Script that answers navigation, inheritance, call-graph, and modded-override-chain queries over a mods + vanilla corpus.

**Architecture:** A two-pass indexer parses Enforce `.c` files with the `tree-sitter-enforce` grammar (pass 1 extracts declaration nodes; pass 2 resolves edges and modded-override stacks), writes to SQLite, and serves 8 query tools over an stdio MCP server plus a mirrored CLI. Load order comes from `enforce-cpg.toml`, making override answers reflect the server's real runtime behavior.

**Tech Stack:** Python 3.12, `tree-sitter` + `tree-sitter-enforce` (Python bindings), SQLite (stdlib `sqlite3`), the MCP Python SDK (`mcp`), `pytest`, `ruff`, `uv`/`uvx` packaging.

## Global Constraints

- **License: Attribution Assurance License (AAL) ONLY.** SPDX id `AAL`. No other license string may appear anywhere in the repo. Set from Task 1 — never scaffold with MIT/Apache and swap later.
- **Attribution values (verbatim):** name `tommyz4`; year `2026`; repo URL `https://github.com/tommyz4/enforce-cpg`.
- **Attribution line (verbatim):** `enforce-cpg — © 2026 tommyz4 — https://github.com/tommyz4/enforce-cpg (AAL)`
- **Python floor:** `>=3.12`.
- **Package name:** `enforce-cpg`; import package `enforce_cpg`; CLI entry `enforce-cpg`; MCP entry `enforce-cpg-mcp`.
- **Codebase-agnostic:** no AURA-specific paths, names, or logic in `src/`. The only project-specific input is `enforce-cpg.toml`.
- **TDD:** every task is red → green. **Frequent commits** at each task end.
- **Honest degradation:** the indexer never crashes on a bad file; unresolved references are stored as `unresolved` with their raw name, never silently dropped.
- **Subagent test runs:** any subagent dispatched to run the suite MUST use `Bash` `timeout: 600000` ms.
- **Regression script:** commit/refresh a runnable `scripts/regression.sh` at the end of each task that adds a user-visible capability.

---

## File Structure

```
enforce-cpg/
├── pyproject.toml                 # AAL metadata, deps, entry points, artifact bundling
├── LICENSE                        # full AAL text (Task 15)
├── NOTICE                         # attribution block (Task 15)
├── README.md                      # usage + AAL section + MCP install snippet (Task 15)
├── MANIFEST.in                    # bundle LICENSE/NOTICE into sdist (Task 15)
├── enforce-cpg.example.toml       # sample config (Task 4)
├── scripts/regression.sh          # runnable regression harness (grows each task)
├── docs/grammar-notes.md          # discovered tree-sitter-enforce node-type map (Task 2)
├── src/enforce_cpg/
│   ├── __init__.py                # __version__, ATTRIBUTION constant
│   ├── config.py                  # load enforce-cpg.toml → Config/Source
│   ├── discovery.py               # walk roots → FileEntry list (path, source, layer)
│   ├── parser.py                  # tree-sitter-enforce wrapper → parse(bytes)->Tree
│   ├── model.py                   # dataclasses: Node kinds, Edge, Span
│   ├── nodetypes.py               # NODE_TYPES map (filled from docs/grammar-notes.md)
│   ├── extract.py                 # pass 1: AST → declaration nodes
│   ├── resolve.py                 # pass 2: edges (extends/calls/typeref/override/super)
│   ├── store.py                   # SQLite schema + read/write API
│   ├── index.py                   # orchestrates: discover→parse→extract→resolve→store
│   ├── query.py                   # 8 query functions over store
│   ├── cli.py                     # argparse CLI mirroring every tool + --version
│   └── mcp_server.py              # stdio MCP server exposing the 8 tools
└── tests/
    ├── fixtures/mini/             # miniature multi-mod corpus (vanilla + 2 mods)
    ├── test_config.py
    ├── test_discovery.py
    ├── test_parser.py
    ├── test_extract.py
    ├── test_store.py
    ├── test_resolve.py
    ├── test_override.py
    ├── test_query.py
    ├── test_cli.py
    └── test_mcp_server.py
```

---

### Task 1: Project scaffold (AAL from the start)

**Files:**
- Create: `pyproject.toml`, `src/enforce_cpg/__init__.py`, `tests/test_smoke.py`, `scripts/regression.sh`

**Interfaces:**
- Produces: `enforce_cpg.__version__: str`, `enforce_cpg.ATTRIBUTION: str` (the verbatim attribution line).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_smoke.py
import enforce_cpg

def test_version_and_attribution():
    assert enforce_cpg.__version__ == "0.1.0"
    assert enforce_cpg.ATTRIBUTION == (
        "enforce-cpg — © 2026 tommyz4 — "
        "https://github.com/tommyz4/enforce-cpg (AAL)"
    )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_smoke.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'enforce_cpg'`

- [ ] **Step 3: Write `pyproject.toml` and the package init**

```toml
# pyproject.toml
[project]
name = "enforce-cpg"
version = "0.1.0"
description = "Code Property Graph MCP server for DayZ Enforce Script"
requires-python = ">=3.12"
authors = [{ name = "tommyz4" }]
license = "AAL"
classifiers = [
    "License :: OSI Approved :: Attribution Assurance License",
    "Programming Language :: Python :: 3.12",
]
dependencies = [
    "tree-sitter>=0.23",
    "mcp>=1.2",
]

[project.scripts]
enforce-cpg = "enforce_cpg.cli:main"
enforce-cpg-mcp = "enforce_cpg.mcp_server:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/enforce_cpg"]

[dependency-groups]
dev = ["pytest>=8", "ruff>=0.6"]
```

```python
# src/enforce_cpg/__init__.py
__version__ = "0.1.0"

ATTRIBUTION = (
    "enforce-cpg — © 2026 tommyz4 — "
    "https://github.com/tommyz4/enforce-cpg (AAL)"
)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_smoke.py -v`
Expected: PASS

- [ ] **Step 5: Create the regression harness**

```bash
# scripts/regression.sh
#!/usr/bin/env bash
set -euo pipefail
uv run ruff check src tests
uv run pytest -v
```
Then `chmod +x scripts/regression.sh`.

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml src/enforce_cpg/__init__.py tests/test_smoke.py scripts/regression.sh
git commit -m "feat: scaffold enforce-cpg package (AAL, py3.12)"
```

---

### Task 2: Grammar validation gate + node-type discovery

**Purpose:** This is the Milestone-1 go/no-go for Approach A. We install the grammar, prove it parses the real corpus, and commit the exact node-type names every later task depends on. **If parse coverage is unacceptable, STOP and escalate** (fallback = hand-rolled parser).

**Files:**
- Create: `src/enforce_cpg/parser.py`, `tests/test_parser.py`, `docs/grammar-notes.md`
- Create: `scripts/parse_coverage.py`

**Interfaces:**
- Produces: `enforce_cpg.parser.get_parser() -> tree_sitter.Parser`, `enforce_cpg.parser.parse(src: bytes) -> tree_sitter.Tree`, `enforce_cpg.parser.has_errors(tree) -> bool`.

- [ ] **Step 1: Add the grammar dependency**

Add `tree-sitter-enforce` to `pyproject.toml` dependencies. If no PyPI wheel exists, vendor-build it: clone `https://github.com/simonvic/tree-sitter-enforce`, build with `tree_sitter.Language.build_library` or the grammar's own binding, and document the exact procedure in `docs/grammar-notes.md`. Record which path was used.

- [ ] **Step 2: Write the failing test**

```python
# tests/test_parser.py
from enforce_cpg import parser

SNIPPET = b"""
class Animal
{
    void Speak() {}
}
modded class Animal
{
    override void Speak() { super.Speak(); }
}
"""

def test_parses_without_errors():
    tree = parser.parse(SNIPPET)
    assert tree.root_node is not None
    assert parser.has_errors(tree) is False
```

- [ ] **Step 3: Run test to verify it fails**

Run: `uv run pytest tests/test_parser.py -v`
Expected: FAIL — `ModuleNotFoundError` / `parser` has no `parse`.

- [ ] **Step 4: Implement the parser wrapper**

```python
# src/enforce_cpg/parser.py
import tree_sitter_enforce as tse
from tree_sitter import Language, Parser, Tree

_LANGUAGE = Language(tse.language())

def get_parser() -> Parser:
    p = Parser()
    p.language = _LANGUAGE
    return p

def parse(src: bytes) -> Tree:
    return get_parser().parse(src)

def has_errors(tree: Tree) -> bool:
    return tree.root_node.has_error
```

(If the binding exposes a different entrypoint than `tse.language()`, use the one documented in Step 1 and note it in `grammar-notes.md`.)

- [ ] **Step 5: Run test to verify it passes**

Run: `uv run pytest tests/test_parser.py -v`
Expected: PASS

- [ ] **Step 6: Write the corpus coverage script**

```python
# scripts/parse_coverage.py
import sys, pathlib
from enforce_cpg import parser

roots = [pathlib.Path(p) for p in sys.argv[1:]]
files = [f for r in roots for f in r.rglob("*.c")]
ok = bad = 0
failures = []
for f in files:
    try:
        tree = parser.parse(f.read_bytes())
        if tree.root_node.has_error:
            bad += 1; failures.append(str(f))
        else:
            ok += 1
    except Exception as e:  # noqa: BLE001 — coverage probe must not crash
        bad += 1; failures.append(f"{f}: {e}")
print(f"OK={ok} ERR={bad} total={ok+bad} rate={ok/max(1,ok+bad):.3%}")
for fail in failures[:50]:
    print("  FAIL", fail)
```

- [ ] **Step 7: Run coverage against the real corpus and record the verdict**

Run: `uv run python scripts/parse_coverage.py /home/tz/mods_src /home/tz/AURA /home/tz/aura_pdrive`
Record the printed rate and the failure catalog in `docs/grammar-notes.md`. **Decision gate:** if the clean-parse rate is below ~90% and failures cluster in common constructs, STOP and escalate the Approach-A/C decision before continuing.

- [ ] **Step 8: Discover and commit the node-type map**

Explore the parsed tree to record the grammar's actual node type + field names. Add a scratch that prints `root.children` recursively (node.type / node.is_named / field names) for the Step-2 snippet, then write the real strings into `docs/grammar-notes.md` under a table: our concept → grammar node type → relevant child field. Cover at minimum: class declaration, `modded` marker/modifier, base-class (`extends`) field, method/function declaration, parameter list, return type, field/member variable declaration, enum declaration + members, `super` expression, call expression, member-access, identifier. Every later extraction/resolution task reads its node-type strings from this file.

- [ ] **Step 9: Commit**

```bash
git add src/enforce_cpg/parser.py tests/test_parser.py docs/grammar-notes.md scripts/parse_coverage.py pyproject.toml
git commit -m "feat: tree-sitter-enforce parser + corpus coverage gate + node-type map"
```

---

### Task 3: Vanilla core extraction (environment procedure)

**Purpose:** De-rapify the vanilla DayZ `Scripts.pbo` into readable `.c` so inheritance/override chains resolve to their base. This is an environment step, not app code; it is verified by a check test.

**Files:**
- Create: `docs/vanilla-extraction.md`, `tests/test_vanilla_present.py` (skipped if unset)

- [ ] **Step 1: Locate and extract**

Find the vanilla `Scripts.pbo` in the DayZ install (under Steam). Extract with Mikero DePboTools (`/home/tz/Mikero/DePboTools`) into `/home/tz/vanilla_scripts/`. Document the exact tool invocation and source path in `docs/vanilla-extraction.md`.

- [ ] **Step 2: Write a presence check**

```python
# tests/test_vanilla_present.py
import os, pathlib, pytest

VANILLA = os.environ.get("ENFORCE_CPG_VANILLA")

@pytest.mark.skipif(not VANILLA, reason="vanilla path not configured")
def test_vanilla_has_playerbase():
    root = pathlib.Path(VANILLA)
    hits = list(root.rglob("*.c"))
    assert hits, "no .c files under vanilla root"
    assert any(b"class PlayerBase" in f.read_bytes() for f in hits)
```

- [ ] **Step 3: Run it**

Run: `ENFORCE_CPG_VANILLA=/home/tz/vanilla_scripts uv run pytest tests/test_vanilla_present.py -v`
Expected: PASS (or SKIP if you defer vanilla). Record parse coverage for the vanilla tree too (rerun `scripts/parse_coverage.py` including it).

- [ ] **Step 4: Commit**

```bash
git add docs/vanilla-extraction.md tests/test_vanilla_present.py
git commit -m "docs: vanilla Scripts.pbo extraction procedure + presence check"
```

---

### Task 4: Config loader

**Files:**
- Create: `src/enforce_cpg/config.py`, `tests/test_config.py`, `enforce-cpg.example.toml`

**Interfaces:**
- Produces:
  - `Source` dataclass: `name: str`, `kind: str` (`"core"|"mod"`), `path: Path`, `load_order: int`.
  - `Config` dataclass: `name: str`, `db_path: Path`, `sources: list[Source]`.
  - `load_config(path: Path) -> Config`. `sources` are returned in file order with `load_order` = their 0-based index (earlier = loaded first = base precedence).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_config.py
from pathlib import Path
from enforce_cpg.config import load_config

def test_load_orders_sources(tmp_path):
    (tmp_path / "cfg.toml").write_text('''
[project]
name = "demo"
db_path = ".enforce-cpg/index.db"
[[sources]]
name = "vanilla"
kind = "core"
path = "/v"
[[sources]]
name = "ModA"
kind = "mod"
path = "/a"
''')
    cfg = load_config(tmp_path / "cfg.toml")
    assert cfg.name == "demo"
    assert [s.name for s in cfg.sources] == ["vanilla", "ModA"]
    assert cfg.sources[0].load_order == 0
    assert cfg.sources[1].load_order == 1
    assert cfg.sources[0].kind == "core"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL — module missing.

- [ ] **Step 3: Implement**

```python
# src/enforce_cpg/config.py
import tomllib
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class Source:
    name: str
    kind: str
    path: Path
    load_order: int

@dataclass(frozen=True)
class Config:
    name: str
    db_path: Path
    sources: list[Source]

def load_config(path: Path) -> Config:
    data = tomllib.loads(Path(path).read_text())
    project = data.get("project", {})
    sources = [
        Source(s["name"], s.get("kind", "mod"), Path(s["path"]), i)
        for i, s in enumerate(data.get("sources", []))
    ]
    return Config(
        name=project.get("name", "unnamed"),
        db_path=Path(project.get("db_path", ".enforce-cpg/index.db")),
        sources=sources,
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_config.py -v`
Expected: PASS

- [ ] **Step 5: Write the example config**

```toml
# enforce-cpg.example.toml
[project]
name = "my-server"
db_path = ".enforce-cpg/index.db"

# ORDERED: earlier = loaded first = base precedence. This IS your -mod= order.
[[sources]]
name = "vanilla"
kind = "core"
path = "/path/to/vanilla_scripts"

[[sources]]
name = "MyMod"
kind = "mod"
path = "/path/to/MyMod/Scripts"
```

- [ ] **Step 6: Commit**

```bash
git add src/enforce_cpg/config.py tests/test_config.py enforce-cpg.example.toml
git commit -m "feat: config loader with load-ordered sources"
```

---

### Task 5: Discovery + layer tagging

**Files:**
- Create: `src/enforce_cpg/discovery.py`, `tests/test_discovery.py`

**Interfaces:**
- Consumes: `Source` (Task 4).
- Produces:
  - `FileEntry` dataclass: `path: Path`, `source_name: str`, `layer: int` (0 if none), `layer_name: str` (`""` if none).
  - `discover(sources: list[Source]) -> list[FileEntry]` — every `*.c` under each source path, layer inferred from the nearest ancestor dir matching `N_Name` (e.g. `4_World` → layer 4). Deterministic order (sorted by path).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_discovery.py
from pathlib import Path
from enforce_cpg.config import Source
from enforce_cpg.discovery import discover

def test_discovers_and_tags_layer(tmp_path):
    d = tmp_path / "Scripts" / "4_World"
    d.mkdir(parents=True)
    (d / "Player.c").write_text("class PlayerBase {}")
    (tmp_path / "loose.c").write_text("class X {}")
    src = Source("Mod", "mod", tmp_path, 0)
    entries = discover([src])
    by_name = {e.path.name: e for e in entries}
    assert by_name["Player.c"].layer == 4
    assert by_name["Player.c"].layer_name == "4_World"
    assert by_name["loose.c"].layer == 0
    assert all(e.source_name == "Mod" for e in entries)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_discovery.py -v`
Expected: FAIL — module missing.

- [ ] **Step 3: Implement**

```python
# src/enforce_cpg/discovery.py
import re
from dataclasses import dataclass
from pathlib import Path
from .config import Source

_LAYER_RE = re.compile(r"^([1-5])_(\w+)$")

@dataclass(frozen=True)
class FileEntry:
    path: Path
    source_name: str
    layer: int
    layer_name: str

def _layer_for(path: Path, root: Path) -> tuple[int, str]:
    for part in path.relative_to(root).parts:
        m = _LAYER_RE.match(part)
        if m:
            return int(m.group(1)), part
    return 0, ""

def discover(sources: list[Source]) -> list[FileEntry]:
    entries: list[FileEntry] = []
    for src in sources:
        for c in sorted(src.path.rglob("*.c")):
            layer, layer_name = _layer_for(c, src.path)
            entries.append(FileEntry(c, src.name, layer, layer_name))
    return entries
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_discovery.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/enforce_cpg/discovery.py tests/test_discovery.py
git commit -m "feat: file discovery with Enforce layer tagging"
```

---

### Task 6: Data model + SQLite store

**Files:**
- Create: `src/enforce_cpg/model.py`, `src/enforce_cpg/store.py`, `tests/test_store.py`

**Interfaces:**
- Produces (`model.py`):
  - `Span` dataclass: `start_line: int`, `start_col: int`, `end_line: int`, `end_col: int`.
  - `Node` dataclass: `id: int|None`, `kind: str`, `name: str`, `owner: str` (owner class name or `""`), `source_name: str`, `file: str`, `span: Span`, `attrs: dict` (JSON-serializable: e.g. `is_modded`, `extends`, `signature`, `return_type`, `modifiers: list[str]`, `calls_super`, `load_order`, `layer`).
  - `Edge` dataclass: `src_id: int`, `dst_id: int|None`, `kind: str`, `attrs: dict` (JSON-serializable; for unresolved edges `dst_id is None` and `attrs["raw"]` holds the unresolved name).
- Produces (`store.py`) class `Store`:
  - `Store(path: Path)` — opens/creates the DB, applies schema.
  - `reset()` — drop + recreate all tables (used by full reindex).
  - `add_node(node: Node) -> int` — returns assigned id.
  - `add_edge(edge: Edge) -> None`.
  - `add_diagnostic(file: str, kind: str, detail: str) -> None`.
  - `nodes(kind: str|None=None, name: str|None=None, owner: str|None=None) -> list[Node]`.
  - `edges(kind: str|None=None, src_id: int|None=None, dst_id: int|None=None) -> list[Edge]`.
  - `set_file(path: str, sha1: str, mtime: float) -> None`, `file_sha1(path: str) -> str|None`, `delete_file_nodes(path: str) -> None`.
  - `diagnostics() -> list[dict]`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_store.py
from enforce_cpg.model import Node, Edge, Span
from enforce_cpg.store import Store

def _node(**kw):
    base = dict(id=None, kind="class", name="X", owner="", source_name="s",
                file="f.c", span=Span(1, 0, 2, 0), attrs={})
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_store.py -v`
Expected: FAIL — modules missing.

- [ ] **Step 3: Implement `model.py`**

```python
# src/enforce_cpg/model.py
from dataclasses import dataclass, field

@dataclass(frozen=True)
class Span:
    start_line: int
    start_col: int
    end_line: int
    end_col: int

@dataclass
class Node:
    id: int | None
    kind: str
    name: str
    owner: str
    source_name: str
    file: str
    span: Span
    attrs: dict = field(default_factory=dict)

@dataclass
class Edge:
    src_id: int
    dst_id: int | None
    kind: str
    attrs: dict = field(default_factory=dict)
```

- [ ] **Step 4: Implement `store.py`**

```python
# src/enforce_cpg/store.py
import json
import sqlite3
from pathlib import Path
from .model import Node, Edge, Span

_SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes(
  id INTEGER PRIMARY KEY, kind TEXT, name TEXT, owner TEXT,
  source_name TEXT, file TEXT,
  sl INT, sc INT, el INT, ec INT, attrs TEXT);
CREATE TABLE IF NOT EXISTS edges(
  src_id INT, dst_id INT, kind TEXT, attrs TEXT);
CREATE TABLE IF NOT EXISTS files(
  path TEXT PRIMARY KEY, sha1 TEXT, mtime REAL);
CREATE TABLE IF NOT EXISTS diagnostics(
  file TEXT, kind TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_nodes_name ON nodes(name);
CREATE INDEX IF NOT EXISTS ix_nodes_kind ON nodes(kind);
CREATE INDEX IF NOT EXISTS ix_nodes_owner ON nodes(owner);
CREATE INDEX IF NOT EXISTS ix_edges_src ON edges(src_id);
CREATE INDEX IF NOT EXISTS ix_edges_dst ON edges(dst_id);
CREATE INDEX IF NOT EXISTS ix_edges_kind ON edges(kind);
"""

class Store:
    def __init__(self, path: Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)

    def reset(self) -> None:
        for t in ("nodes", "edges", "files", "diagnostics"):
            self.db.execute(f"DELETE FROM {t}")
        self.db.commit()

    def add_node(self, n: Node) -> int:
        cur = self.db.execute(
            "INSERT INTO nodes(kind,name,owner,source_name,file,sl,sc,el,ec,attrs)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (n.kind, n.name, n.owner, n.source_name, n.file,
             n.span.start_line, n.span.start_col, n.span.end_line, n.span.end_col,
             json.dumps(n.attrs)))
        self.db.commit()
        return cur.lastrowid

    def add_edge(self, e: Edge) -> None:
        self.db.execute("INSERT INTO edges(src_id,dst_id,kind,attrs) VALUES(?,?,?,?)",
                        (e.src_id, e.dst_id, e.kind, json.dumps(e.attrs)))
        self.db.commit()

    def add_diagnostic(self, file: str, kind: str, detail: str) -> None:
        self.db.execute("INSERT INTO diagnostics(file,kind,detail) VALUES(?,?,?)",
                        (file, kind, detail))
        self.db.commit()

    def _row_to_node(self, r) -> Node:
        return Node(r["id"], r["kind"], r["name"], r["owner"], r["source_name"],
                    r["file"], Span(r["sl"], r["sc"], r["el"], r["ec"]),
                    json.loads(r["attrs"]))

    def nodes(self, kind=None, name=None, owner=None) -> list[Node]:
        q, args = "SELECT * FROM nodes WHERE 1=1", []
        for col, val in (("kind", kind), ("name", name), ("owner", owner)):
            if val is not None:
                q += f" AND {col}=?"; args.append(val)
        return [self._row_to_node(r) for r in self.db.execute(q, args)]

    def edges(self, kind=None, src_id=None, dst_id=None) -> list[Edge]:
        q, args = "SELECT * FROM edges WHERE 1=1", []
        for col, val in (("kind", kind), ("src_id", src_id), ("dst_id", dst_id)):
            if val is not None:
                q += f" AND {col}=?"; args.append(val)
        return [Edge(r["src_id"], r["dst_id"], r["kind"], json.loads(r["attrs"]))
                for r in self.db.execute(q, args)]

    def set_file(self, path: str, sha1: str, mtime: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO files(path,sha1,mtime) VALUES(?,?,?)",
                        (path, sha1, mtime))
        self.db.commit()

    def file_sha1(self, path: str) -> str | None:
        r = self.db.execute("SELECT sha1 FROM files WHERE path=?", (path,)).fetchone()
        return r["sha1"] if r else None

    def delete_file_nodes(self, path: str) -> None:
        ids = [r["id"] for r in self.db.execute("SELECT id FROM nodes WHERE file=?", (path,))]
        self.db.execute("DELETE FROM nodes WHERE file=?", (path,))
        for i in ids:
            self.db.execute("DELETE FROM edges WHERE src_id=? OR dst_id=?", (i, i))
        self.db.commit()

    def diagnostics(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM diagnostics")]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_store.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/enforce_cpg/model.py src/enforce_cpg/store.py tests/test_store.py
git commit -m "feat: node/edge model + SQLite store"
```

---

### Task 7: Extract pass (declarations)

**Purpose:** Walk a parsed tree and emit declaration nodes: `class_fragment`, `method_def`, `field`, `enum`, `enum_member`, `global_function`, `typedef`. Uses node-type strings from `docs/grammar-notes.md` (Task 2).

**Files:**
- Create: `src/enforce_cpg/nodetypes.py`, `src/enforce_cpg/extract.py`, `tests/test_extract.py`, and grow `tests/fixtures/mini/`.

**Interfaces:**
- Consumes: `parser.parse` (Task 2), `Node`/`Span` (Task 6), `FileEntry` (Task 5).
- Produces:
  - `nodetypes.NODE_TYPES: dict[str, str|list[str]]` — maps our concepts (`class_decl`, `modded_modifier`, `extends_field`, `method_decl`, `field_decl`, `enum_decl`, `enum_member`, `func_decl`, `typedef_decl`, `param_list`, `return_type`, `identifier`, `call_expr`, `member_expr`, `super_expr`) to the grammar's real node-type/field names committed in `docs/grammar-notes.md`.
  - `extract.extract_file(src: bytes, entry: FileEntry) -> list[Node]` — declaration nodes only (no edges). Each `class_fragment` sets `attrs`: `is_modded`, `extends` (raw base name or `""`), `load_order` (from... see note), `layer`. Each `method_def` sets `attrs`: `signature`, `return_type`, `modifiers` (list incl. `"override"`/`"static"`/`"proto"`/`"private"`/`"protected"` when present), `calls_super` (bool — whether a `super.<same-name>()` appears in its body).

> **Note on load_order:** `extract_file` records `entry.layer` and `entry.source_name` on nodes but does NOT know the source's global `load_order` — that lives on `Source`. The `index.py` orchestrator (Task 8) stamps `attrs["load_order"]` onto each node from its source before storing. Keep extraction free of config knowledge.

- [ ] **Step 1: Build the mini fixture corpus**

Create three files (this fixture is reused by Tasks 9–12):

```
// tests/fixtures/mini/vanilla/3_Game/Animal.c
class Animal
{
    protected int m_Age;
    void Speak() { Print("base"); }
    int GetAge() { return m_Age; }
}
```
```
// tests/fixtures/mini/modA/4_World/Animal.c
modded class Animal
{
    override void Speak() { super.Speak(); Print("A"); }
}
```
```
// tests/fixtures/mini/modB/4_World/Animal.c
modded class Animal
{
    override void Speak() { Print("B — no super!"); }
}
enum Mood { HAPPY, SAD }
```

- [ ] **Step 2: Write the failing test**

```python
# tests/test_extract.py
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
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/test_extract.py -v`
Expected: FAIL — modules missing.

- [ ] **Step 4: Fill `nodetypes.py` from grammar-notes**

Populate `NODE_TYPES` with the real strings recorded in `docs/grammar-notes.md`. Example shape (replace values with the committed real ones):

```python
# src/enforce_cpg/nodetypes.py
# Values MUST match docs/grammar-notes.md (Task 2). Do not guess — copy them.
NODE_TYPES = {
    "class_decl": "class_declaration",
    "modded_modifier": "modded",
    "extends_field": "superclass",
    "method_decl": "method_declaration",
    "field_decl": "field_declaration",
    "enum_decl": "enum_declaration",
    "enum_member": "enumerator",
    "func_decl": "function_declaration",
    "typedef_decl": "typedef_declaration",
    "return_type": "type",
    "identifier": "identifier",
    "call_expr": "call_expression",
    "member_expr": "member_expression",
    "super_expr": "super",
    "modifiers": ["override", "static", "proto", "private", "protected"],
}
```

- [ ] **Step 5: Implement `extract.py`**

Write a tree walker that uses `NODE_TYPES` to find declarations. Structure (adapt field access to grammar-notes):

```python
# src/enforce_cpg/extract.py
from .model import Node, Span
from .nodetypes import NODE_TYPES
from .parser import parse

def _span(n) -> Span:
    return Span(n.start_point[0] + 1, n.start_point[1],
                n.end_point[0] + 1, n.end_point[1])

def _text(n, src: bytes) -> str:
    return src[n.start_byte:n.end_byte].decode("utf-8", "replace")

def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(n.children)

def extract_file(src: bytes, entry) -> list[Node]:
    tree = parse(src)
    out: list[Node] = []
    for n in _walk(tree.root_node):
        if n.type == NODE_TYPES["class_decl"]:
            out.extend(_class_and_members(n, src, entry))
        elif n.type == NODE_TYPES["enum_decl"]:
            out.extend(_enum(n, src, entry))
        elif n.type == NODE_TYPES["func_decl"] and not _inside_class(n):
            out.append(_global_func(n, src, entry))
        elif n.type == NODE_TYPES["typedef_decl"]:
            out.append(_typedef(n, src, entry))
    return out
```

Implement the helpers `_class_and_members`, `_enum`, `_global_func`, `_typedef`, `_inside_class` using the grammar's real field names. `_class_and_members` must:
- read the class name identifier;
- detect `is_modded` (presence of the `modded` modifier node/keyword);
- read `extends` (the superclass field text, or `""`);
- emit the `class_fragment` node (`kind="class_fragment"`, `owner=""`, attrs `is_modded`, `extends`, `layer=entry.layer`);
- for each method decl child: emit `method_def` (`owner=<class name>`, attrs `signature` (raw param-list text), `return_type`, `modifiers` (intersection of leading keyword children with `NODE_TYPES["modifiers"]`), `calls_super` (search the method body for a `super_expr`/`member_expr` whose member name equals the method name));
- for each field decl child: emit `field` (`owner=<class name>`, attrs `type`, `modifiers`).

Set every emitted node's `source_name=entry.source_name`, `file=str(entry.path)`, `span=_span(...)`.

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/test_extract.py -v`
Expected: PASS. If a specific construct won't extract, fix the `NODE_TYPES` mapping or field access against `docs/grammar-notes.md` — do not weaken the assertions.

- [ ] **Step 7: Commit**

```bash
git add src/enforce_cpg/nodetypes.py src/enforce_cpg/extract.py tests/test_extract.py tests/fixtures/mini
git commit -m "feat: extract pass — declaration nodes + mini fixture corpus"
```

---

### Task 8: Index orchestrator + full reindex + find_symbol/get_overview (CLI)

**Files:**
- Create: `src/enforce_cpg/index.py`, `src/enforce_cpg/query.py`, `src/enforce_cpg/cli.py`, `tests/test_cli.py`; grow `tests/test_query.py`.

**Interfaces:**
- Consumes: `Config`/`Source` (T4), `discover` (T5), `extract_file` (T7), `Store` (T6).
- Produces:
  - `index.build_index(cfg: Config, *, full: bool = True) -> dict` — orchestrates discover → extract → stamp `attrs["load_order"]` from each file's source → store nodes; records parse diagnostics; returns `{"files": int, "nodes": int, "diagnostics": int}`. (Edges added in Tasks 9–12; this task stores nodes + runs resolve if present — call `resolve_all(store, cfg)` guarded by `hasattr`.)
  - `query.find_symbol(store, name, kind=None) -> list[dict]` — each `{name, kind, owner, source, file, line, signature}`.
  - `query.get_overview(store, *, file=None, cls=None) -> list[dict]`.
  - `cli.main(argv=None) -> int` — subcommands: `index [--config PATH] [--full]`, `find-symbol NAME [--kind K]`, `overview (--file F | --class C)`, and top-level `--version`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_cli.py
from pathlib import Path
from enforce_cpg import cli

FIX = Path(__file__).parent / "fixtures" / "mini"

def _write_cfg(tmp_path):
    db = tmp_path / "db.sqlite"
    cfg = tmp_path / "cfg.toml"
    cfg.write_text(f'''
[project]
name = "mini"
db_path = "{db}"
[[sources]]
name = "vanilla"
kind = "core"
path = "{FIX / 'vanilla'}"
[[sources]]
name = "modA"
kind = "mod"
path = "{FIX / 'modA'}"
[[sources]]
name = "modB"
kind = "mod"
path = "{FIX / 'modB'}"
''')
    return cfg

def test_index_then_find_symbol(tmp_path, capsys):
    cfg = _write_cfg(tmp_path)
    assert cli.main(["index", "--config", str(cfg), "--full"]) == 0
    assert cli.main(["find-symbol", "Speak", "--config", str(cfg)]) == 0
    out = capsys.readouterr().out
    assert "Speak" in out
    assert "Animal" in out

def test_version_prints_attribution(capsys):
    assert cli.main(["--version"]) == 0
    assert "tommyz4" in capsys.readouterr().out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_cli.py -v`
Expected: FAIL — modules missing.

- [ ] **Step 3: Implement `index.py`**

```python
# src/enforce_cpg/index.py
import hashlib
from .config import Config
from .discovery import discover
from .extract import extract_file
from .store import Store
from .parser import parse

def build_index(cfg: Config, *, full: bool = True) -> dict:
    st = Store(cfg.db_path)
    if full:
        st.reset()
    order = {s.name: s.load_order for s in cfg.sources}
    entries = discover(cfg.sources)
    n_nodes = 0
    for e in entries:
        src = e.path.read_bytes()
        tree = parse(src)
        if tree.root_node.has_error:
            st.add_diagnostic(str(e.path), "parse_error", "tree-sitter ERROR node present")
        try:
            nodes = extract_file(src, e)
        except Exception as ex:  # noqa: BLE001 — never crash the index
            st.add_diagnostic(str(e.path), "extract_error", str(ex))
            continue
        for n in nodes:
            n.attrs["load_order"] = order.get(e.source_name, 0)
            st.add_node(n)
            n_nodes += 1
        st.set_file(str(e.path),
                    hashlib.sha1(src).hexdigest(),
                    e.path.stat().st_mtime)
    try:
        from .resolve import resolve_all
        resolve_all(st, cfg)
    except ImportError:
        pass
    return {"files": len(entries), "nodes": n_nodes,
            "diagnostics": len(st.diagnostics())}
```

- [ ] **Step 4: Implement `query.py` (this task's two functions)**

```python
# src/enforce_cpg/query.py
def _fmt(n) -> dict:
    return {"name": n.name, "kind": n.kind, "owner": n.owner,
            "source": n.source_name, "file": n.file, "line": n.span.start_line,
            "signature": n.attrs.get("signature", "")}

def find_symbol(store, name, kind=None):
    return [_fmt(n) for n in store.nodes(kind=kind, name=name)]

def get_overview(store, *, file=None, cls=None):
    if cls is not None:
        rows = [n for n in store.nodes() if n.owner == cls or
                (n.kind == "class_fragment" and n.name == cls)]
    else:
        rows = [n for n in store.nodes() if n.file == file]
    return [_fmt(n) for n in sorted(rows, key=lambda n: n.span.start_line)]
```

- [ ] **Step 5: Implement `cli.py`**

```python
# src/enforce_cpg/cli.py
import argparse
import json
from pathlib import Path
from . import ATTRIBUTION, __version__
from .config import load_config
from .index import build_index
from .store import Store
from . import query

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="enforce-cpg")
    p.add_argument("--version", action="store_true")
    sub = p.add_subparsers(dest="cmd")

    pi = sub.add_parser("index"); pi.add_argument("--config", default="enforce-cpg.toml")
    pi.add_argument("--full", action="store_true")

    pf = sub.add_parser("find-symbol"); pf.add_argument("name")
    pf.add_argument("--kind"); pf.add_argument("--config", default="enforce-cpg.toml")

    po = sub.add_parser("overview"); po.add_argument("--file"); po.add_argument("--class", dest="cls")
    po.add_argument("--config", default="enforce-cpg.toml")

    args = p.parse_args(argv)
    if args.version:
        print(f"enforce-cpg {__version__}\n{ATTRIBUTION}")
        return 0
    if args.cmd == "index":
        cfg = load_config(Path(args.config))
        print(ATTRIBUTION)
        print(json.dumps(build_index(cfg, full=args.full)))
        return 0
    if args.cmd in ("find-symbol", "overview"):
        cfg = load_config(Path(args.config))
        st = Store(cfg.db_path)
        if args.cmd == "find-symbol":
            print(json.dumps(query.find_symbol(st, args.name, args.kind), indent=2))
        else:
            print(json.dumps(query.get_overview(st, file=args.file, cls=args.cls), indent=2))
        return 0
    p.print_help()
    return 1
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: PASS

- [ ] **Step 7: Update the regression script + run it**

Append to `scripts/regression.sh` an end-to-end smoke: build the mini index into a temp DB and assert `find-symbol Speak` returns non-empty. Run `./scripts/regression.sh`.

- [ ] **Step 8: Commit**

```bash
git add src/enforce_cpg/index.py src/enforce_cpg/query.py src/enforce_cpg/cli.py tests/test_cli.py scripts/regression.sh
git commit -m "feat: index orchestrator + find_symbol/get_overview + CLI"
```

---

### Task 9: Resolve pass — inheritance + type references

**Files:**
- Create: `src/enforce_cpg/resolve.py`, `tests/test_resolve.py`.

**Interfaces:**
- Consumes: `Store` (T6), `Config` (T4).
- Produces:
  - `resolve.resolve_all(store, cfg) -> None` — the master pass. This task implements the inheritance + type-ref portion; Tasks 10 & 12 extend the same function. It re-reads all nodes and (re)creates edges. Idempotent: it first clears edges (`store` gains `clear_edges()` — add it) so re-running is safe.
  - Adds `store.clear_edges() -> None`.
  - `EXTENDS` edges: each `class_fragment` with non-empty `attrs["extends"]` → edge to the base logical class (dst = any `class_fragment` node whose `name` == base; if none, `dst_id=None`, `attrs["raw"]=base`).
  - `REFERENCES_TYPE` edges: for each `field` and `method_def`, resolve `attrs["type"]`/`attrs["return_type"]` names to a `class_fragment`/`enum` node; unresolved → `dst_id=None`, `attrs["raw"]=name`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_resolve.py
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_resolve.py -v`
Expected: FAIL — `resolve` module missing.

- [ ] **Step 3: Add `clear_edges` to `store.py`**

```python
    def clear_edges(self) -> None:
        self.db.execute("DELETE FROM edges")
        self.db.commit()
```

- [ ] **Step 4: Implement `resolve.py` (inheritance + type refs)**

```python
# src/enforce_cpg/resolve.py
from .model import Edge

def _index_classes(store):
    idx = {}
    for n in store.nodes(kind="class_fragment"):
        idx.setdefault(n.name, []).append(n)
    return idx

def resolve_all(store, cfg) -> None:
    store.clear_edges()
    classes = _index_classes(store)
    enums = {n.name: n for n in store.nodes(kind="enum")}

    # DECLARES: class_fragment -> its members (same file, owner==class name)
    frags_by_file = {}
    for f in store.nodes(kind="class_fragment"):
        frags_by_file.setdefault((f.file, f.name), f)
    for m in store.nodes():
        if m.owner and (m.file, m.owner) in frags_by_file:
            store.add_edge(Edge(frags_by_file[(m.file, m.owner)].id, m.id, "DECLARES", {}))

    # EXTENDS
    for frag in store.nodes(kind="class_fragment"):
        base = frag.attrs.get("extends") or ""
        if base:
            dst = classes.get(base)
            store.add_edge(Edge(frag.id, dst[0].id if dst else None,
                                "EXTENDS", {} if dst else {"raw": base}))

    # REFERENCES_TYPE
    def _ref(node, typename):
        if not typename:
            return
        target = classes.get(typename) or ([enums[typename]] if typename in enums else None)
        store.add_edge(Edge(node.id, target[0].id if target else None,
                            "REFERENCES_TYPE", {} if target else {"raw": typename}))
    for fld in store.nodes(kind="field"):
        _ref(fld, fld.attrs.get("type", ""))
    for meth in store.nodes(kind="method_def"):
        _ref(meth, meth.attrs.get("return_type", ""))
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_resolve.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/enforce_cpg/resolve.py src/enforce_cpg/store.py tests/test_resolve.py
git commit -m "feat: resolve pass — DECLARES/EXTENDS/REFERENCES_TYPE edges"
```

---

### Task 10: Call edges + find_references + find_callers

**Files:**
- Modify: `src/enforce_cpg/extract.py` (emit call-site info), `src/enforce_cpg/resolve.py` (CALLS edges), `src/enforce_cpg/query.py` (two functions). Test: grow `tests/test_query.py`.

**Interfaces:**
- Produces:
  - Extraction now records, per `method_def`, `attrs["calls"]: list[str]` — the called method/function names found in its body (member-expression method names + bare global-call identifiers), from the grammar's `call_expr`/`member_expr` nodes.
  - `resolve_all` adds `CALLS` edges: `method_def` → target `method_def` (match by method name across any class) or `global_function`; ambiguous name with multiple targets → one edge per target; no target → `dst_id=None`, `attrs["raw"]=name`.
  - `query.find_references(store, name, kind=None) -> list[dict]` — every node/edge site referencing `name`: reference edges whose resolved dst node has that name, plus unresolved edges whose `attrs["raw"]==name`. Each row `{file, line, via, from}`.
  - `query.find_callers(store, cls, method, depth=1) -> list[dict]` — transitive callers up to `depth`, each `{caller_class, caller_method, file, line, distance}`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_query.py  (append)
from pathlib import Path
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index
from enforce_cpg.store import Store
from enforce_cpg import query

FIX = Path(__file__).parent / "fixtures" / "mini"

def _cfg(tmp_path, extra=""):
    db = tmp_path / "db.sqlite"; c = tmp_path / "c.toml"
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_query.py -v`
Expected: FAIL — `find_callers` missing / no CALLS edges.

- [ ] **Step 3: Extend extraction to record call names**

In `_class_and_members`, when building each `method_def`, walk the method body for `NODE_TYPES["call_expr"]` nodes; for each, extract the called name (member-expression's member identifier, or a bare identifier for global calls). Store the de-duplicated list as `attrs["calls"]`.

- [ ] **Step 4: Extend `resolve_all` with CALLS edges**

```python
    # append inside resolve_all, after REFERENCES_TYPE
    methods_by_name = {}
    for m in store.nodes(kind="method_def"):
        methods_by_name.setdefault(m.name, []).append(m)
    funcs_by_name = {f.name: f for f in store.nodes(kind="global_function")}
    for caller in store.nodes(kind="method_def"):
        for callee in caller.attrs.get("calls", []):
            targets = methods_by_name.get(callee) or (
                [funcs_by_name[callee]] if callee in funcs_by_name else [])
            if targets:
                for t in targets:
                    store.add_edge(Edge(caller.id, t.id, "CALLS", {"name": callee}))
            else:
                store.add_edge(Edge(caller.id, None, "CALLS", {"raw": callee}))
```

- [ ] **Step 5: Implement `find_references` and `find_callers` in `query.py`**

```python
def find_references(store, name, kind=None):
    by_id = {n.id: n for n in store.nodes()}
    rows = []
    for e in store.edges():
        raw = e.attrs.get("raw") or e.attrs.get("name")
        dst = by_id.get(e.dst_id)
        hit = (dst and dst.name == name) or raw == name
        if not hit:
            continue
        src = by_id.get(e.src_id)
        if src:
            rows.append({"file": src.file, "line": src.span.start_line,
                         "via": e.kind, "from": f"{src.owner}::{src.name}".strip(":")})
    return rows

def find_callers(store, cls, method, depth=1):
    by_id = {n.id: n for n in store.nodes()}
    targets = [n for n in store.nodes(kind="method_def")
               if n.name == method and n.owner == cls]
    seen, frontier, out = set(), targets, []
    for dist in range(1, depth + 1):
        callers = []
        tgt_ids = {t.id for t in frontier}
        for e in store.edges(kind="CALLS"):
            if e.dst_id in tgt_ids and e.src_id not in seen:
                c = by_id[e.src_id]; seen.add(c.id); callers.append(c)
                out.append({"caller_class": c.owner, "caller_method": c.name,
                            "file": c.file, "line": c.span.start_line, "distance": dist})
        frontier = callers
        if not frontier:
            break
    return out
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/test_query.py -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add src/enforce_cpg/extract.py src/enforce_cpg/resolve.py src/enforce_cpg/query.py tests/test_query.py
git commit -m "feat: CALLS edges + find_references + find_callers"
```

---

### Task 11: get_inheritance + impact_of_change

**Files:**
- Modify: `src/enforce_cpg/query.py`. Test: grow `tests/test_query.py`.

**Interfaces:**
- Produces:
  - `query.get_inheritance(store, cls, method=None) -> dict` — `{"ancestors": [...], "descendants": [...]}` (class names, transitive via `EXTENDS`). If `method` given, also `{"overrides": [...]}` — every `method_def` named `method` on `cls` or any descendant, each `{class, source, file, line}`.
  - `query.impact_of_change(store, cls, member) -> dict` — `{"callers": [...], "type_refs": [...]}`: transitive `find_callers(store, cls, member, depth=999)` plus every `REFERENCES_TYPE` edge pointing at `cls`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_query.py  (append)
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_query.py -v`
Expected: FAIL — functions missing.

- [ ] **Step 3: Implement**

```python
def _ancestors(store, cls):
    frags = {n.name: n for n in store.nodes(kind="class_fragment")}
    out, cur = [], cls
    seen = set()
    while cur in frags and cur not in seen:
        seen.add(cur)
        base = frags[cur].attrs.get("extends") or ""
        if not base:
            break
        out.append(base); cur = base
    return out

def _descendants(store, cls):
    children = {}
    for f in store.nodes(kind="class_fragment"):
        base = f.attrs.get("extends") or ""
        if base:
            children.setdefault(base, set()).add(f.name)
    out, stack = [], [cls]
    while stack:
        cur = stack.pop()
        for ch in sorted(children.get(cur, [])):
            if ch not in out:
                out.append(ch); stack.append(ch)
    return out

def get_inheritance(store, cls, method=None):
    result = {"ancestors": _ancestors(store, cls),
              "descendants": _descendants(store, cls)}
    if method is not None:
        scope = {cls, *result["descendants"]}
        result["overrides"] = [
            {"class": m.owner, "source": m.source_name,
             "file": m.file, "line": m.span.start_line}
            for m in store.nodes(kind="method_def")
            if m.name == method and m.owner in scope]
    return result

def impact_of_change(store, cls, member):
    by_id = {n.id: n for n in store.nodes()}
    callers = find_callers(store, cls, member, depth=999)
    type_refs = []
    for e in store.edges(kind="REFERENCES_TYPE"):
        dst = by_id.get(e.dst_id)
        if dst and dst.name == cls:
            src = by_id.get(e.src_id)
            if src:
                type_refs.append({"file": src.file, "line": src.span.start_line,
                                  "from": f"{src.owner}::{src.name}".strip(":")})
    return {"callers": callers, "type_refs": type_refs}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_query.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/enforce_cpg/query.py tests/test_query.py
git commit -m "feat: get_inheritance + impact_of_change"
```

---

### Task 12: Override engine — resolve_method (headline feature)

**Files:**
- Modify: `src/enforce_cpg/resolve.py` (OVERRIDES + SUPER_CALL edges), `src/enforce_cpg/query.py` (`resolve_method`). Create: `tests/test_override.py`.

**Interfaces:**
- Produces:
  - `resolve.override_stack(store, cls, method) -> list[Node]` — all `method_def`s for `(cls, method)` ordered by effective load order: **non-modded fragment(s) first (base), then modded layers by `attrs["load_order"]` ascending, then `attrs["layer"]` as tiebreak.**
  - `resolve_all` adds, per logical `(cls, method)` with ≥2 defs: `OVERRIDES` edge from each entry to its immediate predecessor, and `SUPER_CALL` edge from an entry to its predecessor **iff** that entry's `attrs["calls_super"]` is True.
  - `query.resolve_method(store, cls, method) -> dict` — `{"stack": [...], "cut_chains": [...]}`. `stack` entries: `{order, class, source, load_order, layer, file, line, calls_super, is_base}`. `cut_chains`: for each non-base entry with `calls_super == False`, `{class, source, file, line, note}` explaining every earlier layer is disabled at runtime.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_override.py
from pathlib import Path
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index
from enforce_cpg.store import Store
from enforce_cpg import query

FIX = Path(__file__).parent / "fixtures" / "mini"

def _cfg(tmp_path):
    db = tmp_path / "db.sqlite"; c = tmp_path / "c.toml"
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_override.py -v`
Expected: FAIL — `resolve_method` missing.

- [ ] **Step 3: Implement `override_stack` + edges in `resolve.py`**

```python
# src/enforce_cpg/resolve.py  (add)
def override_stack(store, cls, method):
    defs = [m for m in store.nodes(kind="method_def")
            if m.name == method and m.owner == cls]
    def key(m):
        modded = bool(m.attrs.get("is_modded_owner", not _is_base_def(store, m)))
        return (1 if modded else 0,
                m.attrs.get("load_order", 0),
                m.attrs.get("layer", 0))
    return sorted(defs, key=key)

def _is_base_def(store, method_node):
    # a def is "base" if its owning class_fragment (same file+name) is not modded
    for f in store.nodes(kind="class_fragment"):
        if f.file == method_node.file and f.name == method_node.owner:
            return not f.attrs.get("is_modded", False)
    return True
```

Then append to `resolve_all` (after CALLS): for every distinct `(owner, name)` among `method_def`s, compute `override_stack`; if length ≥ 2, add `OVERRIDES` edges (each→predecessor) and `SUPER_CALL` edges where `calls_super` is True.

> **Efficiency note:** `_is_base_def` scanning all fragments per method is O(n²). For the mini corpus it's fine; when wiring `resolve_all`, precompute a `{(file, class_name): is_modded}` dict once and pass base-ness into the sort key. Keep the public `override_stack(store, cls, method)` signature.

- [ ] **Step 4: Implement `resolve_method` in `query.py`**

```python
def resolve_method(store, cls, method):
    from .resolve import override_stack, _is_base_def
    stack_nodes = override_stack(store, cls, method)
    stack, cut = [], []
    for i, m in enumerate(stack_nodes):
        is_base = _is_base_def(store, m)
        entry = {"order": i, "class": m.owner, "source": m.source_name,
                 "load_order": m.attrs.get("load_order", 0),
                 "layer": m.attrs.get("layer", 0),
                 "file": m.file, "line": m.span.start_line,
                 "calls_super": bool(m.attrs.get("calls_super", False)),
                 "is_base": is_base}
        stack.append(entry)
        if not is_base and not entry["calls_super"]:
            cut.append({"class": m.owner, "source": m.source_name, "file": m.file,
                        "line": m.span.start_line,
                        "note": "overrides without super — every earlier layer "
                                "is disabled at runtime"})
    return {"stack": stack, "cut_chains": cut}
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_override.py -v`
Expected: PASS

- [ ] **Step 6: Update regression script (override smoke) + run full suite**

Append to `scripts/regression.sh` an assertion that `resolve_method Animal Speak` on the mini corpus reports the `modB` cut chain. Run `./scripts/regression.sh`.

- [ ] **Step 7: Commit**

```bash
git add src/enforce_cpg/resolve.py src/enforce_cpg/query.py tests/test_override.py scripts/regression.sh
git commit -m "feat: override engine — resolve_method with load-order stack + cut-chain detection"
```

---

### Task 13: Incremental reindex

**Files:**
- Modify: `src/enforce_cpg/index.py`, `src/enforce_cpg/cli.py`. Test: `tests/test_incremental.py`.

**Interfaces:**
- Produces: `build_index(cfg, full=False)` re-hashes each discovered file; for unchanged files (`store.file_sha1 == sha1`) it skips reparse/re-extract but keeps existing nodes; for changed/new files it calls `store.delete_file_nodes(path)` then re-extracts; then always re-runs `resolve_all` (edges rebuilt from scratch — cheap, avoids stale links). Returns the same dict plus `{"reparsed": int, "skipped": int}`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_incremental.py
from pathlib import Path
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index
from enforce_cpg.store import Store

FIX = Path(__file__).parent / "fixtures" / "mini"

def _cfg(tmp_path):
    db = tmp_path / "db.sqlite"; c = tmp_path / "c.toml"
    c.write_text(f'''
[project]
name="mini"
db_path="{db}"
[[sources]]
name="vanilla"
kind="core"
path="{FIX/'vanilla'}"
''')
    return load_config(c)

def test_incremental_skips_unchanged(tmp_path):
    cfg = _cfg(tmp_path)
    build_index(cfg, full=True)
    stats = build_index(cfg, full=False)
    assert stats["skipped"] >= 1
    assert stats["reparsed"] == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_incremental.py -v`
Expected: FAIL — no `skipped`/`reparsed` keys.

- [ ] **Step 3: Implement incremental path in `index.py`**

Refactor `build_index`: when `full` is False, do not `reset()`; per file, compare `hashlib.sha1(src).hexdigest()` to `store.file_sha1(str(path))`. If equal → `skipped += 1`, continue. Else → `store.delete_file_nodes(path)`, extract, store nodes, `store.set_file(...)`, `reparsed += 1`. After the loop, always `resolve_all`. Return dict augmented with `reparsed`/`skipped`.

- [ ] **Step 4: Wire CLI `reindex`**

Add a `reindex` subcommand to `cli.py` (`--config`, `--full`) that calls `build_index` and prints the stats JSON (with the attribution banner line first).

- [ ] **Step 5: Run test to verify it passes**

Run: `uv run pytest tests/test_incremental.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/enforce_cpg/index.py src/enforce_cpg/cli.py tests/test_incremental.py
git commit -m "feat: incremental reindex (hash-skip unchanged, full re-resolve)"
```

---

### Task 14: MCP server (8 tools over stdio) + startup attribution

**Files:**
- Create: `src/enforce_cpg/mcp_server.py`, `tests/test_mcp_server.py`.

**Interfaces:**
- Consumes: every `query.*` function; `build_index`; `load_config`; `Store`.
- Produces: `mcp_server.build_server(cfg_path: Path)` returning a configured MCP `Server` with 8 tools (`reindex`, `find_symbol`, `find_references`, `find_callers`, `resolve_method`, `get_inheritance`, `impact_of_change`, `get_overview`), each returning JSON text content, each degrading to `{"results": [], "note": ...}` on miss (never raises). `mcp_server.main()` — entry point: prints `ATTRIBUTION` to **stderr**, loads config (default `enforce-cpg.toml`, override via `ENFORCE_CPG_CONFIG`), opens the store, runs stdio transport. Tool handlers are thin wrappers registered via the MCP SDK; keep the tool→query mapping in one dict so it stays auditable.

- [ ] **Step 1: Write the failing test**

Test the tool-dispatch layer directly (transport-free) so it runs fast and deterministically.

```python
# tests/test_mcp_server.py
import json
from pathlib import Path
from enforce_cpg.config import load_config
from enforce_cpg.index import build_index
from enforce_cpg import mcp_server

FIX = Path(__file__).parent / "fixtures" / "mini"

def _cfg(tmp_path):
    db = tmp_path / "db.sqlite"; c = tmp_path / "c.toml"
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
    return c

def test_dispatch_resolve_method(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("resolve_method", {"cls": "Animal", "method": "Speak"}))
    assert [e["source"] for e in out["stack"]] == ["vanilla", "modA", "modB"]

def test_unknown_symbol_degrades(tmp_path):
    cfg_path = _cfg(tmp_path)
    build_index(load_config(cfg_path), full=True)
    disp = mcp_server.Dispatcher(cfg_path)
    out = json.loads(disp.call("find_symbol", {"name": "Nope"}))
    assert out == [] or out.get("results") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_mcp_server.py -v`
Expected: FAIL — module/`Dispatcher` missing.

- [ ] **Step 3: Implement the `Dispatcher` + MCP wiring**

```python
# src/enforce_cpg/mcp_server.py
import json
import os
import sys
from pathlib import Path
from . import ATTRIBUTION
from .config import load_config
from .index import build_index
from .store import Store
from . import query

class Dispatcher:
    def __init__(self, cfg_path: Path):
        self.cfg = load_config(Path(cfg_path))
        self.store = Store(self.cfg.db_path)

    def call(self, tool: str, args: dict) -> str:
        try:
            if tool == "reindex":
                return json.dumps(build_index(self.cfg, full=args.get("full", False)))
            if tool == "find_symbol":
                return json.dumps(query.find_symbol(self.store, args["name"], args.get("kind")))
            if tool == "find_references":
                return json.dumps(query.find_references(self.store, args["name"], args.get("kind")))
            if tool == "find_callers":
                return json.dumps(query.find_callers(self.store, args["cls"], args["method"],
                                                     args.get("depth", 1)))
            if tool == "resolve_method":
                return json.dumps(query.resolve_method(self.store, args["cls"], args["method"]))
            if tool == "get_inheritance":
                return json.dumps(query.get_inheritance(self.store, args["cls"], args.get("method")))
            if tool == "impact_of_change":
                return json.dumps(query.impact_of_change(self.store, args["cls"], args["member"]))
            if tool == "get_overview":
                return json.dumps(query.get_overview(self.store, file=args.get("file"),
                                                     cls=args.get("cls")))
            return json.dumps({"results": [], "note": f"unknown tool {tool}"})
        except KeyError as e:
            return json.dumps({"results": [], "note": f"missing arg {e}"})
        except Exception as e:  # noqa: BLE001 — tools never crash the server
            return json.dumps({"results": [], "note": f"error: {e}"})

def main() -> int:
    print(ATTRIBUTION, file=sys.stderr)
    cfg_path = os.environ.get("ENFORCE_CPG_CONFIG", "enforce-cpg.toml")
    disp = Dispatcher(Path(cfg_path))
    _run_stdio(disp)  # registers the 8 tools with the MCP SDK Server and serves stdio
    return 0
```

Implement `_run_stdio(disp)` using the `mcp` SDK: create a `Server("enforce-cpg")`, register 8 `@server.call_tool()`-style handlers that forward `(name, arguments)` to `disp.call(...)` and wrap the string in a text content block, advertise each tool's input schema, and run the stdio transport. Put the attribution line in the server's `serverInfo`/instructions so it is exposed over the protocol, not just stderr.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_mcp_server.py -v`
Expected: PASS

- [ ] **Step 5: Manual MCP smoke (documented, not automated)**

Register with Claude Code (`claude mcp add enforce-cpg -- uvx --from . enforce-cpg-mcp`), confirm the 8 tools list and `resolve_method` returns the mini stack. Record the exact command in README (Task 15).

- [ ] **Step 6: Commit**

```bash
git add src/enforce_cpg/mcp_server.py tests/test_mcp_server.py
git commit -m "feat: stdio MCP server exposing 8 tools + startup attribution"
```

---

### Task 15: AAL packaging, README, CI, real-corpus smoke

**Files:**
- Create: `LICENSE`, `NOTICE`, `README.md`, `MANIFEST.in`, `.github/workflows/ci.yml`, `tests/test_attribution_artifacts.py`.

**Interfaces:**
- Produces: complete AAL packaging per the Global Constraints; a test that guards the attribution artifacts so they can't silently regress.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_attribution_artifacts.py
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def test_license_is_aal():
    txt = (ROOT / "LICENSE").read_text()
    assert "Attribution Assurance License" in txt
    assert "tommyz4" in txt

def test_notice_has_attribution():
    txt = (ROOT / "NOTICE").read_text()
    assert "enforce-cpg — © 2026 tommyz4 — https://github.com/tommyz4/enforce-cpg" in txt

def test_no_other_license_named():
    for name in ("README.md", "pyproject.toml"):
        t = (ROOT / name).read_text()
        for banned in ("MIT License", "Apache License", "GPL", "BSD"):
            assert banned not in t, f"{banned} found in {name}"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_attribution_artifacts.py -v`
Expected: FAIL — LICENSE/NOTICE missing.

- [ ] **Step 3: Create `LICENSE`**

Paste the full official Attribution Assurance License text. Fill its attribution clause with: `Copyright (c) 2026 tommyz4`, author `tommyz4`, and URL `https://github.com/tommyz4/enforce-cpg`. Do not paraphrase the license body.

- [ ] **Step 4: Create `NOTICE`**

```
enforce-cpg
Copyright (c) 2026 tommyz4
https://github.com/tommyz4/enforce-cpg

This product includes software developed by tommyz4.
Licensed under the Attribution Assurance License (AAL).

Attribution Notice (must be displayed per AAL clause):
  enforce-cpg — © 2026 tommyz4 — https://github.com/tommyz4/enforce-cpg
```

- [ ] **Step 5: Create `MANIFEST.in` + bundle in wheel**

```
# MANIFEST.in
include LICENSE
include NOTICE
include README.md
```
In `pyproject.toml` add under `[tool.hatch.build]`: `include = ["src/enforce_cpg", "LICENSE", "NOTICE"]` (or the hatchling `force-include` equivalent) so both artifacts land in the wheel, not just the sdist.

- [ ] **Step 6: Write `README.md`**

Include: what it is; install (`uvx`); `enforce-cpg.toml` example (with the load-order warning); the 8 tools table; the Claude Code MCP registration command from Task 14; a **License** section stating **Attribution Assurance License (AAL)** and reproducing the attribution notice; a link to `LICENSE`/`NOTICE`. No other license named anywhere.

- [ ] **Step 7: CI workflow**

```yaml
# .github/workflows/ci.yml
name: ci
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv python install 3.12
      - run: uv sync --dev
      - run: uv run ruff check src tests
      - run: uv run pytest -v
```

- [ ] **Step 8: Run the full suite + real-corpus smoke**

Run: `./scripts/regression.sh`. Then run the integration smoke against the real corpus: build an index over `/home/tz/AURA` + `/home/tz/mods_src` via a temp config and assert it completes with zero unhandled exceptions and non-zero node count. (Dispatch as a subagent with `Bash timeout: 600000`.)

- [ ] **Step 9: Commit**

```bash
git add LICENSE NOTICE README.md MANIFEST.in .github/workflows/ci.yml tests/test_attribution_artifacts.py pyproject.toml
git commit -m "feat: AAL packaging (LICENSE/NOTICE/README), artifact bundling, CI, attribution guard test"
```

---

## Self-Review

**Spec coverage:**
- Broad code-intel (nav + override + inheritance + call/impact) → Tasks 8, 10, 11, 12. ✅
- Corpus mods + vanilla → Tasks 3 (vanilla extract), 5 (discovery), 15 (real-corpus smoke). ✅
- Python/uvx → Tasks 1, 15. ✅
- tree-sitter-enforce (Approach A) + grammar gate + fallback decision → Task 2. ✅
- Fragment/override-stack model + load-order-from-config + cut-chain → Tasks 6, 7, 12. ✅
- 8 MCP tools → Tasks 8/10/11/12 (query fns) + 14 (server). ✅
- Config shape → Task 4. ✅
- SQLite + incremental + diagnostics → Tasks 6, 8, 13. ✅
- Honest degradation (unresolved kept, never crash) → Tasks 8 (index try/except + diagnostics), 9/10 (unresolved edges), 14 (dispatch guard). ✅
- Testing: golden units, mini fixture, real-corpus smoke, regression script, 600000ms subagent timeout → Tasks 7–12, 15, Global Constraints. ✅
- AAL only + NOTICE + metadata + release-artifact bundling + entry-point visible attribution → Tasks 1 (metadata/ATTRIBUTION), 8/13 (CLI banner), 14 (MCP stderr+serverInfo), 15 (LICENSE/NOTICE/README/MANIFEST/guard test). ✅

**Placeholder scan:** Grammar-dependent node-type strings are deliberately deferred to `docs/grammar-notes.md` (Task 2) and consumed via `nodetypes.NODE_TYPES` — this is a real ordered dependency, not a placeholder; every task that needs them names the exact concepts to map. No "TBD"/"handle edge cases"/"similar to Task N" left in.

**Type consistency:** `Node`/`Edge`/`Span`/`Source`/`Config`/`FileEntry` defined once (Tasks 4–6) and used with consistent fields throughout. `override_stack(store, cls, method)` and `_is_base_def(store, node)` signatures are stable between Tasks 12 and their `query.resolve_method` consumer. `build_index(cfg, *, full)` return-dict keys are additive across Tasks 8/13. Query functions all take `store` first.

## Open Risks

1. **Grammar node names** — the single biggest unknown; Task 2 gates it before anything is built on it.
2. **tree-sitter-enforce packaging** — if no PyPI wheel, Task 2 Step 1 vendors a build; may need `tree-sitter` CLI at build time. Document in `grammar-notes.md`.
3. **Call resolution ambiguity** — name-based `CALLS` matching over-links methods sharing a name across unrelated classes. Acceptable for v1 (over-inclusive callers beat missed callers for impact analysis); tighten with receiver-type inference later if needed.
