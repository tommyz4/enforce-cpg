# Grammar notes — tree-sitter-enforce

_enforce-cpg — © 2026 tommyz4 — https://github.com/tommyz4/enforce-cpg (AAL)_

Task 2 output: how the Enforce grammar is loaded, the corpus parse-coverage
verdict, and the **authoritative node-type map**. Every later extraction /
resolution task reads its node-type strings from the table below. The strings
here were **observed from real parsed trees** (not guessed) using
`tree-sitter-enforce` at the pinned commit noted below.

## 1. Grammar-loading approach (chosen: git dependency / Option A)

`tree-sitter-enforce` is **not on PyPI**. The upstream repo
(`https://github.com/simonvic/tree-sitter-enforce`) ships everything needed to
build a Python wheel from source:

- a **pre-generated** `src/parser.c` (no `tree-sitter generate` / Node CLI
  needed at install time),
- **no external scanner** (no `src/scanner.c` / `scanner.cc`; grammar has no
  `externals`),
- a complete Python binding (`bindings/python/tree_sitter_enforce/`) whose
  `_binding.language()` returns a `PyCapsule` tagged `"tree_sitter.Language"`,
- a `pyproject.toml` + `setup.py` (setuptools) that compiles
  `binding.c` + `src/parser.c` into the `_binding` C extension.

So the **most reproducible path** is a git dependency — `uv`/`pip` builds the
extension from source with the system C compiler. No vendored build script is
required. Added via:

```bash
uv add "tree-sitter-enforce @ git+https://github.com/simonvic/tree-sitter-enforce"
```

`uv` pins the exact commit in `uv.lock`. At the time of writing that is:

- **`tree-sitter-enforce` commit `d222ea5d2f047e67a16234237cfc1c8489aac2fb`** (version `0.4.0`)
- Grammar **ABI/`LANGUAGE_VERSION` = 15**
- `tree-sitter` core resolves to **0.26.0** (supports ABI 15 — verified working)

The wrapper (`src/enforce_cpg/parser.py`) loads it exactly as the brief's
Step 4 sketch: `Language(tree_sitter_enforce.language())`. The binding's public
entrypoint is `language()` (re-exported from `_binding`), matching the brief.

### Reproducing / upgrading the grammar

`uv sync` rebuilds it from the locked commit. To move the pin, re-run the
`uv add` line above (optionally with `@<ref>`), then re-run the coverage gate
(§2) and re-verify the node-type map (§3) — node-type strings can change across
grammar versions.

Toolchain confirmed present in this env (used by the source build): Node 20 +
npm/npx, `gcc`/`cc` 15, `git`. The Node CLI is **not** exercised by the
install because `parser.c` is committed pre-generated; it would only be needed
if regenerating the grammar from `grammar.js`.

## 2. Corpus parse-coverage verdict — GATE PASSED

Probe: `scripts/parse_coverage.py` over the three real Enforce trees
`/home/tz/mods_src /home/tz/AURA /home/tz/aura_pdrive`.

Raw script output (all `*.c` under the roots):

```
OK=572 ERR=48 total=620 rate=92.258%
```

**18 of the 48 "failures" are not Enforce Script at all** — they are genuine
C-language sources living inside Python virtualenvs under `/home/tz/AURA`
(`numpy`, `websockets`, `greenlet` C extensions in `.venv/site-packages/…`).
The `.c` extension collides with Enforce's; those files *should* fail an
Enforce grammar. Excluding `.venv` / `site-packages` / `node_modules`:

```
ENFORCE-ONLY: OK=572 ERR=30 total=602 rate=95.017%
```

**95.02% ≥ 90% → gate PASSED. Approach A is viable. Proceeded to Step 8.**

### Failure catalog (all 30 real failures)

The 30 failures are **10 unique source files**, each present in 3 duplicate
copies of the same mod (`A6_ODOL_WS`, `A6_FINAL`, `A6_Weapons`):

| count | representative file |
|------:|---------------------|
| 3× | `.../SingleUse/ActionToggleBipod.c` |
| 3× | `.../SingleUse/ActionTurnOnWeaponRightLight.c` |
| 3× | `.../SingleUse/ActionTurnOnWeaponLeftLight.c` |
| 3× | `.../SingleUse/ActionTurnOnWeaponTopLight.c` |
| 3× | `.../SingleUse/ActionTurnOffWeaponLeftLight.c` |
| 3× | `.../SingleUse/ActionTurnOffWeaponRightLight.c` |
| 3× | `.../SingleUse/ActionTurnOffWeaponLightTop.c` |
| 3× | `.../SingleUse/ActionToggleLightLeftIR.c` |
| 3× | `.../SingleUse/ActionToggleLightRightIR.c` |
| 3× | `.../SingleUse/ActionToggleLightTopIR.c` |

**Single root cause (100% of failures):** a brace-less single-statement
method body, e.g.

```c
override typename GetInputType() return A6BipodActionInput;
```

Enforce allows `return <expr>;` directly as a function body (no `{ }`). The
grammar expects a block or `;` and emits a `MISSING ;` node at that line. This
is **one exotic, narrowly-localized construct** (the A6 weapon action-input
idiom), **not** a failure in any common construct. Classes, `modded` classes,
methods, fields, enums, calls, `super`, member-access all parse cleanly (they
are exercised across the 572 passing files). This is exactly the
"exotic/rare" profile the gate allows — **not** a clustering in common
constructs that would force the fallback.

_Known limitation for downstream tasks:_ methods written with a brace-less
body will not extract; if this idiom turns out to matter, handle it as a
tolerated-error case rather than reworking the parser.

## 3. Node-type map (observed from real trees)

Concept → grammar node `type` → relevant child **field** name (from
`node.field_name_for_child`). `(anon)` = unnamed token; primitive types are
distinct keyword nodes (`type_void`, `type_int`, `type_string`, …), custom
types are `type_identifier`.

| Our concept | Node `type` | Relevant child / field |
|---|---|---|
| Translation unit (root) | `compilation_unit` | — |
| Class declaration | `decl_class` | name → field **`typename`** (`identifier`); body → field **`body`** (`class_body`) |
| `modded` marker | `class_modifier` (child of `decl_class`) → contains anon token `modded` | presence of `class_modifier` with a `modded` child = modded class |
| Base class (`extends`) | field **`superclass`** on `decl_class` → node `superclass` → field **`typename`** (`identifier`) | also an anon `extends` token; Enforce also accepts `class A : Base` (same `superclass` field) |
| Method / function declaration | `decl_method` (both class methods and top-level functions) | return → field **`return_type`**; name → field **`name`** (`identifier`); body → field **`body`** (`block`) |
| Method modifier (`override`, `proto`, `static`, …) | `method_modifier` (child of `decl_method`) → anon token e.g. `override` | — |
| Parameter list | `formal_parameters` (child of `decl_method`) | — |
| Single parameter | `formal_parameter` | type → field **`type`**; name → field **`name`** (`identifier`) |
| Return type | field **`return_type`** on `decl_method` | value is a type node (see "Type" rows) |
| Member/field variable | `decl_field` (child of `class_body`) | modifier → `field_modifier`; type → field **`type`**; name → field **`name`** |
| Local variable | `decl_variable` (inside a `block`) | type → field **`type`**; name → field **`name`**; initializer → field **`init`** |
| Enum declaration | `decl_enum` | name → field **`typename`** (`identifier`); body → field **`body`** (`enum_body`) |
| Enum member | `enum_member` (child of `enum_body`) | name → field **`name`** (`identifier`); explicit value → field **`value`** (e.g. `literal_int`) |
| Primitive type | `type_void`, `type_int`, `type_string`, `type_bool`, `type_float`, … | keyword node, no children |
| Custom / class type | `type_identifier` | inner child `identifier` holds the name; generics add a `types` field (`array<int>` → `type_identifier` + `types`) |
| `ref` type | `type_ref` | wraps an inner type node (`type_identifier` / primitive) |
| Call / invocation | `invokation` | receiver → field **`instance`** (optional: `super` / `this` / expr); callee → field **`invoked`** (`identifier`); args → `actual_parameters` → `actual_parameter` |
| Member access (non-call) | `member_access` | object → field **`accessed`**; member → field **`member`** (`identifier`) |
| `super` expression | `super` | appears as field **`instance`** of an `invokation` |
| `this` expression | `this` | appears as field **`instance`** of an `invokation` |
| Identifier | `identifier` | leaf; the atom for names everywhere |
| Expression statement | `statement_expression` | wraps an expression (e.g. an `invokation`) + `;` |
| Return statement | `return` | child is the returned expression (or `literal_null`, etc.) |

Notes for extractors:
- **`decl_method` is used for both** class methods and free/top-level
  functions. Disambiguate by parent (`class_body` vs `compilation_unit`).
- Class name uses the field **`typename`** (not `name`) — same field name is
  reused for enum names.
- To detect `modded class X`, look for a `class_modifier` child of
  `decl_class` whose text/child is `modded` (the modifier node wraps the anon
  token).
- Method/field/param **names** use the field `name`; **types** use the field
  `type` / `return_type`. Custom types are `type_identifier` whose inner
  `identifier` is the bare type name.
- `super.Foo()` / `this.Foo()`: the `invokation` node carries the receiver in
  field `instance` (node type `super` / `this`) and the method in field
  `invoked`. A plain `Foo()` call has no `instance` field.
