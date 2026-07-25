from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

try:
    __version__ = _pkg_version("enforce-cpg")
except PackageNotFoundError:  # not installed (e.g. running from a raw source tree)
    __version__ = "0.0.0+unknown"

ATTRIBUTION = (
    "enforce-cpg — © 2026 tommyz4 — "
    "https://github.com/tommyz4/enforce-cpg (AAL)"
)
