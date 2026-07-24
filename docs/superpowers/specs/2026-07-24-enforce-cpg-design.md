# enforce-cpg — Design Spec

**Date:** 2026-07-24
**Status:** Approved (brainstorming) — ready for implementation planning
**Author:** tommyz4

## Summary

`enforce-cpg` is a standalone, public, codebase-agnostic **Code Property Graph MCP server for
DayZ Enforce Script**. It gives an AI agent (Claude Code, via MCP) semantic navigation over
Enforce Script codebases — the capability Serena provides for Python/TypeScript but which does
not exist for Enforce (no LSP, so today agents navigate Enforce by grep alone).

Its headline, DayZ-specific capability is **modded-override chain resolution**: understanding how
`modded class` layers stack across mods in load order, what `super.X()` actually resolves to, and
where a chain is silently cut. Plain grep and generic LSPs cannot answer this.

### Scope decisions (locked during brainstorming)

- **Primary job:** broad code-intel — navigation + override resolution + inheritance + call
  graph/impact. Pragmatic modding queries over academic dataflow depth.
- **Corpus:** mods **and** vanilla DayZ core. Vanilla is de-rapified from `Scripts.pbo` (Mikero
  DePboTools) so inheritance/override chains fully resolve to their base classes.
- **Runtime:** Python, distributed via `uvx`/pip (matches author's stack + Serena's install
  pattern; tree-sitter has first-class Python bindings).
- **Parser strategy (Approach A):** load the community
  [`simonvic/tree-sitter-enforce`](https://github.com/simonvic/tree-sitter-enforce) grammar via
  Python bindings, walk the AST ourselves, build the CPG. Fallback (Approach C, hand-rolled parser)
  only if the grammar proves fatally incomplete — decided at Milestone 1.
- **Public project:** new GitHub repo `https://github.com/tommyz4/enforce-cpg`. Ships zero
  AURA-specific code; AURA is merely the first consumer via config.

### Rejected approaches

- **Wrap the Rust `devz-tools/enforce-script-lsp` (Approach B):** LSP protocol cannot express
  modded-override load-order, call-graph, or change-impact — the top-priority features — so we'd
  build that layer anyway atop a less-structured interface, plus ship someone else's binary.
- **Hand-rolled parser (Approach C):** reinvents what tree-sitter-enforce provides; brittle. Kept
  only as the Milestone-1 fallback.

## Licensing & Attribution — Attribution Assurance License (AAL)

**AAL only. No other license anywhere in the repo.** SPDX identifier: `AAL`.

Attribution values:
- **Name:** `tommyz4`
- **Year:** `2026`
- **Repository URL:** `https://github.com/tommyz4/enforce-cpg`

Required artifacts (created at scaffold time, Milestone 6):

1. **`LICENSE`** — full AAL text, fields filled: `Copyright (c) 2026 tommyz4`, attribution
   referencing `tommyz4` and the repo URL.
2. **`NOTICE`** — required attribution block:
   ```
   enforce-cpg
   Copyright (c) 2026 tommyz4
   https://github.com/tommyz4/enforce-cpg

   This product includes software developed by tommyz4.
   Licensed under the Attribution Assurance License (AAL).

   Attribution Notice (must be displayed per AAL clause):
     enforce-cpg — © 2026 tommyz4 — https://github.com/tommyz4/enforce-cpg
   ```
3. **`README.md`** — License section stating AAL + the attribution notice + link to `LICENSE`.
4. **`pyproject.toml` metadata** — `license = "AAL"`, `authors = [{ name = "tommyz4" }]`,
   classifier `License :: OSI Approved :: Attribution Assurance License`; `LICENSE` + `NOTICE`
   bundled into **both** sdist and wheel so attribution rides along in every release artifact.
5. **Visible attribution at user-facing entry points** (AAL's defining requirement — attribution
   must be displayed when the program runs):
   - **CLI:** `enforce-cpg --version` prints
     `enforce-cpg — © 2026 tommyz4 — https://github.com/tommyz4/enforce-cpg (AAL)`; the same line
     appears once in the `index` command banner.
   - **MCP server:** emits that attribution line to stderr on startup and exposes it via the MCP
     `serverInfo`/`--version` path so it is not silently strippable.

Every place the license is named across the repo says **AAL and only AAL**.

## Architecture

New public GitHub project. Package `enforce-cpg`; MCP command `enforce-cpg-mcp`; CLI `enforce-cpg`.
Codebase-agnostic — no AURA specifics in code; the only project-specific input is
`enforce-cpg.toml`.

### Modules (each one focused job)

| Module | One job |
|---|---|
| `config` | Load `enforce-cpg.toml`: ordered source roots + optional vanilla path |
| `discovery` | Walk roots, find `.c` files, tag each with its source + Enforce layer (`1_Core`…`5_Mission`) |
| `parser` | tree-sitter-enforce → AST per file (thin wrapper) |
| `extract` | **Pass 1** — walk AST, emit declaration nodes (classes, methods, fields, enums, funcs) |
| `resolve` | **Pass 2** — link edges once all symbols known: inheritance, calls, type refs, override stacking |
| `store` | SQLite: nodes, edges, files (hashes for incremental), diagnostics |
| `query` | Functions implementing each graph query over SQLite |
| `mcp` | stdio MCP server exposing the tools |
| `cli` | `enforce-cpg index` / `query …` — drive everything without MCP (also how tests run) |

### Data flow

```
config → discover files → parse (tree-sitter)
   → extract pass 1 (declarations)          → store nodes
   → resolve pass 2 (edges + override stacks) → store edges
   → query engine  ←  MCP tools  ←  Claude Code
```

Two-pass split is deliberate: references and override stacking cannot resolve until *every*
declaration across all mods is known. Extraction is purely local (fast, parallelizable per file);
resolution is a global linking step.

## Graph model

Central insight: **a class name is not one node — it is a base declaration plus N `modded`
re-openings that stack in load order.** Model *fragments* and *definition sites*, not just "the
class."

### Node types

| Node | Key fields |
|---|---|
| `source` | name, kind (`core`/`mod`), **load_order** rank (from config) |
| `file` | path, sha1, source, Enforce layer (`1_Core`…`5_Mission`) |
| `class_fragment` | class name, `is_modded` (bool), `extends` (raw base name), file, span, load_order |
| `method_def` | name, owner class, owner fragment, signature, return type, modifiers (`override`/`static`/`proto`/`private`/`protected`), `calls_super` (bool), file, span |
| `field` | name, owner class, type, modifiers, file, span |
| `enum` + `enum_member` | name, owner, value |
| `global_function` | name, signature, return type, file, span |
| `typedef` | alias → target type |

- **Logical class** = all `class_fragment`s sharing a name.
- **Logical method** = all `method_def`s sharing (class name, method name).

### Edge types

| Edge | From → To | Built in |
|---|---|---|
| `EXTENDS` | class_fragment → base class (logical) | resolve |
| `DECLARES` | class_fragment → method_def / field | extract |
| `OVERRIDES` | method_def → the method_def it stacks onto (previous layer) | resolve |
| `SUPER_CALL` | method_def → the method_def its `super.X()` targets | resolve |
| `CALLS` | method_def → method_def / global_function (best-effort) | resolve |
| `REFERENCES_TYPE` | method_def / field → class / enum / typedef | resolve |

### Override-chain resolution (killer query)

For a logical method `(ClassName, MethodName)`:

1. Collect every `method_def` for it across all fragments.
2. Sort by **effective load order**: base declaration first (non-modded fragment, ordered by layer
   number), then each `modded` layer by its source's `load_order` rank, then layer number as
   tiebreak.
3. That ordered list **is** the override stack. `OVERRIDES` edges chain each entry to its
   predecessor.
4. `super.MethodName()` in a modded layer resolves to the **immediately preceding** entry →
   `SUPER_CALL` edge. If a layer doesn't call super, the tool flags the chain is **cut** there (a
   real DayZ gotcha — a mod forgetting `super` silently disables every earlier layer).

**Load order comes from config, not source** — the graph cannot know the `-mod=` launch order on
its own, so `enforce-cpg.toml` lists sources in order (vanilla core = rank 0, then each mod).
Within a source, Enforce layer number is the secondary sort. This makes the answer *this server's*
actual runtime behavior, not a guess.

**Resolution is best-effort and honest:** unresolved type/call/super targets are stored as
`unresolved` with their raw name and surfaced in results — never silently dropped. Enforce's
dynamic dispatch (`GetGame()`, `CallFunction`, string-dispatched methods) cannot always resolve
statically; admitting the blind spot beats faking certainty.

## Configuration — `enforce-cpg.toml`

```toml
[project]
name = "aura"
db_path = ".enforce-cpg/index.db"   # default; gitignore-able

# ORDERED: earlier = loaded first = lower precedence (base).
# This IS your -mod= launch order. Vanilla core goes first.
[[sources]]
name = "vanilla"
kind = "core"
path = "/home/tz/vanilla_scripts"    # de-rapified Scripts.pbo

[[sources]]
name = "AURA"
kind = "mod"
path = "/home/tz/AURA/dayz_mod/Scripts"

# ...more mods in load order
```

The only project-specific input. No AURA anything in code.

## MCP tool surface (8 tools)

| Tool | Input → Output |
|---|---|
| `reindex` | `{full?: bool}` → reparse (incremental by default), report counts + parse-diagnostics |
| `find_symbol` | `{name, kind?}` → definition sites (file:line, source, signature) |
| `find_references` | `{name, kind?}` → all reference sites |
| `find_callers` | `{class, method, depth?}` → transitive callers (call graph up) |
| `resolve_method` | `{class, method}` → **the ordered override stack** + super links + cut-chain warning. The headline tool. |
| `get_inheritance` | `{class}` → ancestors + descendants; `{class, method}` → every override across the hierarchy |
| `impact_of_change` | `{class, method\|field}` → transitive callers + type-reference sites that would break if the signature changes |
| `get_overview` | `{file}` or `{class}` → symbols in a file / members of a class (all fragments) |

Every tool returns structured JSON with `file:line` anchors (clickable) and degrades to
`{results: [], note: "..."}` on a miss — never throws. Results carry `source`/`load_order` so the
answer's originating mod layer is always visible. Each tool has a `enforce-cpg <tool>` CLI mirror —
how tests drive the engine (no MCP transport) and how indexing is sanity-checked by hand.

## Storage & incremental reindex

- **SQLite** at `db_path`. Tables: `sources`, `files`, `nodes`, `edges`, `diagnostics`
  (unparseable files, ERROR spans, unresolved refs — blind spots are queryable, not hidden).
- `files` stores `sha1` + `mtime`. **Incremental reindex:** re-hash files → reparse only changed
  ones → replace their nodes → **re-run the global resolve pass** (cross-file, cheap relative to
  parsing, so always rebuild edges rather than risk a stale link). Full reindex is `--full`.
- **Startup:** MCP server opens the existing DB immediately (queries work at once); a background
  `reindex` refreshes if files changed.

## Error handling & degradation (never crash the index)

| Failure | Behavior |
|---|---|
| File won't parse at all | Log to `diagnostics`, skip file, continue |
| tree-sitter `ERROR` nodes mid-file | Extract every sibling we can, record ERROR span in `diagnostics` |
| Unresolved type/call/super target | Store as `unresolved` with raw name, surface in results |
| Cut override chain (missing `super`) | Warning in `resolve_method` output — a feature, not an error |
| MCP tool miss | Return `{results: [], note}` — never throw |
| Grammar has a fatal gap on real corpus | Caught in Milestone 1 gate before building on it — fallback is Approach C |

## Testing strategy

- **TDD throughout** (red → green).
- **Golden-file unit tests:** tiny Enforce snippets → asserted nodes/edges; cover each node/edge type.
- **Fixture corpus:** a hand-built miniature multi-mod project (vanilla base + 2 mods) exercising
  override stacking, `super` chaining, a deliberately cut chain, and cross-mod inheritance — the
  override resolver's ground truth.
- **Integration smoke test:** run the full indexer against the real AURA corpus — assert it
  completes, crashes zero files, produces sane counts.
- **Runnable regression script committed each increment** (standing preference).
- Any subagent that runs the suite gets a **`timeout: 600000ms`** mandate.

## Milestones (each independently shippable, TDD'd, regression-scripted)

1. **Grammar validation gate** — load `tree-sitter-enforce` via Python bindings, parse the entire
   AURA + mods corpus, measure parse success rate + catalog failures. **Go/no-go for Approach A.**
   Also: de-rapify vanilla `Scripts.pbo` with Mikero into `vanilla_scripts/`.
2. **Extract pass + store** — declarations → SQLite; `find_symbol`, `get_overview`, `reindex` (full).
3. **Resolve pass** — inheritance + calls + type refs; `find_references`, `find_callers`,
   `get_inheritance`, `impact_of_change`.
4. **Override engine** — fragment stacking, `super` links, cut-chain detection; `resolve_method`.
   The headline feature.
5. **MCP server + CLI** — wire all 8 tools over stdio + CLI; startup attribution; incremental reindex.
6. **Packaging & AAL** — `pyproject.toml`, `uvx`/pip entry points, LICENSE/NOTICE/README, artifact
   bundling, CI (lint + pytest), Claude Code MCP install snippet in README.

Milestone 1 is first and cheap by design — it de-risks the entire project before any real building.

## Open items / assumptions

- Repo URL assumed `https://github.com/tommyz4/enforce-cpg` (confirmed with author).
- `tree-sitter-enforce` Python binding path (prebuilt wheel vs build-at-install) to be nailed down
  in Milestone 1 packaging spike.
- Vanilla `Scripts.pbo` source location (DayZ install under Steam) to be located during Milestone 1.
