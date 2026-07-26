"""Rapified (binary) ``config.bin`` reader (issue #config-ingestion, Task 3).

Parses the *binary* "rapified" form a ``.pbo`` may ship a config in --
BI's ``\\0raP`` format -- into the identical :mod:`enforce_cpg.cfgast` AST
that :mod:`enforce_cpg.cfgparse` builds from the *text* ``config.cpp``
form. Both front-ends must agree byte-for-byte on the resulting AST (see
``tests/test_derap.py::test_binary_and_text_produce_identical_ast``), since
Task 5's inheritance/override resolution logic has to work identically no
matter which form a given mod ships.

``line`` on every :class:`~enforce_cpg.cfgast.ConfigClass` /
:class:`~enforce_cpg.cfgast.ConfigProperty` built here is always ``0`` --
rapified binary carries no source line numbers, and ``line`` is a
``compare=False`` field precisely so this doesn't break AST equality
against the text parser's output (see ``cfgast``'s module docstring).

## How this format was established

Nothing here was guessed. The exact byte layout below was derived
empirically by round-tripping a battery of small, hand-written
``config.cpp`` files through the real Mikero toolchain (native Linux
``rapify``/``derap`` from ``~/.local/depbo/depbo-tools-0.10.02/``, DLL
10.02) and hex-diffing the outputs one construct at a time -- an empty
class, then a class with one scalar property, then an array, then an
array-append, then an extern/delete statement, etc. -- rather than
assumed from memory or public wiki writeups. Every field below was
cross-checked by feeding the same file back through ``derap`` and
confirming its text output matches the original source. See
``docs/rapified-notes.md`` for the full derivation, evidence, and the one
genuinely surprising finding: **the array-append entry kind (5) is only
preserved when the rapifier cannot resolve the parent class's array in
the same compile unit** (e.g. the parent is only forward-declared, or
lives in another addon/PBO) -- if the parent's array is visible in the
same file, ``rapify`` eagerly resolves ``+=`` into a merged array and
emits it as plain ``kind 2`` ("="), discarding the append marker
entirely. This is why the fixture's ``+=`` property's class inherits from
a forward-declared (extern), not fully-defined, parent.

## Format summary

Header (16 bytes, all integers little-endian):

    magic        4 bytes   b"\\x00raP"
    version      uint32    always 0 in every real config.bin and every
                            rapify target (-A/-O/-D) tested; see
                            ``SUPPORTED_VERSIONS`` -- :func:`parse_bin`
                            raises :class:`DerapError` on anything else
                            rather than guessing an unknown layout.
    (reserved)   uint32    always 8 in every sample seen; read and
                            discarded, not asserted (unlike ``version``,
                            its purpose was never pinned down and nothing
                            in decoding depends on its value).
    enum_offset  uint32    absolute file offset of the trailing
                            enum table. Not consumed here: DayZ mod
                            configs (as opposed to the base game's
                            ``bin\\config.bin``) essentially never define
                            enums, and this reader only ever reaches
                            class/property bodies via absolute offsets
                            (see below), so the enum table -- which
                            exists purely to let ``derap`` print a
                            symbolic name instead of the already
                            -substituted integer BI's compiler baked into
                            the property value -- is simply never visited.

A "class body" (the root config, and every nested class, referenced via
an absolute file offset -- see kind 0 below) is:

    parent       cstring   inherited class name, "" if none
    entry_count  compressed-int (see below)
    entries[entry_count]

Each entry starts with a 1-byte **kind** marker:

    0  nested class    name cstring, then uint32 absolute offset of that
                        class's own body (parsed recursively).
    1  scalar property  uint8 value-type, then name cstring, then the
                        value (see value types below). op="=".
    2  array property   name cstring, compressed-int element count, then
       ("=")            that many (uint8 type, value) pairs. op="=".
    3  extern class     name cstring only -- no body, no offset field.
       (forward decl)   Matches text ``class Name;``.
    4  delete class     name cstring only -- no body, no offset field.
                        Matches text ``delete Name;``.
    5  array property   uint32 constant, always observed as 1 (read and
       ("+=")           validated, not just skipped, in case a future
                        sample proves this isn't always 1 -- see the
                        module docstring above), then name cstring,
                        compressed-int element count, then that many
                        (uint8 type, value) pairs, exactly like kind 2.
                        op="+=". This is the kind that motivated the
                        whole "extern parent" fixture design above.

Any other kind byte -> :class:`DerapError` (unknown entry kind), never a
guessed interpretation.

Value types (the ``uint8`` preceding a scalar's value, or an array
element's value):

    0  string   cstring
    1  float    4-byte IEEE-754 LE
    2  int      4-byte signed LE (BI's rapified format has no int64;
                 confirmed against negative literals -- two's-complement
                 as expected)
    3  array    compressed-int count, then that many (type, value) pairs
                 -- a nested array, e.g. ``{{1,2},{3,4}}``.

Any other type byte -> :class:`DerapError`.

**Compressed integer** (used for entry counts and array element counts):
classic LEB128 -- read a byte, take its low 7 bits into the accumulator
at the current bit shift, and continue (shift += 7) only while the high
bit is set. Confirmed against a 150-entry class list and a 200-element
array (both need 2 bytes to encode), not just single-byte counts.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .cfgast import ConfigClass, ConfigProperty

__all__ = ["DerapError", "is_rapified", "parse_bin"]

MAGIC = b"\x00raP"

#: Every rapified file this project has examined -- real config.bin
#: entries pulled from live DayZ PBOs, and every rapify target flag
#: (-A Arma, -O OFP, -D DayZ) exercised against the native toolchain --
#: reports version 0. There is no local reference file at any other
#: version, so any other value is unsupported rather than guessed at.
SUPPORTED_VERSIONS = frozenset({0})

_HEADER = struct.Struct("<4sIII")  # magic, version, reserved, enum_offset

_KIND_CLASS = 0
_KIND_SCALAR = 1
_KIND_ARRAY = 2
_KIND_EXTERN = 3
_KIND_DELETE = 4
_KIND_ARRAY_APPEND = 5

_TYPE_STRING = 0
_TYPE_FLOAT = 1
_TYPE_INT = 2
_TYPE_ARRAY = 3


class DerapError(Exception):
    """Malformed rapified binary, an unsupported version, or an entry/value
    kind this reader doesn't recognise. Raised instead of ever guessing an
    interpretation for bytes this module can't account for -- see the
    module docstring for how the supported layout was established."""


def is_rapified(data: bytes) -> bool:
    """True if `data` starts with the rapified magic ``\\0raP``."""

    return data[:4] == MAGIC


@dataclass
class _Reader:
    data: bytes
    # Absolute body offsets currently being read, ancestor-to-here on the
    # current recursion path (not "ever visited" -- two legitimate class
    # entries pointing at the same offset isn't itself a cycle, only a
    # class body that (directly or transitively) references its own
    # still-open offset is). A malformed or adversarial file (this reader
    # parses untrusted Workshop PBOs) can point a class's body offset back
    # at an ancestor's offset, which without this guard recurses forever
    # and blows the interpreter's call stack with a raw RecursionError --
    # `parse_bin`'s docstring promises `DerapError` on a corrupt stream,
    # never an uncaught interpreter exception.
    _open_offsets: set[int] = field(default_factory=set)

    def u8(self, pos: int) -> tuple[int, int]:
        if pos >= len(self.data):
            raise DerapError(f"truncated: expected a byte at offset {pos}")
        return self.data[pos], pos + 1

    def u32(self, pos: int) -> tuple[int, int]:
        if pos + 4 > len(self.data):
            raise DerapError(f"truncated: expected a uint32 at offset {pos}")
        return struct.unpack_from("<I", self.data, pos)[0], pos + 4

    def i32(self, pos: int) -> tuple[int, int]:
        if pos + 4 > len(self.data):
            raise DerapError(f"truncated: expected an int32 at offset {pos}")
        return struct.unpack_from("<i", self.data, pos)[0], pos + 4

    def f32(self, pos: int) -> tuple[float, int]:
        if pos + 4 > len(self.data):
            raise DerapError(f"truncated: expected a float32 at offset {pos}")
        return struct.unpack_from("<f", self.data, pos)[0], pos + 4

    def cstring(self, pos: int) -> tuple[str, int]:
        end = self.data.find(b"\x00", pos)
        if end == -1:
            raise DerapError(f"truncated: unterminated cstring at offset {pos}")
        return self.data[pos:end].decode("utf-8", "replace"), end + 1

    def compressed_int(self, pos: int) -> tuple[int, int]:
        """LEB128: low 7 bits per byte, high bit = "more bytes follow"."""

        value = 0
        shift = 0
        while True:
            byte, pos = self.u8(pos)
            value |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                return value, pos
            shift += 7
            if shift > 63:
                raise DerapError("compressed integer too long (corrupt stream?)")

    # -- value parsing -----------------------------------------------------

    def read_value(self, pos: int) -> tuple[object, int]:
        vtype, pos = self.u8(pos)
        if vtype == _TYPE_STRING:
            return self.cstring(pos)
        if vtype == _TYPE_FLOAT:
            return self.f32(pos)
        if vtype == _TYPE_INT:
            return self.i32(pos)
        if vtype == _TYPE_ARRAY:
            return self.read_array_elements(pos)
        raise DerapError(f"unknown value type {vtype} at offset {pos - 1}")

    def read_array_elements(self, pos: int) -> tuple[list, int]:
        count, pos = self.compressed_int(pos)
        items: list = []
        for _ in range(count):
            value, pos = self.read_value(pos)
            items.append(value)
        return items, pos

    # -- class body parsing --------------------------------------------------

    def read_class_body(self, offset: int, name: str) -> ConfigClass:
        if offset in self._open_offsets:
            raise DerapError(
                f"cyclic class body: offset {offset} (class {name!r}) references an "
                "ancestor class's own still-open body offset -- corrupt or "
                "adversarial stream, not a real rapified file"
            )
        self._open_offsets.add(offset)
        try:
            pos = offset
            parent, pos = self.cstring(pos)
            cls = ConfigClass(name=name, parent=parent or None, line=0)
            count, pos = self.compressed_int(pos)
            for _ in range(count):
                pos = self._read_entry(cls, pos)
            return cls
        finally:
            self._open_offsets.discard(offset)

    def _read_entry(self, cls: ConfigClass, pos: int) -> int:
        kind, pos = self.u8(pos)
        if kind == _KIND_CLASS:
            name, pos = self.cstring(pos)
            bodyoff, pos = self.u32(pos)
            cls.classes.append(self.read_class_body(bodyoff, name))
            return pos
        if kind == _KIND_EXTERN:
            name, pos = self.cstring(pos)
            cls.classes.append(ConfigClass(name=name, parent=None, line=0, is_extern=True))
            return pos
        if kind == _KIND_DELETE:
            name, pos = self.cstring(pos)
            cls.classes.append(ConfigClass(name=name, parent=None, line=0, is_delete=True))
            return pos
        if kind == _KIND_SCALAR:
            vtype, pos = self.u8(pos)
            name, pos = self.cstring(pos)
            value, pos = self._read_typed_value(vtype, pos)
            cls.properties.append(ConfigProperty(name=name, op="=", value=value, line=0))
            return pos
        if kind == _KIND_ARRAY:
            name, pos = self.cstring(pos)
            items, pos = self.read_array_elements(pos)
            cls.properties.append(ConfigProperty(name=name, op="=", value=items, line=0))
            return pos
        if kind == _KIND_ARRAY_APPEND:
            marker, pos = self.u32(pos)
            if marker != 1:
                raise DerapError(
                    f"array-append entry: expected reserved marker 1, got {marker} "
                    f"at offset {pos - 4} (unrecognised variant of this entry kind)"
                )
            name, pos = self.cstring(pos)
            items, pos = self.read_array_elements(pos)
            cls.properties.append(ConfigProperty(name=name, op="+=", value=items, line=0))
            return pos
        raise DerapError(f"unknown entry kind {kind} at offset {pos - 1}")

    def _read_typed_value(self, vtype: int, pos: int) -> tuple[object, int]:
        if vtype == _TYPE_STRING:
            return self.cstring(pos)
        if vtype == _TYPE_FLOAT:
            return self.f32(pos)
        if vtype == _TYPE_INT:
            return self.i32(pos)
        if vtype == _TYPE_ARRAY:
            return self.read_array_elements(pos)
        raise DerapError(f"unknown value type {vtype} at offset {pos - 1}")


def parse_bin(data: bytes) -> list[ConfigClass]:
    """Parse a rapified ``config.bin`` byte string into its top-level
    :class:`~enforce_cpg.cfgast.ConfigClass` list -- the same AST shape
    :func:`enforce_cpg.cfgparse.parse_text` builds from the text form.

    Raises :class:`DerapError` on a bad magic, an unsupported version, a
    truncated/corrupt stream, or any entry/value kind byte this reader
    doesn't recognise. Never returns a partial or best-effort AST.
    """

    if not is_rapified(data):
        raise DerapError("not a rapified file (missing \\0raP magic)")
    if len(data) < _HEADER.size:
        raise DerapError("truncated: file shorter than the rapified header")

    _magic, version, _reserved, _enum_offset = _HEADER.unpack_from(data, 0)
    if version not in SUPPORTED_VERSIONS:
        raise DerapError(
            f"unsupported rapified version {version} "
            f"(this reader only understands {sorted(SUPPORTED_VERSIONS)}; "
            "see the module docstring / docs/rapified-notes.md)"
        )

    reader = _Reader(data)
    pos = _HEADER.size
    parent, pos = reader.cstring(pos)
    if parent:
        raise DerapError(f"root class body has a parent {parent!r} (should be empty)")
    count, pos = reader.compressed_int(pos)

    top: list[ConfigClass] = []
    # The root body's entries become the top-level unit -- mirroring
    # cfgparse.parse_text's `unit := (classdecl | deletestmt)*`, a bare
    # property at the root (kind 1/2/5) has nowhere to go in this
    # AST shape, so it's a hard error rather than being dropped.
    root = ConfigClass(name="", parent=None, line=0)
    for _ in range(count):
        pos = reader._read_entry(root, pos)
    if root.properties:
        prop = root.properties[0]
        raise DerapError(
            f"root config has a top-level property {prop.name!r} "
            "(expected only classes / extern / delete at the top level)"
        )
    top.extend(root.classes)
    return top
