"""Safe arithmetic-over-accumulators formula evaluation.

Parses with ast in eval mode and walks a strict node whitelist; raw strings are
never eval()'d. Besides + - * / and unary minus, a small set of pure functions is
allowed -- IF, CLAMP, MIN, MAX, ABS -- with comparisons and and/or permitted only
as the condition of IF.
"""

import ast

_FUNCTIONS = {"IF", "CLAMP", "MIN", "MAX", "ABS"}
_FUNC_ARITY = {"IF": (3, 3), "CLAMP": (3, 3), "MIN": (1, None), "MAX": (1, None), "ABS": (1, 1)}


class FormulaError(ValueError):
    """Raised for an unsafe/unparseable formula or an unknown referenced id."""


_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd,
    ast.Call, ast.Compare, ast.BoolOp, ast.And, ast.Or, ast.Not,
    ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq,
)


def _func_name(node: ast.Call) -> str:
    if not isinstance(node.func, ast.Name):
        raise FormulaError("only plain function names are allowed")
    name = node.func.id.upper()
    if name not in _FUNCTIONS:
        raise FormulaError(f"unknown function: {node.func.id}")
    if node.keywords:
        raise FormulaError("keyword arguments are not allowed")
    lo, hi = _FUNC_ARITY[name]
    if len(node.args) < lo or (hi is not None and len(node.args) > hi):
        raise FormulaError(f"{name} takes {lo if hi == lo else f'{lo}+'} argument(s)")
    return name


def _check(node: ast.AST, in_condition: bool) -> None:
    """Walk the tree enforcing the whitelist. Comparisons and and/or are legal only
    inside the first argument of IF (or nested within such a condition)."""
    if not isinstance(node, _ALLOWED_NODES):
        raise FormulaError(f"disallowed expression element: {type(node).__name__}")
    if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)) or isinstance(node, ast.Constant) and isinstance(node.value, bool):
        raise FormulaError("only numeric literals are allowed")
    if isinstance(node, (ast.Compare, ast.BoolOp)) and not in_condition:
        raise FormulaError("comparisons are only allowed inside IF(condition, ...)")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) and not in_condition:
        raise FormulaError("'not' is only allowed inside IF(condition, ...)")
    if isinstance(node, ast.Call):
        name = _func_name(node)
        for i, arg in enumerate(node.args):
            _check(arg, in_condition=(name == "IF" and i == 0))
        return
    for child in ast.iter_child_nodes(node):
        _check(child, in_condition)


def _parse(formula: str) -> ast.Expression:
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"invalid formula: {formula!r}") from e
    _check(tree, in_condition=False)
    return tree


def referenced_accumulator_ids(formula: str) -> set[str]:
    tree = _parse(formula)
    func_names = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and id(n) not in func_names}


def _cmp(op: ast.cmpop, a: float, b: float) -> bool:
    if isinstance(op, ast.Lt):
        return a < b
    if isinstance(op, ast.LtE):
        return a <= b
    if isinstance(op, ast.Gt):
        return a > b
    if isinstance(op, ast.GtE):
        return a >= b
    if isinstance(op, ast.Eq):
        return a == b
    if isinstance(op, ast.NotEq):
        return a != b
    raise FormulaError(f"disallowed comparison: {type(op).__name__}")


def _eval(node: ast.AST, values: dict[str, float | None]):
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
        if isinstance(node.op, ast.Not):
            return not operand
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
    if isinstance(node, ast.Compare):
        left = _eval(node.left, values)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval(comp, values)
            if left is None or right is None:
                return None
            if not _cmp(op, left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.BoolOp):
        results = [_eval(v, values) for v in node.values]
        if any(r is None for r in results):
            return None
        return all(results) if isinstance(node.op, ast.And) else any(results)
    if isinstance(node, ast.Call):
        name = _func_name(node)
        args = [_eval(a, values) for a in node.args]
        if name == "IF":
            cond, a, b = args
            if cond is None:
                return None
            return a if cond else b
        if any(a is None for a in args):
            return None
        if name == "CLAMP":
            x, lo, hi = args
            return min(max(x, lo), hi)
        if name == "MIN":
            return min(args)
        if name == "MAX":
            return max(args)
        if name == "ABS":
            return abs(args[0])
    raise FormulaError(f"disallowed expression element: {type(node).__name__}")


def evaluate(formula: str, values: dict[str, float | None]) -> float | None:
    result = _eval(_parse(formula), values)
    if isinstance(result, bool):
        return float(result)
    return result
