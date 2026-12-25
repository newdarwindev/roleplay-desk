"""Check the two practice answers structurally. Never run submitted Python."""

import ast
import re

BASE = (
    "old_fields <= new_fields",
    "new_fields >= old_fields",
    "old_fields.issubset(new_fields)",
    "new_fields.issuperset(old_fields)",
    "not (old_fields - new_fields)",
    "not old_fields.difference(new_fields)",
    "len(old_fields - new_fields) == 0",
    "len(old_fields.difference(new_fields)) == 0",
)
COUNT = (
    "len(old_fields - new_fields)",
    "len(old_fields.difference(new_fields))",
    "len(old_fields) - len(old_fields & new_fields)",
    "len(old_fields) - len(old_fields.intersection(new_fields))",
)
GIVEN = {"old_fields": {"id", "name"}, "new_fields": {"id", "status"}}


def shape(expression):
    return ast.dump(ast.parse(expression, mode="eval").body)


ANSWERS = [{shape(expr) for expr in choices} for choices in (BASE, COUNT)]
OUTPUT = shape("print(result)")
MISSING = {shape("old_fields - new_fields"), shape("old_fields.difference(new_fields)")}


def assignment(text):
    """Allow the one-line solution or a runnable example using the given sets."""
    if not isinstance(text, str) or not text.strip() or len(text) > 2048:
        return None
    try:
        tree = ast.parse(text.strip())
        if len(tree.body) > 5 or sum(1 for _ in ast.walk(tree)) > 96:
            return None
        declarations = set()
        value = None
        for index, row in enumerate(tree.body):
            if (
                isinstance(row, ast.Expr)
                and index == len(tree.body) - 1
                and ast.dump(row.value) == OUTPUT
            ):
                continue
            if not (
                value is None
                and isinstance(row, ast.Assign)
                and len(row.targets) == 1
                and isinstance(row.targets[0], ast.Name)
            ):
                return None
            name = row.targets[0].id
            if name in declarations:
                return None
            if name in GIVEN:
                if (
                    not isinstance(row.value, ast.Set)
                    or not all(
                        isinstance(entry, ast.Constant) and type(entry.value) is str
                        for entry in row.value.elts
                    )
                    or {entry.value for entry in row.value.elts} != GIVEN[name]
                ):
                    return None
            elif name == "missing" and ast.dump(row.value) in MISSING:
                pass
            elif name == "result":
                value = ast.dump(row.value)
                if "missing" in declarations:
                    if value in (shape("not missing"), shape("len(missing) == 0")):
                        value = shape(BASE[0])
                    elif value == shape("len(missing)"):
                        value = shape(COUNT[0])
                    else:
                        return None
            else:
                return None
            declarations.add(name)
        return value
    except (SyntaxError, ValueError, RecursionError):
        return None


def validate(text, turn, previous):
    value = assignment(text)
    if value and previous == value:
        raise ValueError(
            "Change the check itself. The second result must count missing fields."
        )
    if value not in ANSWERS[turn]:
        if turn == 0:
            raise ValueError(
                "Assign result a subset test using old_fields and new_fields. Check the spelling and order."
            )
        raise ValueError(
            "Assign result the length of the set of old fields absent from new_fields."
        )
    return value


def example(markdown, turn):
    """Give the local editor only a complete Python block for this exercise."""
    markdown = markdown.replace("\r\n", "\n").replace("\r", "\n")
    for match in re.finditer(
        r"^```python(?:[ \t]+[^\n]*)?\n(.*?)^```[ \t]*$",
        markdown,
        re.MULTILINE | re.DOTALL,
    ):
        code = match[1].strip()
        if assignment(code) in ANSWERS[turn]:
            return code
    return ""
