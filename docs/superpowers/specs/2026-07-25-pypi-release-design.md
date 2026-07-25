# PyPI Release — Design Spec

**Date:** 2026-07-25 · **Status:** Approved (brainstorming) · **Author:** tommyz4

## Goal

Make `pip install enforce-cpg` / `uvx enforce-cpg-mcp` work for anyone, with **no compiler
required** — replacing today's `uvx --from git+…` clone-and-build.

## Constraint that shapes everything

PyPI forbids publishing a package that has a git/direct-URL dependency. enforce-cpg depends on
`tree-sitter-enforce` via a git dependency, so the grammar must reach PyPI (or be vendored) first.
Decision: **publish the grammar to PyPI as its own attributed package** (keeps enforce-cpg
pure-Python). The `[tool.uv.sources]` git entry is uv-dev-only and does not enter the built wheel's
metadata (verified: `Requires-Dist: tree-sitter-enforce>=0.4`), so the published package is valid.

## Two packages

1. **`tree-sitter-enforce`** — the Enforce grammar, authored by **simonvic (MIT)**. Published from a
   fork (`tommyz4/tree-sitter-enforce`) that adds only a PyPI-only release workflow; the grammar
   source and its `[tool.cibuildwheel]`/`setup.py` (abi3, `py_limited_api`, one wheel per platform
   for Python ≥3.10) are reused verbatim. A courtesy upstream issue offers to transfer the PyPI
   project. Publishes wheels (manylinux x86_64, macOS arm64 + x86_64, Windows AMD64) + sdist.
2. **`enforce-cpg`** — stays pure-Python (hatchling). Dependency swapped to
   `tree-sitter-enforce>=0.4` from PyPI; version → `0.2.0`; distribution metadata (readme, keywords,
   urls, classifiers) filled. Release workflow builds one `py3-none-any` wheel + sdist.

## Auth

Publishing uses a **PyPI API token stored as a GitHub Actions secret** (`PYPI_API_TOKEN`), not
trusted publishing. The token must be account-scoped to create the two new projects. It is exposed
in the chat transcript and must be **revoked after release**.

## Release workflows

Both: on tag `v*` → build → **publish job gated on tags** (so `workflow_dispatch` is a build-only
dry run) → `pypa/gh-action-pypi-publish` with the token. enforce-cpg's build additionally installs
the built wheel in a clean venv and runs a parse smoke before publish (which resolves the grammar
from PyPI — so enforce-cpg publishes only *after* the grammar is live). No TestPyPI (avoids a second
token); the clean-venv smoke is the gate.

## Rollout order

1. Fork grammar + PyPI-only workflow; `workflow_dispatch` build-only dry run validates the wheel
   matrix. ✅ (in progress)
2. User registers/confirms; tag grammar `v0.4.0` → publishes `tree-sitter-enforce`.
3. Remove enforce-cpg's `[tool.uv.sources]` git entry (dev now resolves grammar from PyPI); verify
   clean-env install; merge the enforce-cpg PR.
4. Tag enforce-cpg `v0.2.0` → publishes. README already points at `pip install` / `uvx`.
5. Revoke the exposed token.

**Publishing is irreversible** (a version number, once uploaded, is permanent) — confirm with the
user immediately before each tag/publish.

## Testing

- Grammar: `workflow_dispatch` dry run builds all wheels without publishing.
- enforce-cpg: clean-venv install + parse smoke in CI before publish; final post-publish
  `uvx enforce-cpg-mcp --version` from a clean environment.
