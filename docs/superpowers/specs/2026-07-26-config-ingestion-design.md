# Config Ingestion — Design

**Date:** 2026-07-26
**Status:** approved (design), not built
**Scope:** Teach enforce-cpg to read DayZ/Arma **config** alongside Enforce script — from PBO
archives, including rapified `config.bin` — and to answer config override questions with the same
resolution-chain model the script layer already provides.

---

## Problem

enforce-cpg models Enforce **script**: classes, methods, override chains. It has no notion of
**config**. `discovery.py` globs `*.c` and nothing else, so config files are not merely unparsed —
they are never discovered.

This produced a real, expensive failure on 2026-07-25 while debugging a DayZ server where no
vanilla seed could be planted. The investigation used enforce-cpg correctly and got clean results:

- `resolve_method(SeedBase, SetActions)` → vanilla only, calls super
- `resolve_method(ActionPlantSeed, ActionCondition)` → two mod overrides, both call super
- `resolve_method(ItemBase, GetQuantity)` → vanilla only
- `audit_overrides()` → no seed-related no-super override

Those results were read as "no mod touches seeds." They only ever proved **no mod touches seed
*methods***. The actual cause was a config file — `StackAndResize\config.cpp` inside
`ALLIN_GEAR.pbo` — rewriting vanilla seed stack sizes. It declares no methods, so it is
structurally invisible to every query the tool offers.

Three compounding gaps:

1. **Never ingested.** The indexed tree held 54 files for that mod, all `.c`. Across 54 mod
   sources there was exactly **one** `config.cpp`.
2. **Silently absent.** `doctor` reports `parse_rate` — files that failed to *parse*. Nothing
   reports files never *discovered*. `parse_rate 0.537` reads as partial coverage when the truth
   was "zero configs, by construction."
3. **Wrong query shape.** A clean `audit_overrides()` cannot be evidence about config, but nothing
   in the tool or its docs says so.

### Why PBO + de-rapify, not text-only

Measured on the live corpus:

| Source | `config.cpp` | `config.bin` |
|---|---|---|
| Inside shipped PBOs | 7 | **80** |
| Pre-extracted trees (`mods_src`-style, DeRap'd) | 726 | 0 |

**~92% of configs inside shipped PBOs are rapified.** A reader that parses only `config.cpp` text
would index under a tenth of the config surface while reporting success — the same coverage
illusion this work exists to remove. (The one file that broke the 2026-07-25 investigation happened
to be in the 8%.) Pre-extracted trees are already de-rapified by external tooling, but requiring
that step means the tool cannot answer questions about a server it is merely pointed at.

## Goals

1. Discover and parse config from PBO archives, both `config.cpp` (text) and `config.bin` (rapified).
2. `resolve_config(cls, property)` — the override chain across sources in load order, with the
   winning value.
3. `audit_configs()` — corpus-wide detection of a later layer **replacing with `=`** an array an
   earlier layer built with **`+=`**.
4. `doctor` reports config coverage per source and **warns when a source has scripts but no configs**.

## Non-goals

- Writing or emitting config (read-only).
- Replacing the Enforce-script path; it is untouched.
- Any AURA-specific paths or assumptions. This stays a general public tool.
- Network access in the default install (SFTP is an opt-in extra).

---

## Architecture

Rapified config is not a different *language* — it is a serialised form of the same structure, and
it preserves the distinction that matters (array assign vs array append). So both readers target
one shared AST and everything downstream is single-path:

```
config.cpp ──► cfgparse.py (recursive descent) ─┐
                                                ├─► ConfigAST ─► extract ─► cfg_class / cfg_property
config.bin ──► derap.py    (binary walker)     ─┘
```

| Module | Change | Responsibility |
|---|---|---|
| `pbo.py` | **NEW** | PBO entry table, `Cprs` decompression, entry extraction |
| `derap.py` | **NEW** | rapified binary → `ConfigAST` |
| `cfgparse.py` | **NEW** | config text → `ConfigAST` |
| `cfgast.py` | **NEW** | the shared `ConfigAST` dataclasses |
| `remote.py` | **NEW, optional** | SFTP source; `paramiko` behind an extra |
| `discovery.py` | modify | also walk `*.pbo` and remote sources; `*.c` behaviour unchanged |
| `nodetypes.py` | modify | add `cfg_class`, `cfg_property` |
| `extract.py` | modify | emit config nodes/edges beside script nodes |
| `resolve.py` | modify | add `resolve_config` |
| `query.py` | modify | add `audit_configs` |
| `doctor.py` | modify | config coverage counters + missing-config warning |
| `mcp_server.py` | modify | expose `resolve_config`, `audit_configs` |

### PBO reading (`pbo.py`)

A PBO is a header of entries — null-terminated path, then five `uint32`
(packing, originalSize, reserved, timestamp, dataSize) — terminated by an empty-name entry, then
data blocks in header order. The first empty-name entry is a properties block whose null-terminated
key/value pairs must be skipped before the real table begins.

- Entries with `packing == 0` are stored raw; `dataSize` is authoritative.
- Entries with the `Cprs` packing magic are LZSS-compressed and must be decompressed.
- **Decompressed output MUST be length- and checksum-verified.** A silently truncated entry
  produces a silently wrong answer, which is the exact failure class this work removes. On
  mismatch, raise — never return partial data.
- Reading is lazy: the entry table is parsed from the file head, and only entries the caller wants
  are seeked to and read. Indexing a 2 GB mod must not read 2 GB.

### De-rapify (`derap.py`)

Rapified configs begin with the magic `\0raP`. The body is a tree of entries whose kinds
distinguish: nested class, scalar value, array, **array append**, extern class reference, and class
delete. The append kind is what makes `+=` recoverable from binary, and it is the reason this
module can feed the same AST as the text parser.

**Version handling is mandatory and strict.** The format has revisions, and the append entry kind
is absent from the oldest. `derap.py` MUST read the version, assert it is one it understands, and
**raise on anything else** rather than guessing an entry layout. A wrong guess yields a confidently
wrong resolution chain, which is worse than no answer. Exact entry-kind numbering must be
established against real fixtures during implementation and recorded in `docs/rapified-notes.md`,
mirroring how `docs/grammar-notes.md` pins observed tree-sitter node types — **do not guess them
from memory.**

### Config text parser (`cfgparse.py`)

A focused recursive-descent parser for the config grammar — deliberately not the Enforce
tree-sitter grammar, which does not model `[] =` / `[] +=` and (verified 2026-07-25) reports
`has_error = False` on input it does not understand.

Constructs: `class X : Y { … };`, `class X;` (extern), `delete X;`, `prop = value;`,
`arr[] = {…};`, `arr[] += {…};`, nested classes, `#include`-free files, `//` and `/* */` comments,
and quoted strings containing braces or semicolons.

## Data model

```
cfg_class    : name, source, load_order, file, line, parent (config inheritance), is_extern, is_delete
cfg_property : name, owner_class, op ("=" | "+="), value (scalar | list), source, load_order, file, line
```

`op` is the field the whole design turns on. It must survive both front-ends identically.

Edges: `cfg_class → parent` (inherits), `cfg_class → cfg_property` (declares).

## Resolution semantics

`resolve_config(cls, property)`:

1. Collect every `cfg_property` for `cls`+`property` across all sources.
2. Order by source `load_order`, then by file order within a source.
3. Resolve config inheritance: a class inherits properties from its config parent, overridden by
   its own declarations.
4. Accumulate in order — `=` **replaces** the accumulated value entirely; `+=` **appends** to it.
5. Return the ordered chain of contributing layers plus the final winning value.

Same return shape as `resolve_method`, so the mental model transfers. An empty chain means the
property is not set anywhere — distinct from "not indexed", which `doctor` reports separately.

## `audit_configs()`

Corpus-wide, the config analogue of `audit_overrides()`. Reports every case where a later layer
assigns an array with `=` to a property that an earlier layer contributed to with `+=` — silently
discarding the earlier layer's entries.

This is the config twin of the no-`super` footgun. It is the mechanism behind `attachments[] +=`
slot work, and a live suspect in the seed-slot attachment failure that motivated this spec.

Output mirrors `audit_overrides`: class, property, the clobbering source and file:line, and the
count of layers discarded.

## Sources

`Source` gains a kind:

- `dir` — existing behaviour, a directory tree (scripts and any loose config text).
- `pbo` — a directory of `.pbo` files, or a single `.pbo`.
- `sftp` — **optional**, an opt-in extra (`pip install enforce-cpg[remote]`). Reads a remote mod
  directory over SFTP. `paramiko` is imported lazily; absence of the extra must degrade to a clear
  configuration error, never an import crash.

**SFTP must be gentle.** Sequential access, bounded concurrent handles, a retry-with-backoff on
dropped connections, and a documented note that it targets live game hosts. During the 2026-07-25
investigation, hand-rolled parallel PBO scanning dropped that host's SFTP connection twice and
later timed it out entirely.

## Coverage reporting

`doctor` gains per source: `scripts`, `cfg_cpp`, `cfg_bin`, `pbos_opened`, `cfg_parse_ok`,
and `cfg_parse_rate`.

New warnings:

- Source has scripts but **zero** configs indexed → warn. This is the signal that was silently
  absent on 2026-07-25.
- Any `config.bin` present but skipped (unsupported format version) → warn with the version, never
  silently ignore.
- A `pbo` source where no PBO could be opened → warn.

## Testing

Synthetic fixtures only — no real mods, no network in CI.

- **`pbo.py`**: a hand-built minimal PBO containing a raw entry and a `Cprs` entry; assert entry
  enumeration, lazy seek/read, correct decompression, and that a corrupted/truncated compressed
  entry **raises** rather than returning partial bytes.
- **`derap.py`**: rapified fixtures covering value, array, **append**, extern, delete, nested
  class; plus an unsupported-version fixture asserting it raises.
- **`cfgparse.py`**: text fixtures for the same constructs, plus comments and strings containing
  `{`, `}` and `;`.
- **Equivalence test (load-bearing):** the same logical config, expressed as text and as rapified
  binary, must produce **identical `ConfigAST`s**. This guards the two-front-ends-one-AST premise
  that the whole design rests on.
- **`resolve_config`**: multi-layer fixtures asserting `=` replaces, `+=` accumulates, inheritance
  applies, and load order decides.
- **`audit_configs`**: a fixture where a later layer `=`-clobbers an earlier `+=`, asserting it is
  reported; and one where it appends, asserting it is not.
- **`doctor`**: asserts the scripts-but-no-configs warning fires, and that a skipped `config.bin`
  is reported rather than dropped.

## Risks

| Risk | Mitigation |
|---|---|
| Rapified entry kinds guessed wrong → confidently wrong chains | assert version; pin observed kinds in `docs/rapified-notes.md` from real fixtures; raise on unknown |
| LZSS bug silently truncates an entry | verify decompressed length + checksum; raise on mismatch |
| Two front-ends drift apart | the equivalence test is mandatory, not optional |
| Scope creep: tool becomes a mod unpacker | read-only; no extraction-to-disk; PBO code confined to `pbo.py` |
| SFTP harms a live host | sequential, bounded, backoff; opt-in extra; documented |
| Config parser mis-handles quoted braces | explicit fixtures |

## Out of scope

De-rapifying to *disk*; writing config; `#include` resolution across PBOs; and modelling config
value *types* beyond scalar/list (values are captured as-is).
