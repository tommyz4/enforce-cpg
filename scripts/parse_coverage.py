"""Corpus parse-coverage probe for the Enforce grammar (Task 2 gate).

Usage:
    uv run python scripts/parse_coverage.py <root1> <root2> ...

Walks each root for ``*.c`` files, parses every one, and reports the
clean-parse rate. Never crashes on a bad file — exceptions are caught
per-file and counted as failures.
"""

import pathlib
import sys

from enforce_cpg import parser

roots = [pathlib.Path(p) for p in sys.argv[1:]]
files = [f for r in roots for f in r.rglob("*.c")]
ok = bad = 0
failures = []
for f in files:
    try:
        tree = parser.parse(f.read_bytes())
        if tree.root_node.has_error:
            bad += 1
            failures.append(str(f))
        else:
            ok += 1
    except Exception as e:  # noqa: BLE001 — coverage probe must not crash
        bad += 1
        failures.append(f"{f}: {e}")
print(f"OK={ok} ERR={bad} total={ok+bad} rate={ok/max(1, ok+bad):.3%}")
for fail in failures[:50]:
    print("  FAIL", fail)
