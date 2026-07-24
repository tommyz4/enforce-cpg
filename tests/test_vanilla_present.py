import os
import pathlib

import pytest

VANILLA = os.environ.get("ENFORCE_CPG_VANILLA")


@pytest.mark.skipif(not VANILLA, reason="vanilla path not configured")
def test_vanilla_has_playerbase():
    root = pathlib.Path(VANILLA)
    hits = list(root.rglob("*.c"))
    assert hits, "no .c files under vanilla root"
    assert any(b"class PlayerBase" in f.read_bytes() for f in hits)
