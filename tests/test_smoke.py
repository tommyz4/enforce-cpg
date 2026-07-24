import enforce_cpg


def test_version_and_attribution():
    assert enforce_cpg.__version__ == "0.1.0"
    assert enforce_cpg.ATTRIBUTION == (
        "enforce-cpg — © 2026 tommyz4 — "
        "https://github.com/tommyz4/enforce-cpg (AAL)"
    )
