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

from pathlib import Path

import pytest

from enforce_cpg import cfgparse, derap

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
