"""
Helpers for structure rules that need to know which names a PMD script reads.

Several page failures only show up in the tenant: the build passes, and the page then
stops with "Unknown Variable found: <name>" because a script read a widget or an
endpoint before it existed. Catching those statically needs three facts about a script:
which free names it reads, which names it declares itself, and which functions the
page-level script defines. These helpers answer those from the Lark AST.

This module deliberately defines no Rule subclass, so rule discovery ignores it.
"""
import re
from typing import Any, Dict, Generator, Optional, Set, Tuple

from lark import Token, Tree

# The interpolations of a backtick template literal: `... {{ expression }} ...`
_TEMPLATE_HOLE = re.compile(r"\{\{(.*?)\}\}", re.S)
_FUNCTION_NODES = ("function_expression", "arrow_function_expression")
_MAX_CALL_DEPTH = 5


def _parse(script: str) -> Optional[Tree]:
    """Parse a script fragment, returning None when it is not valid PMD script."""
    from ....pmd_script_parser import parse_with_preprocessor
    try:
        result = parse_with_preprocessor(script)
    except Exception:
        return None
    return result if isinstance(result, Tree) else None


def strip_script_wrappers(value: Any) -> Optional[str]:
    """Return the script inside a ``<% ... %>`` value, or None when the value is not one script block."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.startswith("<%") and text.endswith("%>") and text.count("<%") == 1:
        return text[2:-2].strip() or None
    return None


def parse_script_value(value: Any) -> Optional[Tree]:
    """Parse a PMD property value that is a single ``<% ... %>`` block."""
    script = strip_script_wrappers(value)
    return _parse(script) if script else None


def referenced_names(ast: Optional[Tree]) -> Set[str]:
    """
    Every name the script reads as a variable.

    ``header.setValue(n1.value)`` reads ``header`` and ``n1``; ``setValue`` and ``value``
    are member names and are not included. Names interpolated into a backtick template
    literal (``{{ worker.id }}``) are included.
    """
    names: Set[str] = set()
    if not isinstance(ast, Tree):
        return names
    for node in ast.iter_subtrees():
        if node.data == "identifier_expression":
            names.update(str(child) for child in node.children if isinstance(child, Token))
        elif node.data == "literal_expression":
            for child in node.children:
                text = str(child)
                if isinstance(child, Token) and text.startswith("`"):
                    for hole in _TEMPLATE_HOLE.findall(text):
                        names |= referenced_names(_parse(hole.strip()))
    return names


def _parameters(function_node: Tree) -> Set[str]:
    """The parameter names of a function or arrow function node."""
    params: Set[str] = set()
    for child in function_node.children:
        if isinstance(child, Token) and child.type == "IDENTIFIER":
            params.add(str(child))
        elif isinstance(child, Tree) and child.data == "formal_parameter_list":
            params.update(str(token) for token in child.children if isinstance(token, Token))
    return params


def declared_names(ast: Optional[Tree]) -> Set[str]:
    """Names the script introduces itself: var/let/const declarations and function parameters."""
    names: Set[str] = set()
    if not isinstance(ast, Tree):
        return names
    for node in ast.iter_subtrees():
        if node.data == "variable_declaration":
            first = node.children[0] if node.children else None
            if isinstance(first, Token):
                names.add(str(first))
        elif node.data in _FUNCTION_NODES:
            names |= _parameters(node)
    return names


def page_functions(ast: Optional[Tree]) -> Dict[str, Tuple[Set[str], Tree]]:
    """
    Functions defined by the page-level script, as ``{name: (parameter names, function node)}``.

    Covers ``var f = function(a) {...}`` and ``const f = (a) => ...``.
    """
    functions: Dict[str, Tuple[Set[str], Tree]] = {}
    if not isinstance(ast, Tree):
        return functions
    for node in ast.iter_subtrees():
        if node.data != "variable_declaration" or len(node.children) < 2:
            continue
        name, value = node.children[0], node.children[1]
        if isinstance(name, Token) and isinstance(value, Tree) and value.data in _FUNCTION_NODES:
            functions[str(name)] = (_parameters(value), value)
    return functions


def names_read_through(function_name: str, functions: Dict[str, Tuple[Set[str], Tree]],
                       _depth: int = 0, _seen: Optional[Set[str]] = None) -> Set[str]:
    """
    Names a page function reads from outside itself, following calls to other page functions.

    Parameters and local declarations of each function are left out, so what remains is
    what the function takes from the page: endpoints, widgets, page variables.
    """
    seen = _seen if _seen is not None else set()
    if function_name in seen or function_name not in functions or _depth > _MAX_CALL_DEPTH:
        return set()
    seen.add(function_name)
    _, node = functions[function_name]
    outside = referenced_names(node) - declared_names(node)
    for called in list(outside & set(functions)):
        outside |= names_read_through(called, functions, _depth + 1, seen)
    return outside


def iter_pmd_widgets(rule, pmd_model) -> Generator[Tuple[Dict[str, Any], str], None, None]:
    """
    Yield ``(widget, path)`` for every widget of a PMD page, in document order.

    ``rule`` supplies ``traverse_presentation_structure``; sections and the ``tabs`` list
    are both covered.
    """
    if not pmd_model.presentation:
        return
    for section_name, section_data in pmd_model.presentation.__dict__.items():
        if isinstance(section_data, dict):
            for widget, path, _index, _parent, _container in rule.traverse_presentation_structure(section_data, section_name):
                if isinstance(widget, dict):
                    yield widget, path
        elif isinstance(section_data, list):
            for i, item in enumerate(section_data):
                if isinstance(item, dict):
                    for widget, path, _index, _parent, _container in rule.traverse_presentation_structure(item, f"{section_name}.{i}"):
                        if isinstance(widget, dict):
                            yield widget, path


def pmd_widget_ids(rule, pmd_model) -> Set[str]:
    """The ``id`` of every widget on a PMD page."""
    return {widget["id"] for widget, _ in iter_pmd_widgets(rule, pmd_model)
            if isinstance(widget.get("id"), str) and widget["id"]}
