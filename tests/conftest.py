import struct

import pytest


def _pbo_entry(name: bytes, packing: int, orig: int, dsize: int) -> bytes:
    return name + b"\x00" + struct.pack("<5I", packing, orig, 0, 0, dsize)


@pytest.fixture
def make_pbo():
    """Build a minimal stored-uncompressed PBO byte string from
    ``[(name: bytes, data: bytes), ...]``.

    Shared by ``tests/test_pbo.py`` (the original owner of this builder) and
    ``tests/test_discovery.py`` (config-ingestion Task 4), so both exercise
    the identical archive layout instead of two independently-maintained
    copies drifting apart.
    """

    def _make(files: list[tuple[bytes, bytes]]) -> bytes:
        header = _pbo_entry(b"", 0x56657273, 0, 0)  # version block ("Vers")
        header += b"\x00"  # empty property list
        for name, data in files:
            header += _pbo_entry(name, 0, len(data), len(data))
        header += _pbo_entry(b"", 0, 0, 0)  # table terminator
        return header + b"".join(d for _, d in files)

    return _make
