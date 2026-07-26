"""Native PBO archive reader (issue #config-ingestion, Task 1).

Pure-stdlib reader for Bohemia's PBO archive format, used to pull Enforce
Script / config sources directly out of a mod's ``.pbo`` without shelling
out to an external unpacker.

Entry table layout: a null-terminated path, then five little-endian
``uint32`` fields (``packing``, ``original_size``, reserved, timestamp,
``data_size``), repeating until an entry with an empty name. The **first**
empty-name entry is not the terminator -- it is a version/properties block:
its own 20-byte field block is followed by a run of null-terminated
key/value strings that ends at an empty string, and only *then* does the
real entry table start. Data blocks for each entry follow the table,
back-to-back, in header order.

``packing`` is ``0`` for a stored (uncompressed) entry, where ``data_size``
bytes are the raw content. A `packing` value of ``0x43707273`` (the file
bytes read forward as ``"srpC"``, i.e. little-endian ``"Cprs"``) marks a
compressed entry: a byte-oriented LZSS stream followed by a 4-byte
checksum, decoded by :func:`decompress`.

The LZSS scheme and checksum convention below were **not guessed**. They
were reverse-engineered by disassembling ``LZSS::lzss_DeCompress`` /
``LZSS::lzss_CheckSum`` in Mikero's own reference implementation
(``libdepbo.so`` from the Linux ``depbo-tools`` build) and then verified by
round-tripping synthetic ``Cprs`` entries through the real
``extractpbo`` binary. See ``docs/rapified-notes.md`` for the full
derivation and the exact byte-level evidence.
"""

from __future__ import annotations

import io
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

# Packing-field fourCCs. Stored on disk as the literal bytes shown in the
# comment (confirmed against real PBOs / the real decompressor); as a
# little-endian uint32 that is the numeric value compared below.
_VERS_MAGIC = 0x56657273  # on-disk bytes "sreV" -> "Vers", marks the version/properties block
_CPRS_MAGIC = 0x43707273  # on-disk bytes "srpC" -> "Cprs", marks a compressed entry

_ENTRY_FIELDS = struct.Struct("<5I")  # packing, original_size, reserved, timestamp, data_size
_CHUNK_SIZE = 65536


class PboError(Exception):
    """Malformed PBO structure, truncated data, or an undecodable Cprs
    payload. Raised instead of ever returning partial/best-effort data."""


class _NeedMoreData(Exception):
    """Internal signal: the header parse ran off the end of the buffer
    read so far; the caller should read more and retry."""


@dataclass(frozen=True)
class PboEntry:
    name: str
    packing: int
    data_size: int
    original_size: int
    offset: int  # absolute file offset of this entry's data block


def _read_cstring(buf: bytes, pos: int) -> tuple[str, int]:
    end = buf.find(b"\x00", pos)
    if end == -1:
        raise _NeedMoreData()
    return buf[pos:end].decode("utf-8", "replace"), end + 1


def _skip_property_list(buf: bytes, pos: int) -> int:
    """Consume null-terminated key/value strings until an empty one."""
    while True:
        end = buf.find(b"\x00", pos)
        if end == -1:
            raise _NeedMoreData()
        was_empty = end == pos
        pos = end + 1
        if was_empty:
            return pos


def _parse_table(buf: bytes, base_offset: int) -> tuple[list[PboEntry], int]:
    pos = 0
    raw: list[tuple[str, int, int, int]] = []
    seen_props_block = False
    while True:
        name, pos = _read_cstring(buf, pos)
        if pos + _ENTRY_FIELDS.size > len(buf):
            raise _NeedMoreData()
        packing, original_size, _reserved, _timestamp, data_size = _ENTRY_FIELDS.unpack_from(buf, pos)
        pos += _ENTRY_FIELDS.size
        if name == "":
            if not seen_props_block and packing == _VERS_MAGIC:
                seen_props_block = True
                pos = _skip_property_list(buf, pos)
                continue
            break  # real table terminator
        raw.append((name, packing, original_size, data_size))

    data_start = base_offset + pos
    entries: list[PboEntry] = []
    offset = data_start
    for name, packing, original_size, data_size in raw:
        entries.append(
            PboEntry(name=name, packing=packing, data_size=data_size,
                     original_size=original_size, offset=offset)
        )
        offset += data_size
    return entries, data_start


def read_entries(fh: BinaryIO) -> tuple[list[PboEntry], int]:
    """Parse the entry table from `fh` (positioned wherever the PBO starts).

    Reads incrementally in ``_CHUNK_SIZE`` pieces and stops as soon as the
    table terminator is found -- it never reads the data blocks that
    follow, so indexing a multi-gigabyte mod only costs the size of its
    header.
    """
    base_offset = fh.tell()
    buf = b""
    while True:
        chunk = fh.read(_CHUNK_SIZE)
        buf += chunk
        try:
            return _parse_table(buf, base_offset)
        except _NeedMoreData:
            if not chunk:
                raise PboError("truncated PBO entry header (unexpected EOF)") from None
            continue


def decompress(data: bytes, original_size: int) -> bytes:
    """Decompress one PBO ``Cprs`` entry payload to exactly ``original_size``
    bytes, or raise :class:`PboError`.

    Format (see module docstring / docs/rapified-notes.md for how this was
    established): a control byte's bits are consumed LSB-first -- bit=1
    means "one literal byte follows", bit=0 means "a 2-byte back-reference
    token follows" (``byte1`` = low 8 bits of the backward distance,
    ``byte2``'s low nibble = length-3, high nibble<<4 = distance bits
    8-11). A distance greater than the number of bytes produced so far
    reaches into a virtual, space-filled region that precedes the output
    (mirrors the classic Okumura LZSS ring-buffer pre-fill: the first byte
    it yields is a literal space, and the encoded length is one shorter to
    compensate). Immediately after the token stream: a little-endian
    uint32 checksum of the decompressed bytes. The reference decompressor
    accepts either an unsigned-byte-sum or a signed-byte-sum checksum, so
    this does too.

    Scope limit: back-reference distances are a 12-bit field (max 4095);
    only verified against a real reference for outputs well under that
    range. See docs/rapified-notes.md #3 for the derivation and this
    caveat in full.
    """
    if original_size < 0:
        raise PboError(f"Cprs stream: negative original_size {original_size}")
    if original_size == 0:
        return b""

    out = bytearray(original_size)
    ptr = 0
    written = 0
    n = len(data)
    try:
        while written < original_size:
            if ptr >= n:
                raise IndexError("ran out of compressed input")
            ctrl = data[ptr]
            ptr += 1
            for _ in range(8):
                if written >= original_size:
                    break
                if ctrl & 1:
                    out[written] = data[ptr]
                    ptr += 1
                    written += 1
                else:
                    byte1 = data[ptr]
                    byte2 = data[ptr + 1]
                    ptr += 2
                    distance = byte1 | ((byte2 & 0xF0) << 4)
                    length = (byte2 & 0x0F) + 3
                    if distance == 0:
                        raise PboError("Cprs stream: zero back-reference distance")
                    if distance > written:
                        # references before the start of output: yields a
                        # literal space, then one fewer bytes to copy
                        out[written] = 0x20
                        written += 1
                        length -= 1
                    src = written - distance
                    for _ in range(length):
                        out[written] = out[src] if src >= 0 else 0x20
                        written += 1
                        src += 1
                ctrl >>= 1
    except (IndexError, struct.error) as exc:
        raise PboError(f"corrupt Cprs stream: {exc}") from exc

    if written != original_size:
        raise PboError("Cprs stream: decompressed length mismatch")
    if ptr + 4 > n:
        raise PboError("Cprs stream: missing trailing checksum")

    stored = struct.unpack_from("<I", data, ptr)[0]
    unsigned_sum = sum(out) & 0xFFFFFFFF
    signed_sum = sum(b - 256 if b >= 128 else b for b in out) & 0xFFFFFFFF
    if stored not in (unsigned_sum, signed_sum):
        raise PboError(
            f"Cprs stream: checksum mismatch (stored={stored:#x}, "
            f"unsigned={unsigned_sum:#x}, signed={signed_sum:#x})"
        )
    return bytes(out)


def read_entry(fh: BinaryIO, entry: PboEntry, data_start: int) -> bytes:
    """Read (and, if needed, decompress) one entry's data block."""
    if entry.offset < data_start:
        raise PboError(f"entry {entry.name!r}: offset precedes data section")
    fh.seek(entry.offset)
    raw = fh.read(entry.data_size)
    if len(raw) != entry.data_size:
        raise PboError(
            f"entry {entry.name!r}: truncated data block "
            f"(wanted {entry.data_size} bytes, got {len(raw)})"
        )
    if entry.packing == 0:
        return raw
    if entry.packing == _CPRS_MAGIC:
        return decompress(raw, entry.original_size)
    raise PboError(f"entry {entry.name!r}: unsupported packing method {entry.packing:#x}")


def iter_pbo(path: Path, want: Callable[[str], bool]) -> Iterator[tuple[str, bytes]]:
    """Yield ``(name, data)`` for every entry in the PBO at `path` for which
    ``want(name)`` is true. Only the header and the wanted entries' data
    blocks are read -- unwanted entries are skipped without reading them."""
    with open(path, "rb") as fh:
        entries, data_start = read_entries(fh)
        for entry in entries:
            if want(entry.name):
                yield entry.name, read_entry(fh, entry, data_start)


def iter_pbo_bytes(blob: bytes, want: Callable[[str], bool]) -> Iterator[tuple[str, bytes]]:
    """In-memory variant of :func:`iter_pbo` for an already-loaded PBO."""
    fh = io.BytesIO(blob)
    entries, data_start = read_entries(fh)
    for entry in entries:
        if want(entry.name):
            yield entry.name, read_entry(fh, entry, data_start)
