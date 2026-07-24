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

# --- Override engine smoke: resolve_method Animal Speak must flag modB cut chain ---
# No resolve-method CLI subcommand exists yet (that wiring lands in Task 14), so
# drive the query layer directly against the mini index built above.
uv run python -c "
import sys
from enforce_cpg.config import load_config
from enforce_cpg.store import Store
from enforce_cpg import query
cfg = load_config('$SMOKE_CFG')
st = Store(cfg.db_path)
res = query.resolve_method(st, 'Animal', 'Speak')
order = [(e['source'], e['is_base']) for e in res['stack']]
if order != [('vanilla', True), ('modA', False), ('modB', False)]:
    print('regression: override stack order wrong ->', order, file=sys.stderr)
    sys.exit(1)
if not any(cc['source'] == 'modB' for cc in res['cut_chains']):
    print('regression: modB cut chain not reported', file=sys.stderr)
    sys.exit(1)
print('regression: override engine resolve_method cut-chain smoke OK')
"
