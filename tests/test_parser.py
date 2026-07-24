from enforce_cpg import parser

SNIPPET = b"""
class Animal
{
    void Speak() {}
}
modded class Animal
{
    override void Speak() { super.Speak(); }
}
"""


def test_parses_without_errors():
    tree = parser.parse(SNIPPET)
    assert tree.root_node is not None
    assert parser.has_errors(tree) is False
