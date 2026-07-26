import tomllib
from importlib.metadata import version
from pathlib import Path

import enforce_cpg


def test_version_and_attribution():
    # __version__ derives from installed package metadata (single source of
    # truth = pyproject), so it can't drift.
    assert enforce_cpg.__version__ == version("enforce-cpg")
    # Expected version comes from pyproject.toml (the true source), NOT a
    # hardcoded literal: a literal went stale on the 0.2.1->0.3.0 bump and
    # only CI (fresh install) caught it -- the local editable venv still
    # reported the old metadata, so the suite passed locally while lying.
    pyproject = tomllib.loads(
        (Path(__file__).parent.parent / "pyproject.toml").read_text()
    )
    assert enforce_cpg.__version__ == pyproject["project"]["version"]
    assert enforce_cpg.ATTRIBUTION == (
        "enforce-cpg — © 2026 tommyz4 — "
        "https://github.com/tommyz4/enforce-cpg (AAL)"
    )
