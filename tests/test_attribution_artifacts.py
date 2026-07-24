"""Guards the AAL attribution artifacts (LICENSE/NOTICE/README/pyproject.toml)
against silent regression: no other license name may creep in, and the exact
attribution line must stay present verbatim."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_license_is_aal():
    txt = (ROOT / "LICENSE").read_text()
    assert "Attribution Assurance License" in txt
    assert "tommyz4" in txt


def test_notice_has_attribution():
    txt = (ROOT / "NOTICE").read_text()
    assert "enforce-cpg — © 2026 tommyz4 — https://github.com/tommyz4/enforce-cpg" in txt


def test_no_other_license_named():
    for name in ("README.md", "pyproject.toml"):
        t = (ROOT / name).read_text()
        for banned in ("MIT License", "Apache License", "GPL", "BSD"):
            assert banned not in t, f"{banned} found in {name}"
