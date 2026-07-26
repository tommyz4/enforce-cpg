# PBO archive notes — Cprs compression

_enforce-cpg — © 2026 tommyz4 — https://github.com/tommyz4/enforce-cpg (AAL)_

Task 1 output: the native PBO entry-table layout and the `Cprs` bank
compression scheme used by `src/enforce_cpg/pbo.py`, established **empirically
against a real reference decompressor**, not guessed from public write-ups.

## 1. Why this had to be established empirically

The task required grounding the `Cprs` decompressor against a genuine
compressed entry. Two obstacles came up during discovery:

- **No real-world `Cprs` entry exists on this machine.** Every PBO reachable
  from this filesystem (858 real, successfully-parsed PBOs across
  `~/mods_src`, `~/uploaded_mods`, `~/AURA/dist`, and a full `find /`
  system-wide sweep) has `packing == 0` (stored) for every entry. Repacking
  test content with Mikero's `MakePbo.exe` (the only packer available, run
  under `wine`) also never produced a `Cprs` entry for any input tried
  (`.dat`, `.sqf`, `.cpp`, `script.c`, a real bundled `.p3d`) — the packer
  either stores the file raw or requires a fully binarized asset (needing the
  Windows-only Bohemia Tools / `Binarize.exe`, not installed here) to even
  attempt it. Bank-level compression appears to be effectively vestigial in
  the modern DayZ/Arma toolchain.
- So the fixture in `tests/fixtures/` is a **hand-synthesized** `Cprs` entry,
  not extracted from anyone's mod — see §4.

## 2. How the format was actually determined

`~/.local/depbo/depbo-tools-0.10.02/` contains a **native Linux build** of
Mikero's DePboTools (`bin/extractpbo` + `lib/libdepbo.so.0.10.02`), separate
from the Windows-only `~/Mikero/DePboTools/bin/*.exe` set run under `wine`.
`libdepbo.so` is an unstripped-enough ELF shared object exporting the
relevant symbols directly:

```
$ nm -D libdepbo.so.0.10.02 | grep -i lzss
...T _ZN4LZSS15lzss_DeCompressEPKhPhmb   (LZSS::lzss_DeCompress)
...T _ZN4LZSS13lzss_CheckSumEPKhmb       (LZSS::lzss_CheckSum)
```

Both functions were disassembled with `objdump -d -M intel` and hand-traced
instruction-by-instruction (x86-64, System V calling convention, one hidden
leading `this`-like register consumed but unused by `lzss_CheckSum`). The
trace gave the exact bitstream layout below. Every design decision was then
**verified**, not assumed, by building a hand-crafted PBO containing a
synthetic `Cprs` entry and running the real `extractpbo` binary (and,
cross-checked, the Windows `ExtractPbo.exe` via `wine`) against it, comparing
the extracted bytes to the intended plaintext byte-for-byte. First attempts
using the well-known "Okumura LZSS" position convention (absolute buffer
index) decoded to garbage; disassembly showed the position field is actually
a **backward distance**, not an absolute index — this was caught precisely
*because* it was checked against the real tool instead of trusted from
memory.

Two costly false leads on the way to the correct `Cprs` marker, kept here so
nobody re-treads them:

- The **packing fourCC is stored reversed on disk**: the real bytes for a
  compressed entry are `73 72 70 43` ("srpC"), i.e. **`struct.unpack("<I",
  ...)` gives `0x43707273`** — not the "forward" `0x73727043` ("Cprs" spelled
  forward) that seemed like the obvious guess. This mirrors the version
  block, whose on-disk bytes are `73 72 65 56` ("sreV") for the "Vers"
  marker — both fourCCs are reversed the same way. Using the "obvious"
  forward value made every test PBO get classified `Unknown pbo type` and
  the real tool would refuse to touch it (deliberate `exit 11`, not a crash).
- The trailing **checksum is 4 bytes** (`struct.unpack_from("<I", data,
  consumed)`), not the 1-byte sum that seemed like a reasonable default.
  Every early attempt with a 1-byte trailer produced the same generic
  `lzss compression error` regardless of how the LZSS tokens themselves were
  built, which was the tell that the bug was in the trailer, not the tokens.

## 3. The confirmed format

**Entry header** (unchanged from the brief): null-terminated name, then
`<5I>` = `packing, original_size, reserved, timestamp, data_size`. First
empty-name entry = version/properties block (skip null-terminated key/value
pairs to the next empty string); the *next* empty-name entry terminates the
table. Data blocks follow in header order, `data_size` bytes each.

**Packing values:**
- `0` → stored; `data_size` bytes are the raw content.
- `0x43707273` (on-disk `"srpC"`) → `Cprs`-compressed; decode as follows.

**`Cprs` bitstream** (`pbo.decompress(data, original_size)`):

1. Read a control byte. Its bits are consumed **LSB-first**.
2. For each bit, until `original_size` bytes have been produced:
   - **bit = 1 (literal):** one byte follows in the stream; copy it to
     the output.
   - **bit = 0 (match):** two bytes follow, `byte1` and `byte2`.
     - `distance = byte1 | ((byte2 & 0xF0) << 4)` — a 12-bit **backward**
       distance from the current output position (*not* an absolute
       position — this is the detail that cost the most time to nail down).
     - `length_field = byte2 & 0x0F`; normally `length = length_field + 3`.
     - `distance == 0` is invalid → corrupt stream.
     - If `distance` is greater than the number of bytes produced so far,
       the reference decodes it as if the stream had an infinite run of
       spaces (`0x20`) before its start (the classic Okumura LZSS
       ring-buffer pre-fill trick): emit one literal space byte, then copy
       `length_field + 2` more bytes from `distance` bytes back (which will
       now legitimately resolve into real output, since one byte was just
       produced). `enforce_cpg.pbo.decompress` implements this branch too,
       though it's not exercised by real content seen so far.
     - Otherwise (`distance <= bytes produced so far`): copy `length`
       bytes starting `distance` bytes back, one byte at a time, letting
       source and destination advance together (this allows the classic
       overlapping self-referential copy for runs, e.g. `distance=1` repeats
       the last byte `length` times).
3. Once exactly `original_size` bytes have been produced, read a
   little-endian `uint32` immediately following the last consumed token —
   the checksum. Compute both an **unsigned-byte-sum** and a
   **signed-byte-sum** (each byte sign-extended before summing,
   two's-complement, mod 2^32) over the decompressed output; the reference
   implementation accepts either convention (it tries unsigned first, then
   retries with the sign flipped), so `enforce_cpg.pbo.decompress` does too.
   Neither matching → `PboError`.

`data_size` in the entry header covers the LZSS token stream **and** the
trailing 4-byte checksum.

Known scope limit: distances are a 12-bit field (max 4095), so this decoder
is only exercised/verified for outputs well under that range, which covers
essentially all real Enforce Script / config-class content this project
ingests. Nothing in the implementation special-cases a sliding window beyond
that; a `Cprs` entry whose legitimate back-references span more than ~4KB of
prior output has not been tested against a real reference.

## 4. Fixture provenance (`tests/fixtures/cprs_entry.bin` / `.expected`)

Per the task instructions, no whole mod (or even a whole real file) is
committed. The fixture is **fully synthesized**: a short, generic
`CfgPatches`/`CfgAddon`-shaped snippet (176 bytes, `ExampleAddon` as a
placeholder class name — not any real mod) was compressed with a small
throwaway LZSS encoder written to match the format in §3, producing a
123-byte `Cprs` payload (LZSS tokens + 4-byte checksum). Both files were then
verified byte-for-byte against **two independent real reference builds**:

- `~/.local/depbo/depbo-tools-0.10.02/bin/extractpbo` (native Linux build,
  DLL 10.02), and
- `~/Mikero/DePboTools/bin/ExtractPbo.exe` (Windows build, DLL 9.98) under
  `wine`.

Both decoded the hand-crafted PBO's entry back to the exact original 176
bytes with exit code 0 and no warnings. `tests/test_pbo.py`'s
`test_cprs_roundtrip_via_iter_pbo_bytes` additionally exercises the full
`iter_pbo_bytes` → `read_entry` → `decompress` path (not just the low-level
`decompress` helper) against this same fixture.

---

# Rapified `config.bin` format — Task 3

Task 3's target: the rapified (`\0raP`) binary form a `.pbo` may ship a
config in, read by `src/enforce_cpg/derap.py` into the exact same
`ConfigClass`/`ConfigProperty` AST `cfgparse.parse_text` builds from the
text form. As with `Cprs` above, nothing here was guessed: every field
was pinned down by round-tripping small, hand-written `config.cpp` files
through the real native Mikero toolchain
(`~/.local/depbo/depbo-tools-0.10.02/bin/{rapify,derap}`, DLL 10.02) one
construct at a time and hex-diffing the outputs, then confirmed by
feeding the same `.bin` back through the real `derap` and checking its
text output matches the source exactly.

## 1. Method

For each construct (empty class, nested class, one scalar property of
each type, a plain array assign, an array append, an extern/forward-decl
class, a delete statement, negative numbers, a nested array), a minimal
`.cpp` was compiled with `rapify -P +D` (DayZ target — also cross-checked
under `+A`/`+O`, byte-identical) and the resulting `.bin` was hex-dumped
and compared against the immediately preceding, minimally-different
fixture, isolating exactly which bytes changed. Every candidate field
layout was then validated by having a small Python prototype parse the
`.bin` and having its output checked, class name and property value for
value, against what `derap` itself reported when fed the same file. The
same method (Task 1's) — disassembling `libdepbo.so` with `objdump` —
was kept in reserve for anything the black-box round-trip couldn't
disambiguate, but wasn't needed: every field was pinned down by varying
one input at a time (e.g. array element counts of 1, 2, 4, 0, 150, 200 to
nail the compressed-integer encoding; `arr[]+={...}` against both a
same-file-visible parent and a forward-declared one to find the one case
that actually preserves the append marker — see §4).

## 2. Header (16 bytes, all integers little-endian)

```
offset  size  field         notes
0       4     magic         literal bytes 00 72 61 50 = "\0raP"
4       4     version       always 0 -- see §3
8       4     (reserved)    always 8 in every sample; read, not asserted
12      4     enum_offset   absolute file offset of the trailing enum
                             table; never consumed by this reader (§5)
```

A class body — the root config (implicitly at offset 16, no name/parent
needed since it can't itself be inherited-from) and every nested class,
reached via an absolute file offset stored in its parent's entry — is:

```
cstring        parent name ("" if none)
compressed-int entry_count
entry[entry_count]
```

**Compressed integer**: classic LEB128. Read a byte; OR its low 7 bits
into the accumulator at the current bit shift; continue with the next
byte (shift += 7) only while the high bit (0x80) is set. Verified against
both single-byte values (0–127) and multi-byte ones: a 150-member
`CfgPatches`-style class list and a 200-element array both required
exactly 2 bytes and decoded correctly with this rule (`0x96 0x01` → low7
0x16=22, continuation, next byte 0x01 → 22 + (1<<7) = 150).

## 3. Version field

Every rapified file this project has local access to reports version 0
at offset 4:

- All hand-built fixtures, across every `rapify` engine-target flag
  (`+D` DayZ, `+A` Arma, `+O` OFP) — byte-for-byte identical output
  regardless of target.
- A real `config.bin` extracted from a live DayZ addon
  (`A6_Rifles_Modded.pbo`, 25798 bytes) — same header shape, version 0,
  reserved field 8.
- All 61 real `config.bin` entries pulled from 25 diverse PBOs for the
  smoke test in the Task 3 report (AllIn addons, Steam Workshop vehicle
  mods, AURA's own weapon/gear addons, `A6_Weapons` sound configs) —
  every one version 0.

**`SUPPORTED_VERSIONS = {0}`** is the entire set this implementation
understands; `parse_bin` raises `DerapError` on anything else. This
project has no reference file at any other version to derive a layout
from — the brief's warning about an "oldest revision" lacking the append
kind refers to legacy OFP-era files this modern toolchain no longer even
produces (every `-O` test still emitted version 0 in the modern format);
no such file was available to examine, so no claim is made about what an
older version's byte layout would be. An unrecognised version is a hard
error, never a guess.

## 4. Entry kinds

Each entry inside a class body starts with a 1-byte kind marker,
established by isolating exactly one construct per test fixture (see §1
and the Task 3 report for the full fixture-by-fixture hex evidence):

| kind | meaning                    | layout after the kind byte |
|------|-----------------------------|-----------------------------|
| 0    | nested class definition     | name cstring, then `uint32` absolute offset of that class's own body |
| 1    | scalar property (`=`)       | `uint8` value-type (§5), name cstring, value |
| 2    | array property (`=`)        | name cstring, compressed-int count, then that many `(uint8 type, value)` pairs |
| 3    | extern class (`class X;`)   | name cstring only — **no** body offset field |
| 4    | delete statement            | name cstring only — **no** body offset field |
| 5    | array property (`+=`)       | `uint32` constant (always observed `== 1`; validated, not just skipped, since nothing pins down why it's always 1), name cstring, compressed-int count, then `(type, value)` pairs — otherwise identical to kind 2 |

Any other kind byte → `DerapError`. Confirmed empirically that kinds 0–2
are unaffected by whether they're at the file's root or nested arbitrarily
deep (a `class A { class B { arr[]={1,2}; }; };` fixture decodes
identically to a top-level `arr[]={1,2};`, modulo the body-offset
indirection).

Extern (3) and delete (4) entries were the one place a naive
"every entry has a trailing offset field" assumption (true for kind 0)
silently produced a corrupt parse of the *next* entry — confirmed by
diffing byte-for-byte against a fixture containing `class Base; class A:
Base { ... };` where entry 1 (kind 0, class `A`) had to start exactly 5
bytes after entry 0's name terminator (no 4-byte gap), not 9.

### The append kind (5) — the one non-obvious finding

**`rapify` only preserves kind 5 when it cannot resolve the parent
class's array at compile time.** If the parent and child are both
defined in the same file being rapified, `rapify` *eagerly resolves*
`arr[] += {3,4,5}` against a same-file `arr[] = {1,2}` into a **merged**
array and stores it as plain **kind 2** (`=`) with the full 5-element
result — the append marker is discarded entirely, even though the source
text used `+=`. Confirmed directly:

```
class Base { arr[]={1,2}; };
class A: Base { arr[]+={3,4,5}; };
```
rapifies to a kind-2 entry for `A.arr` holding `{1,2,3,4,5}`, and `derap`
itself round-trips it back as `arr[] = {1,2,3,4,5};` — **not** `+=`. The
`+=` semantics are gone from the binary; there is nothing for a reader to
recover.

Only when the parent's array isn't visible in-file — either no parent at
all, or (the realistic case: extending a class from another addon/PBO,
which is how `+=` is actually used in real DayZ mods) a forward-declared
`class Base;` with no body — does `rapify` emit kind 5 with just the
appended elements:

```
class Base; class A: Base { arr[]+={1,2}; };
```
→ kind 5, `arr = [1, 2]`, and `derap` round-trips it as `arr[] += {1,2};`.

This is why `tests/fixtures/sample.cpp`'s `+=` property (`Derived.items[]
+= {"itemC"}`) inherits from `ExternalBase`, an extern forward
declaration, not from a fully-defined same-file parent — that's the only
shape that survives a rapify round-trip as kind 5 instead of being
silently absorbed into a merged kind-2 array.

## 5. Value types

The `uint8` preceding a scalar's value, or an array element's value:

| type | meaning | value bytes |
|------|---------|--------------|
| 0 | string | cstring |
| 1 | float  | 4-byte IEEE-754 single, little-endian |
| 2 | int    | 4-byte signed integer, little-endian (two's complement; confirmed against `-5` → `fb ff ff ff`) |
| 3 | array (nested) | compressed-int count, then that many `(type, value)` pairs — e.g. `{{1,2},{3,4}}` |

No int64/long type exists in this format — matches BI's own documented
config semantics (float/int/string scalars only).

**Enum table** (pointed to by the header's `enum_offset`): deliberately
**not implemented**. Its only purpose (per
`~/.local/depbo/depbo-tools-0.10.02/doc/depbo/enums.txt`) is letting
`derap` print a symbolic name in place of the integer BI's compiler
already substituted into the property value at rapify time — the stored
property value is already the plain integer either way. DayZ mod configs
(as opposed to the base game's `bin\config.bin`) essentially never define
enums, and since every class/property in this reader is reached via
absolute file offsets rather than a single sequential pass, the enum
table — which sits after every real class body — is simply never visited.

## 6. Float precision: a real, format-inherent gotcha for Tasks 4–5

Rapified binary stores property floats as 32-bit IEEE-754. A source
literal like `requiredVersion = 0.1;` — present in essentially every
sampled real mod's `CfgPatches` block — round-trips through the binary
as the *float32* nearest to 0.1, which upcast to Python's float64
prints as `0.10000000149011612`, not `0.1`. This is not a reader bug:
`derap`'s own text output re-serializes the *same* underlying float32
back to `0.1` only because its decimal formatter rounds for display: the
stored bits are identical, but comparing a `.bin`-sourced float against a
`.cpp`-sourced float for exact equality can differ for any decimal that
isn't exactly representable in float32 (the overwhelming majority of
non-trivial decimals). `weight = 1.5` in the committed fixture was
deliberately chosen because 1.5 *is* exactly representable, so the
equivalence test doesn't trip over this. Any consumer that needs to
compare a binary-sourced float against a text-sourced one (Task 5's
override folding, if a mod ever ships the same class from both a `.cpp`
and a `.bin` source) should round to a tolerance, not compare for exact
equality. See the Task 3 report for the full smoke-test evidence (every
one of 8 investigated "AST mismatch" cases across 8 different real mods
was this exact same `requiredVersion = 0.1` artifact, nothing structural).
