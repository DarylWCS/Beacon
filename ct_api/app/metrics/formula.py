"""Safe arithmetic-over-accumulators formula evaluation.

Parses with ast in eval mode and walks a strict node whitelist; raw strings are
never eval()'d.
"""

import ast


class FormulaError(ValueError):
    """Raised for an unsafe/unparseable formula or an unknown referenced id."""


_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd,
)


def _parse(formula: str) -> ast.Expression:
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"invalid formula: {formula!r}") from e
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise FormulaError(f"disallowed expression element: {type(node).__name__}")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            raise FormulaError("only numeric literals are allowed")
    return tree


def referenced_accumulator_ids(formula: str) -> set[str]:
    tree = _parse(formula)
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}


def _eval(node: ast.AST, values: dict[str, float | None]) -> float | None:
    if isinstance(node, ast.Expression):
        return _eval(node.body, values)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in values:
            raise FormulaError(f"unknown accumulator id: {node.id}")
        v = values[node.id]
        return None if v is None else float(v)
    if isinstance(node, ast.UnaryOp):
        operand = _eval(node.operand, values)
        if operand is None:
            return None
        return -operand if isinstance(node.op, ast.USub) else +operand
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, values), _eval(node.right, values)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return None if right == 0 else left / right
        raise FormulaError(f"disallowed operator: {type(node.op).__name__}")
    raise FormulaError(f"disallowed expression element: {type(node).__name__}")


def evaluate(formula: str, values: dict[str, float | None]) -> float | None:
    return _eval(_parse(formula), values)
