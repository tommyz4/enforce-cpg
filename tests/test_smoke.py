from importlib.metadata import version

import enforce_cpg


def test_version_and_attribution():
    # __version__ derives from installed package metadata (single source of
    # truth = pyproject), so it can't drift.
    assert enforce_cpg.__version__ == version("enforce-cpg")
    assert enforce_cpg.__version__ == "0.2.1"
    assert enforce_cpg.ATTRIBUTION == (
        "enforce-cpg — © 2026 tommyz4 — "
        "https://github.com/tommyz4/enforce-cpg (AAL)"
    )
