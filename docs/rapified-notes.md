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
