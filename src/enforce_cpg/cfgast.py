"""Shared config AST (issue #config-ingestion, Task 2).

A minimal, format-agnostic representation of an Arma/DayZ ``config.cpp``
document: nested classes with optional inheritance and a flat list of
scalar/array properties. Both the hand-written text parser in
:mod:`enforce_cpg.cfgparse` (Task 2) and the binary rapified-config reader
added in Task 3 build this same AST, so that Task 5's resolution logic
(class-inheritance + property override folding) works identically no
matter which source format a mod ships in.

The single most load-bearing field here is :attr:`ConfigProperty.op`: it is
the literal token spelling (``"="`` or ``"+="``), never normalised away or
collapsed to a bool, because Task 5 folds overrides by branching on exactly
this string (``=`` replaces a parent's array value, ``+=`` appends to it).

``line`` on both dataclasses is deliberately excluded from equality
comparison (``compare=False``): a rapified *binary* config carries no
source line numbers, so Task 3's binary reader records a placeholder
there, and Task 3's equivalence test (an AST built from text must equal
the AST built from the equivalent rapified binary) needs plain ``==`` to
ignore that field rather than requiring every call site to strip it out
by hand first.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["ConfigProperty", "ConfigClass"]


@dataclass
class ConfigProperty:
    """A single ``name = value;`` / ``name[] = {...};`` / ``name[] += {...};``
    statement inside a class body.

    ``op`` is always exactly ``"="`` or ``"+="`` -- see the module
    docstring for why this is never renamed, booleanised, or normalised.
    ``value`` is an ``int``, ``float``, ``str``, or (for array properties)
    a Python ``list`` whose elements may themselves be nested ``list``s.
    """

    name: str
    op: str
    value: object
    line: int = field(default=0, compare=False)


@dataclass
class ConfigClass:
    """A ``class Name [: Parent] { ... };`` block, or an extern forward
    declaration (``class Name;``, :attr:`is_extern` set) or a ``delete
    Name;`` statement (:attr:`is_delete` set, no body/properties/classes)."""

    name: str
    parent: str | None
    line: int = field(default=0, compare=False)
    properties: list[ConfigProperty] = field(default_factory=list)
    classes: list["ConfigClass"] = field(default_factory=list)
    is_extern: bool = False
    is_delete: bool = False
