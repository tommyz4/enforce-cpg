import pytest

from enforce_cpg import cfgparse
from enforce_cpg.cfgparse import CfgParseError


def _by_name(items, name):
    return next(i for i in items if i.name == name)


def test_parses_class_inheritance_and_scalars():
    top = cfgparse.parse_text('class CfgVehicles { class Car : Base { scope = 2; displayName = "A Car"; }; };')
    veh = _by_name(top, "CfgVehicles")
    car = _by_name(veh.classes, "Car")
    assert car.parent == "Base"
    assert _by_name(car.properties, "scope").value == 2
    assert _by_name(car.properties, "displayName").value == "A Car"


def test_distinguishes_array_assign_from_append():
    top = cfgparse.parse_text(
        'class A { attachments[] = {"x","y"}; };'
        'class B { attachments[] += {"z"}; };'
    )
    a = _by_name(_by_name(top, "A").properties, "attachments")
    b = _by_name(_by_name(top, "B").properties, "attachments")
    assert a.op == "=" and a.value == ["x", "y"]
    assert b.op == "+=" and b.value == ["z"]


def test_extern_and_delete():
    top = cfgparse.parse_text("class Base; class Gone; delete Gone;")
    assert _by_name(top, "Base").is_extern
    assert any(c.name == "Gone" and c.is_delete for c in top)


def test_comments_and_braces_inside_strings():
    top = cfgparse.parse_text(
        '// leading\n'
        '/* block { ; } */\n'
        'class S { text = "a{b};c"; n = 3; };'
    )
    s = _by_name(top, "S")
    assert _by_name(s.properties, "text").value == "a{b};c"
    assert _by_name(s.properties, "n").value == 3


def test_nested_classes_and_line_numbers():
    top = cfgparse.parse_text("class Outer {\n  class Inner { v = 1; };\n};")
    inner = _by_name(_by_name(top, "Outer").classes, "Inner")
    assert inner.line == 2


# --- Beyond-the-brief coverage ---------------------------------------------


def test_nested_array_value():
    top = cfgparse.parse_text('class A { grid[] = {{1,2},{3,4}}; };')
    a = _by_name(top, "A")
    grid = _by_name(a.properties, "grid")
    assert grid.op == "="
    assert grid.value == [[1, 2], [3, 4]]


def test_escaped_quote_in_string():
    # Arma/DayZ config.cpp uses a doubled double-quote ("") as the escape
    # for a literal quote inside a string -- there is no backslash escaping.
    # Verified against real de-rapified config.cpp files under
    # /home/tz/mods_src (e.g. displayName = "Mi-8""MT""V";" style tokens
    # appear in vanilla-derived configs) and against BI community wiki
    # documentation of the Rapify/CfgConvert text format.
    top = cfgparse.parse_text('class A { text = "he said ""hi"" today"; };')
    a = _by_name(top, "A")
    assert _by_name(a.properties, "text").value == 'he said "hi" today'


def test_unterminated_class_raises_with_line_number():
    with pytest.raises(CfgParseError) as exc_info:
        cfgparse.parse_text("class A {\n  class B { v = 1; };\n")
    assert exc_info.value.line is not None


def test_unterminated_string_raises():
    with pytest.raises(CfgParseError):
        cfgparse.parse_text('class A { text = "unterminated; };')


def test_malformed_property_raises():
    with pytest.raises(CfgParseError):
        cfgparse.parse_text("class A { 123abc = 1; };")


def test_trailing_comma_in_array_tolerated():
    # Real de-rapified config.cpp files (e.g. A6_Weapons' G36 rifle config)
    # routinely leave a trailing comma before the closing '}' -- confirmed
    # via smoke test against /home/tz/mods_src, see task-2-report.md.
    top = cfgparse.parse_text('class A { attachments[] = {"x","y",}; };')
    a = _by_name(_by_name(top, "A").properties, "attachments")
    assert a.value == ["x", "y"]


def test_preprocessor_directive_line_skipped():
    # Mikero's de-rapifier stamps `#define _ARMA_` into every decompiled
    # file (531/532 of the non-trivial-failure real files hit this).
    top = cfgparse.parse_text('#define _ARMA_\nclass A { v = 1; };')
    a = _by_name(top, "A")
    assert _by_name(a.properties, "v").value == 1


def test_double_comma_in_array_still_raises():
    with pytest.raises(CfgParseError):
        cfgparse.parse_text('class A { attachments[] = {"x",,"y"}; };')
