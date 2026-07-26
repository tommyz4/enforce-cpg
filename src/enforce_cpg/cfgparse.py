"""Hand-written recursive-descent parser for config text (issue
#config-ingestion, Task 2).

Parses the *text* form of an Arma/DayZ ``config.cpp`` -- as opposed to the
binary "rapified" form a ``.pbo`` may ship instead, which Task 3 reads with
a separate module that builds the identical :mod:`enforce_cpg.cfgast` AST.

This is deliberately **not** built on the project's Enforce Script
tree-sitter grammar: that grammar does not model the config-only ``[] =``
/ ``[] +=`` array-property syntax, and (verified 2026-07-25) it reports
``has_error = False`` on config-text input it does not actually
understand -- i.e. it fails silently, which is the one failure mode this
project exists to eliminate. A small hand-rolled tokenizer + parser gives
us an explicit grammar and a real :class:`CfgParseError` instead.

Grammar (see the design doc for the full derivation):

    unit       := (classdecl | deletestmt)*
    classdecl  := "class" IDENT [":" IDENT] ("{" member* "}")? ";"
    deletestmt := "delete" IDENT ";"
    member     := classdecl | deletestmt | property
    property   := IDENT ( "[]" ("=" | "+=") arrayval | "=" scalarval ) ";"
    arrayval   := "{" (value ("," value)* ","?)? "}"
    value      := scalarval | arrayval
    scalarval  := INT | FLOAT | STRING

``member`` additionally accepts ``deletestmt`` beyond the brief's minimal
grammar: real Arma configs commonly delete a previously-declared *nested*
class from inside a parent block (e.g. ``class CfgWeapons { delete
SomeGun; };``), not only at the top level, so a class body treats
``delete`` exactly like it does at the top level. ``arrayval`` also
accepts one trailing comma before the closing ``}`` beyond the brief's
grammar (``{"a","b",}``) -- both extensions were forced by smoke-testing
real files (see below), not invented speculatively.

Two more constructs turned up smoke-testing 726 real de-rapified
``config.cpp`` files under ``/home/tz/mods_src`` (see the Task 2 report
for the exact command and per-file results):

* **C-preprocessor directive lines** (a line whose first non-blank
  character is ``#`` -- anchored to column 0 modulo leading whitespace; a
  mid-line ``#`` is not a directive and raises like any other unexpected
  character). The only directive observed in the sampled corpus is the
  argument-less ``#define _ARMA_`` marker Mikero's de-rapifier stamps into
  every decompiled file, and that (and any other non-``#include``
  directive) is **skipped verbatim** (to its terminating, non-escaped
  newline; backslash-continued directive lines are also skipped in full).
  ``#include`` is handled differently: it is **rejected** with
  :class:`CfgParseError` rather than silently skipped, because unlike
  ``#define`` a skipped ``#include`` silently discards whatever classes
  the included file would have contributed -- exactly the "fails
  silently" failure mode this project exists to eliminate. This module
  does **not** implement macro expansion or ``#include`` resolution --
  splicing another file's text in or substituting a macro's value is a
  distinct, file-system-aware feature with its own correctness questions
  (relative-path resolution, recursive includes, multi-file layering)
  that has no test coverage here and does not belong bundled into a
  single-string text parser. Loud-unsupported beats lossy-silent: a
  config that actually needs ``#include`` gets a clear error naming the
  line, not a quietly incomplete AST.

Two escape/tolerance details, confirmed by the same smoke test plus
documented BI config/SQF string syntax:

* A doubled double-quote (``""``) inside a string literal is the escape
  for a literal ``"`` -- there is no backslash escaping. No real file in
  the sampled corpus exercised this (only bare ``""`` empty strings turned
  up), so this is implemented from the documented format, not observed
  in the wild; it is covered by a dedicated unit test.
* Numbers may be int, float (``1.5``, ``.5``, ``1.`` all seen or valid per
  spec) or negative (``-0.18`` etc., common in the sampled corpus for
  physics/armor tuning values). No hex literals or scientific notation
  were observed in the corpus, so neither is special-cased -- a bare
  ``0x...`` token raises :class:`CfgParseError` rather than being
  silently accepted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .cfgast import ConfigClass, ConfigProperty

__all__ = ["CfgParseError", "parse_text"]


class CfgParseError(Exception):
    """Malformed config text. Always carries the 1-based ``line`` it was
    detected on -- callers must not have to re-scan the input to report
    where parsing failed."""

    def __init__(self, message: str, line: int):
        super().__init__(f"line {line}: {message}")
        self.message = message
        self.line = line


# --- Tokenizer --------------------------------------------------------------

_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# A dot or an exponent is required, so a bare "123" never matches here and
# falls through to _INT_RE instead.
_FLOAT_RE = re.compile(
    r"-?(?:\d+\.\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)"
)
_INT_RE = re.compile(r"-?\d+")

_SINGLE_PUNCT = "{};,:[]="


@dataclass(frozen=True)
class _Token:
    kind: str  # "ident" | "int" | "float" | "string" | "punct" | "eof"
    text: str
    value: object
    line: int


_DIRECTIVE_KEYWORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _tokenize(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    pos = 0
    line = 1
    n = len(text)
    # True only while every character seen since the last newline (or the
    # start of the file) has been whitespace -- i.e. we are positioned at
    # what would be the "first non-blank character" of the current line,
    # per the module docstring's definition of a directive line. Anything
    # else (a comment, a token, ...) clears it for the rest of the line.
    at_line_start = True
    while pos < n:
        ch = text[pos]

        if ch in " \t\r":
            pos += 1
            continue
        if ch == "\n":
            line += 1
            pos += 1
            at_line_start = True
            continue

        if ch == "/" and pos + 1 < n and text[pos + 1] == "/":
            end = text.find("\n", pos)
            pos = n if end == -1 else end
            at_line_start = False
            continue

        if ch == "/" and pos + 1 < n and text[pos + 1] == "*":
            start_line = line
            end = text.find("*/", pos + 2)
            if end == -1:
                raise CfgParseError("unterminated block comment", start_line)
            line += text.count("\n", pos, end)
            pos = end + 2
            at_line_start = False
            continue

        if ch == "#" and at_line_start:
            # C-preprocessor directive line, anchored to column 0 (modulo
            # leading whitespace) per the module docstring. `#include` is
            # rejected loudly -- see the module docstring for why silently
            # dropping it would be worse than not supporting it. Any other
            # directive (observed: Mikero de-rapifier's `#define _ARMA_`
            # marker) is skipped verbatim.
            directive_line = line
            j = pos + 1
            while j < n and text[j] in " \t":
                j += 1
            m = _DIRECTIVE_KEYWORD_RE.match(text, j)
            keyword = m.group(0) if m else ""
            if keyword == "include":
                raise CfgParseError(
                    "#include is not supported (no macro/#include resolution "
                    "in this parser -- see module docstring)",
                    directive_line,
                )
            while True:
                end = text.find("\n", pos)
                if end == -1:
                    pos = n
                    break
                k = end - 1
                while k >= pos and text[k] in " \t\r":
                    k -= 1
                if k >= pos and text[k] == "\\":
                    # backslash-continued directive: this newline is part
                    # of the directive, keep scanning from the next line
                    line += 1
                    pos = end + 1
                    continue
                pos = end  # leave the newline for the main loop to count
                break
            at_line_start = False
            continue

        if ch == '"':
            start_line = line
            pos += 1
            chars: list[str] = []
            while True:
                if pos >= n:
                    raise CfgParseError("unterminated string literal", start_line)
                c = text[pos]
                if c == '"':
                    if pos + 1 < n and text[pos + 1] == '"':
                        chars.append('"')
                        pos += 2
                        continue
                    pos += 1
                    break
                if c == "\n":
                    line += 1
                chars.append(c)
                pos += 1
            value = "".join(chars)
            tokens.append(_Token("string", value, value, start_line))
            at_line_start = False
            continue

        if ch.isalpha() or ch == "_":
            m = _IDENT_RE.match(text, pos)
            assert m is not None
            ident = m.group(0)
            tokens.append(_Token("ident", ident, ident, line))
            pos = m.end()
            at_line_start = False
            continue

        looks_numeric = ch.isdigit() or (
            ch in ".-" and pos + 1 < n and text[pos + 1].isdigit()
        )
        if looks_numeric:
            m = _FLOAT_RE.match(text, pos)
            if m is not None:
                tokens.append(_Token("float", m.group(0), float(m.group(0)), line))
                pos = m.end()
                at_line_start = False
                continue
            m = _INT_RE.match(text, pos)
            if m is not None:
                tokens.append(_Token("int", m.group(0), int(m.group(0)), line))
                pos = m.end()
                at_line_start = False
                continue
            raise CfgParseError(f"malformed number near {text[pos:pos + 10]!r}", line)

        if text[pos:pos + 2] == "+=":
            tokens.append(_Token("punct", "+=", None, line))
            pos += 2
            at_line_start = False
            continue

        if ch in _SINGLE_PUNCT:
            tokens.append(_Token("punct", ch, None, line))
            pos += 1
            at_line_start = False
            continue

        raise CfgParseError(f"unexpected character {ch!r}", line)

    tokens.append(_Token("eof", "", None, line))
    return tokens


# --- Parser -------------------------------------------------------------


class _Parser:
    def __init__(self, tokens: list[_Token]):
        self._tokens = tokens
        self._i = 0

    def _peek(self) -> _Token:
        return self._tokens[self._i]

    def _advance(self) -> _Token:
        tok = self._tokens[self._i]
        if tok.kind != "eof":
            self._i += 1
        return tok

    @staticmethod
    def _describe(tok: _Token) -> str:
        if tok.kind == "eof":
            return "end of input"
        return f"{tok.kind} {tok.text!r}"

    def _check_punct(self, text: str) -> bool:
        tok = self._peek()
        return tok.kind == "punct" and tok.text == text

    def _match_punct(self, text: str) -> bool:
        if self._check_punct(text):
            self._advance()
            return True
        return False

    def _expect_punct(self, text: str) -> _Token:
        tok = self._peek()
        if not (tok.kind == "punct" and tok.text == text):
            raise CfgParseError(f"expected {text!r}, got {self._describe(tok)}", tok.line)
        return self._advance()

    def _expect_ident(self) -> str:
        tok = self._peek()
        if tok.kind != "ident":
            raise CfgParseError(f"expected identifier, got {self._describe(tok)}", tok.line)
        self._advance()
        return tok.text

    def _is_keyword(self, kw: str) -> bool:
        tok = self._peek()
        return tok.kind == "ident" and tok.text == kw

    # -- grammar productions ------------------------------------------------

    def parse_unit(self) -> list[ConfigClass]:
        top: list[ConfigClass] = []
        while self._peek().kind != "eof":
            if self._is_keyword("class"):
                top.append(self._parse_class())
            elif self._is_keyword("delete"):
                top.append(self._parse_delete())
            else:
                tok = self._peek()
                raise CfgParseError(
                    f"expected 'class' or 'delete', got {self._describe(tok)}", tok.line
                )
        return top

    def _parse_class(self) -> ConfigClass:
        class_tok = self._advance()  # the "class" keyword
        line = class_tok.line
        name = self._expect_ident()
        parent: str | None = None
        if self._match_punct(":"):
            parent = self._expect_ident()

        cls = ConfigClass(name=name, parent=parent, line=line)
        if self._match_punct("{"):
            while not self._check_punct("}"):
                if self._peek().kind == "eof":
                    raise CfgParseError(
                        f"unterminated class {name!r} (opened at line {line})",
                        self._peek().line,
                    )
                self._parse_member(cls)
            self._advance()  # "}"
            self._expect_punct(";")
        else:
            cls.is_extern = True
            self._expect_punct(";")
        return cls

    def _parse_delete(self) -> ConfigClass:
        delete_tok = self._advance()  # the "delete" keyword
        line = delete_tok.line
        name = self._expect_ident()
        self._expect_punct(";")
        return ConfigClass(name=name, parent=None, line=line, is_delete=True)

    def _parse_member(self, cls: ConfigClass) -> None:
        if self._is_keyword("class"):
            cls.classes.append(self._parse_class())
        elif self._is_keyword("delete"):
            cls.classes.append(self._parse_delete())
        else:
            cls.properties.append(self._parse_property())

    def _parse_property(self) -> ConfigProperty:
        name_tok = self._peek()
        if name_tok.kind != "ident":
            raise CfgParseError(
                f"expected property name, got {self._describe(name_tok)}", name_tok.line
            )
        self._advance()
        name = name_tok.text
        line = name_tok.line

        is_array = False
        if self._check_punct("["):
            self._advance()
            self._expect_punct("]")
            is_array = True

        if is_array:
            if self._match_punct("+="):
                op = "+="
            else:
                self._expect_punct("=")
                op = "="
            value: object = self._parse_arrayval()
        else:
            self._expect_punct("=")
            op = "="
            value = self._parse_scalarval()

        self._expect_punct(";")
        return ConfigProperty(name=name, op=op, value=value, line=line)

    def _parse_arrayval(self) -> list:
        self._expect_punct("{")
        items: list = []
        if not self._check_punct("}"):
            items.append(self._parse_value())
            while self._match_punct(","):
                if self._check_punct("}"):
                    break  # one trailing comma before '}' is tolerated (real files do this)
                items.append(self._parse_value())
        self._expect_punct("}")
        return items

    def _parse_value(self) -> object:
        if self._check_punct("{"):
            return self._parse_arrayval()
        return self._parse_scalarval()

    def _parse_scalarval(self) -> object:
        tok = self._peek()
        if tok.kind in ("int", "float", "string"):
            self._advance()
            return tok.value
        raise CfgParseError(f"expected a value, got {self._describe(tok)}", tok.line)


def parse_text(text: str) -> list[ConfigClass]:
    """Parse ``text`` (a ``config.cpp`` document) into its top-level
    :class:`~enforce_cpg.cfgast.ConfigClass` list.

    Raises :class:`CfgParseError` (carrying a 1-based line number) on any
    construct that isn't part of the grammar documented in this module --
    unrecognised input is never silently skipped.
    """

    tokens = _tokenize(text)
    return _Parser(tokens).parse_unit()
