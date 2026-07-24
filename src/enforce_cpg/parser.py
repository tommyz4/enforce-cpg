"""Tree-sitter parser wrapper for DayZ Enforce Script.

Loads the ``tree-sitter-enforce`` grammar (installed as a git dependency,
see ``docs/grammar-notes.md``) and exposes a tiny convenience API used by
the rest of the pipeline.
"""

import tree_sitter_enforce as tse
from tree_sitter import Language, Parser, Tree

_LANGUAGE = Language(tse.language())


def get_parser() -> Parser:
    """Return a fresh Parser configured for the Enforce grammar."""
    p = Parser()
    p.language = _LANGUAGE
    return p


def parse(src: bytes) -> Tree:
    """Parse Enforce source bytes into a tree-sitter Tree."""
    return get_parser().parse(src)


def has_errors(tree: Tree) -> bool:
    """True if the tree contains any ERROR or MISSING nodes."""
    return tree.root_node.has_error
