#!/usr/bin/env bash
set -euo pipefail
uv run ruff check src tests
uv run pytest -v

# --- End-to-end smoke: index the mini fixture into a temp DB, then query it ---
SMOKE_DIR="$(mktemp -d)"
trap 'rm -rf "$SMOKE_DIR"' EXIT
FIX="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/tests/fixtures/mini"
SMOKE_CFG="$SMOKE_DIR/cfg.toml"
cat > "$SMOKE_CFG" <<EOF
[project]
name = "mini"
db_path = "$SMOKE_DIR/db.sqlite"
[[sources]]
name = "vanilla"
kind = "core"
path = "$FIX/vanilla"
[[sources]]
name = "modA"
kind = "mod"
path = "$FIX/modA"
[[sources]]
name = "modB"
kind = "mod"
path = "$FIX/modB"
EOF

uv run enforce-cpg index --config "$SMOKE_CFG" --full
SMOKE_OUT="$(uv run enforce-cpg find-symbol Speak --config "$SMOKE_CFG")"
if [ -z "$(echo "$SMOKE_OUT" | tr -d '[:space:]' | tr -d '[]')" ]; then
    echo "regression: find-symbol Speak returned empty result — smoke FAILED" >&2
    exit 1
fi
echo "$SMOKE_OUT" | grep -q "Speak" || {
    echo "regression: find-symbol Speak output missing 'Speak' — smoke FAILED" >&2
    exit 1
}
echo "regression: end-to-end index + find-symbol smoke OK"
