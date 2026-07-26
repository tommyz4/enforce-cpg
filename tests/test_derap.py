"""Tests for the rapified config.bin reader (issue #config-ingestion, Task 3).

``tests/fixtures/sample.bin`` / ``sample.expected.cpp`` are a small,
hand-authored fixture pair (see docs/rapified-notes.md and the Task 3
report for full provenance) -- not extracted from any real mod -- chosen
to exercise every entry kind this module understands: a nested class, all
three scalar value types, a plain array assign, an array *append* (via a
forward-declared/extern parent, the only way rapify preserves the append
marker instead of eagerly merging it away -- see derap.py's module
docstring), an extern class, and a delete statement.
"""

import struct
from pathlib import Path

import pytest

from enforce_cpg import cfgparse, derap

FIX = Path(__file__).parent / "fixtures"

_MAGIC = b"\x00raP"


def _leb128(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _rap_header(enum_offset: int = 0) -> bytes:
    return _MAGIC + struct.pack("<III", 0, 8, enum_offset)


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
    # Full structural equality (parent chains, is_extern/is_delete, nesting)
    # -- ``line`` is compare=False on both dataclasses (Task 2), so this
    # needs no field-by-field fudge.
    assert from_bin == from_txt
    # And the flattened view, for a readable failure message if the above
    # ever regresses (mismatch scoped to one specific (class, prop) pair).
    assert _flatten(from_bin) == _flatten(from_txt)


def test_array_append_survives_binary_roundtrip():
    flat = _flatten(derap.parse_bin((FIX / "sample.bin").read_bytes()))
    ops = {op for op, _ in flat.values()}
    assert "+=" in ops, "the append entry kind must be recovered from binary"


def test_cyclic_class_offset_raises_derap_error_not_recursion_error():
    """This reader parses untrusted Workshop PBOs: a corrupt or adversarial
    file that points a class's body offset back at an offset already open
    on the current recursion path must fail loudly with ``DerapError``, per
    ``parse_bin``'s own docstring contract ("corrupt/truncated -> DerapError"),
    never a raw, uncaught ``RecursionError``.

    Built in-memory (no fixture file) to keep the reproduction obvious: a
    root body containing exactly one entry, a nested class "CfgPatches"
    whose body offset points back at 16 -- the root body's own start,
    immediately after the 16-byte header -- exactly reproducing the
    reviewer's report against a mutated ``sample.bin`` (Task 3 review round
    2, finding 1).
    """
    root_offset = 16  # right after the fixed-size header, no other choice
    name = b"CfgPatches\x00"
    root_body = (
        b"\x00"                       # root parent = "" (root has none)
        + _leb128(1)                  # 1 entry
        + b"\x00"                     # kind 0: nested class
        + name
        + struct.pack("<I", root_offset)  # bodyoff points back at itself
    )
    data = _rap_header() + root_body
    assert derap.is_rapified(data)
    with pytest.raises(derap.DerapError, match="cyclic"):
        derap.parse_bin(data)


def test_float32_quantization_boundary():
    """``docs/rapified-notes.md`` #6 documents, in prose, that a rapified
    float is stored as 32-bit IEEE-754, so a text literal that isn't
    float32-exact (like 0.1 -- unlike the fixture's deliberately-chosen
    ``weight = 1.5``) will NOT compare equal, bit-for-bit, against the same
    literal parsed from text as a full float64. This test makes that an
    executable, CI-enforced boundary instead of prose only (Task 3 review
    round 2, finding 2): exact equality must NOT hold, but equality must
    hold after both sides are quantized to float32.
    """
    value_bits = struct.pack("<f", 0.1)  # the float32 rapify itself would store
    class_name = b"A\x00"
    prop_entry = (
        b"\x01"                        # kind 1: scalar property
        + b"\x01"                      # value type 1: float
        + b"x\x00"
        + value_bits
    )
    class_body = (
        b"\x00"                        # A's parent = "" (no parent)
        + _leb128(1)                   # 1 entry
        + prop_entry
    )
    root_body = (
        b"\x00"
        + _leb128(1)
        + b"\x00"                      # kind 0: nested class
        + class_name
    )
    class_bodyoff = 16 + len(root_body) + 4  # right after root's own bodyoff field
    data = _rap_header() + root_body + struct.pack("<I", class_bodyoff) + class_body
    assert data[class_bodyoff:class_bodyoff + len(class_body)] == class_body, (
        "fixture offset arithmetic is off"
    )

    from_bin = derap.parse_bin(data)
    from_txt = cfgparse.parse_text("class A { x = 0.1; };")
    bin_val = from_bin[0].properties[0].value
    txt_val = from_txt[0].properties[0].value

    assert bin_val != txt_val, (
        "0.1 is not float32-exact -- exact equality across binary/text "
        "sources should NOT hold for this literal (contrast with the "
        "fixture's float32-exact 1.5, which does)"
    )

    def as_f32(x: float) -> float:
        return struct.unpack("<f", struct.pack("<f", x))[0]

    assert as_f32(bin_val) == bin_val, "the binary reader must already be float32-exact"
    assert as_f32(txt_val) == bin_val, "text and binary must agree once both are quantized to float32"
