"""Find structurally identical Python function definitions."""

import ast
import copy
from collections import defaultdict
from collections.abc import Mapping


def _body(node):
    body = node.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        return body[1:]
    return body


def _stub(body):
    if len(body) != 1:
        return False
    statement = body[0]
    if isinstance(statement, ast.Pass):
        return True
    if isinstance(statement, ast.Expr):
        return (
            isinstance(statement.value, ast.Constant)
            and statement.value.value is Ellipsis
        )
    if isinstance(statement, ast.Raise):
        exc = statement.exc
        if isinstance(exc, ast.Call):
            exc = exc.func
        return isinstance(exc, ast.Name) and exc.id == "NotImplementedError"
    return False


def _statement_count(body):
    count = 0

    def visit(node):
        nonlocal count
        if isinstance(node, ast.stmt):
            count += 1
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    for statement in body:
        visit(statement)
    return count


def find_duplicates(sources: Mapping[str, str], min_statements: int = 3) -> list[dict]:
    """Return stable syntax errors and structural duplicate-function candidates."""
    if isinstance(min_statements, bool) or not isinstance(min_statements, int):
        raise TypeError("min_statements must be a positive integer")
    if min_statements < 1:
        raise ValueError("min_statements must be a positive integer")

    groups = defaultdict(list)
    diagnostics = []
    for path in sorted(sources):
        try:
            tree = ast.parse(sources[path], filename=path)
        except SyntaxError as error:
            diagnostics.append(
                {
                    "code": "python-syntax",
                    "severity": "error",
                    "path": path,
                    "line": error.lineno or 1,
                    "message": error.msg,
                    "related": [],
                }
            )
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = _body(node)
            if _stub(body) or _statement_count(body) < min_statements:
                continue
            normalized = copy.deepcopy(node)
            normalized.name = ""
            normalized.body = _body(normalized)
            key = ast.dump(normalized, include_attributes=False)
            groups[key].append({"path": path, "line": node.lineno, "name": node.name})

    for locations in groups.values():
        if len(locations) < 2:
            continue
        locations.sort(key=lambda item: (item["path"], item["line"], item["name"]))
        first = locations[0]
        diagnostics.append(
            {
                "code": "duplicate-function",
                "severity": "warning",
                "path": first["path"],
                "line": first["line"],
                "message": "函数结构重复候选，请检查是否需要合并。",
                "related": locations,
            }
        )
    return sorted(
        diagnostics,
        key=lambda item: (item["path"], item["line"], item["code"], item["message"]),
    )
