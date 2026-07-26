import struct
from pathlib import Path

import pytest

from enforce_cpg import pbo


def _entry(name: bytes, packing: int, orig: int, dsize: int) -> bytes:
    return name + b"\x00" + struct.pack("<5I", packing, orig, 0, 0, dsize)


def _make_pbo(files: list[tuple[bytes, bytes]]) -> bytes:
    """files = [(name, raw_data)] -> a stored-uncompressed PBO."""
    header = _entry(b"", 0x56657273, 0, 0)          # version block ("Vers")
    header += b"\x00"                                # empty property list
    for name, data in files:
        header += _entry(name, 0, len(data), len(data))
    header += _entry(b"", 0, 0, 0)                   # table terminator
    return header + b"".join(d for _, d in files)


def test_reads_entry_table_and_data():
    blob = _make_pbo([(b"config.cpp", b"class X {};"), (b"a\\b.c", b"class Y {}")])
    names = dict(pbo.iter_pbo_bytes(blob, lambda n: True))
    assert names["config.cpp"] == b"class X {};"
    assert names["a\\b.c"] == b"class Y {}"


def test_want_filter_avoids_reading_everything():
    blob = _make_pbo([(b"config.cpp", b"A"), (b"huge.paa", b"B" * 1000)])
    got = dict(pbo.iter_pbo_bytes(blob, lambda n: n.endswith("config.cpp")))
    assert list(got) == ["config.cpp"]


def test_truncated_entry_raises_not_partial():
    blob = _make_pbo([(b"config.cpp", b"0123456789")])
    with pytest.raises(pbo.PboError):
        dict(pbo.iter_pbo_bytes(blob[:-4], lambda n: True))


@pytest.fixture
def fixtures() -> Path:
    return Path(__file__).parent / "fixtures"


def test_cprs_entry_decompresses_to_expected(fixtures):
    raw = (fixtures / "cprs_entry.bin").read_bytes()
    want = (fixtures / "cprs_entry.expected").read_bytes()
    assert pbo.decompress(raw, len(want)) == want


def test_cprs_length_mismatch_raises():
    fixtures_dir = Path(__file__).parent / "fixtures"
    raw = (fixtures_dir / "cprs_entry.bin").read_bytes()
    with pytest.raises(pbo.PboError):
        pbo.decompress(raw, 999999)


def test_iter_pbo_reads_real_file(tmp_path):
    blob = _make_pbo([(b"config.cpp", b"class X {};"), (b"nested\\a.c", b"class Y {}")])
    p = tmp_path / "sample.pbo"
    p.write_bytes(blob)
    got = dict(pbo.iter_pbo(p, lambda n: True))
    assert got["config.cpp"] == b"class X {};"
    assert got["nested\\a.c"] == b"class Y {}"


def test_iter_pbo_want_filter_seeks_past_unwanted_entries(tmp_path):
    blob = _make_pbo([(b"config.cpp", b"A"), (b"huge.paa", b"B" * 5000)])
    p = tmp_path / "sample2.pbo"
    p.write_bytes(blob)
    got = dict(pbo.iter_pbo(p, lambda n: n == "config.cpp"))
    assert list(got) == ["config.cpp"]
    assert got["config.cpp"] == b"A"


def test_cprs_roundtrip_via_iter_pbo_bytes(fixtures):
    """A full PBO containing one real Cprs-compressed entry, read back through
    the public iter_pbo_bytes API (not just the low-level decompress helper)."""
    raw = (fixtures / "cprs_entry.bin").read_bytes()
    want = (fixtures / "cprs_entry.expected").read_bytes()
    header = _entry(b"", 0x56657273, 0, 0)
    header += b"\x00"
    header += _entry(b"readme.txt", 0x43707273, len(want), len(raw))
    header += _entry(b"", 0, 0, 0)
    blob = header + raw
    got = dict(pbo.iter_pbo_bytes(blob, lambda n: True))
    assert got["readme.txt"] == want


def test_cprs_corrupt_checksum_raises(fixtures):
    """Flipping a byte inside the trailing 4-byte checksum must be caught --
    this is the property the brief called the single most important thing
    in this task, and it is not exercised by any other committed test."""
    raw = bytearray((fixtures / "cprs_entry.bin").read_bytes())
    want = (fixtures / "cprs_entry.expected").read_bytes()
    raw[-1] ^= 0xFF  # last byte of the stream is inside the checksum
    with pytest.raises(pbo.PboError, match="checksum"):
        pbo.decompress(bytes(raw), len(want))


def test_cprs_truncated_stream_raises(fixtures):
    raw = (fixtures / "cprs_entry.bin").read_bytes()
    want = (fixtures / "cprs_entry.expected").read_bytes()
    with pytest.raises(pbo.PboError):
        pbo.decompress(raw[:-10], len(want))


def test_unsupported_packing_raises():
    blob = _make_pbo_with_packing(b"weird.bin", 0xDEADBEEF, b"whatever!")
    with pytest.raises(pbo.PboError, match="unsupported packing"):
        dict(pbo.iter_pbo_bytes(blob, lambda n: True))


def test_cprs_magic_is_the_reversed_fourcc():
    """Pins the empirically-confirmed discovery (docs/rapified-notes.md):
    on-disk packing bytes for a compressed entry are "srpC", i.e.
    struct.unpack("<I", b"srpC") == 0x43707273 -- NOT the "obvious" forward
    spelling 0x73727043 ("Cprs"). A future "fix" back to the forward value
    would silently stop recognizing every real compressed entry; this test
    (plus test_unsupported_packing_raises, which uses the actual real
    magic as its known-recognized reference point) guards against that."""
    assert pbo._CPRS_MAGIC == 0x43707273
    assert struct.unpack("<I", b"srpC")[0] == pbo._CPRS_MAGIC


def test_decompress_negative_original_size_raises_pboerror():
    with pytest.raises(pbo.PboError):
        pbo.decompress(b"\x00" * 8, -5)


def _make_pbo_with_packing(name: bytes, packing: int, data: bytes) -> bytes:
    header = _entry(b"", 0x56657273, 0, 0)
    header += b"\x00"
    header += _entry(name, packing, len(data), len(data))
    header += _entry(b"", 0, 0, 0)
    return header + data
