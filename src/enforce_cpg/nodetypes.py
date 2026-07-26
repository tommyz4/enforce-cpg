"""Grammar node-type / field-name map for tree-sitter-enforce.

Every value below is an **observed** node ``type`` or child **field** name from
real parsed trees, recorded in ``docs/grammar-notes.md`` (Task 2) and re-verified
against live parse trees in Task 7. Do not guess — these must track grammar-notes.

Grammar pin: tree-sitter-enforce commit d222ea5 (version 0.4.0, ABI 15).
"""

NODE_TYPES: dict[str, str | list[str]] = {
    # Declarations (node `type`)
    "class_decl": "decl_class",
    "method_decl": "decl_method",  # both class methods AND top-level functions
    "field_decl": "decl_field",
    "enum_decl": "decl_enum",
    "enum_member": "enum_member",
    "typedef_decl": "typedef",
    # `decl_method` doubles as free function; disambiguate by parent node type.
    "func_decl": "decl_method",
    "compilation_unit": "compilation_unit",
    "class_body": "class_body",
    "enum_body": "enum_body",
    # Modifiers (child nodes; their text is the keyword)
    "class_modifier": "class_modifier",
    "modded_modifier": "modded",  # anon token inside class_modifier
    "method_modifier": "method_modifier",
    "field_modifier": "field_modifier",
    # Expressions
    "call_expr": "invokation",
    "member_expr": "member_access",
    "super_expr": "super",
    "this_expr": "this",
    "identifier": "identifier",
    # Field names (used with node.child_by_field_name / children_by_field_name)
    "f_typename": "typename",  # class + enum name
    "f_body": "body",
    "f_superclass": "superclass",  # extends / colon base class
    "f_return_type": "return_type",
    "f_name": "name",
    "f_type": "type",
    "f_value": "value",
    "f_alias": "alias",  # typedef alias name
    "f_instance": "instance",  # invokation receiver (super/this/expr)
    "f_invoked": "invoked",  # invokation callee identifier
    "f_accessed": "accessed",  # member_access object
    "f_member": "member",  # member_access member identifier
    "params": "formal_parameters",
    # Method/field modifier keywords we surface in attrs["modifiers"]
    "modifiers": ["override", "static", "proto", "private", "protected", "const", "ref", "autoptr", "native", "event", "external", "local", "sealed"],
    # BI config (config.cpp / config.bin) declaration node kinds -- see
    # extract.py's extract_config (config-ingestion Task 4). Not tree-sitter
    # grammar node types like everything above; listed here anyway so all
    # graph node-kind strings live in one place.
    "cfg_class": "cfg_class",
    "cfg_property": "cfg_property",
}
