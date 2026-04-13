# Computed Field Before/After Access Design

## Summary

Allow computed field expressions in CDC mappings to reference both the before and after column images, enabling delta calculations like `after['QTY'] - before['QTY']`.

## Change

Modify `_evaluate_computed_field` in `ct_csnx/transformer.py` to accept `before` and `after` dicts and inject them into the eval namespace alongside the existing flat row columns.

### Current behavior

```python
def _evaluate_computed_field(row: dict, cf: ComputedField) -> object:
    safe_builtins = {"float": float, "int": int, "str": str, "bool": bool, "len": len, "abs": abs, "round": round}
    result = eval(cf.expression, {"__builtins__": safe_builtins}, row)
    return result
```

Only `row` (after image for INSERT/UPDATE, before image for DELETE) is available.

### New behavior

```python
def _evaluate_computed_field(row: dict, cf: ComputedField, before: dict, after: dict) -> object:
    safe_builtins = {"float": float, "int": int, "str": str, "bool": bool, "len": len, "abs": abs, "round": round}
    context = dict(row)
    context["before"] = before
    context["after"] = after
    result = eval(cf.expression, {"__builtins__": safe_builtins}, context)
    return result
```

- Flat row columns remain in namespace (backward compatible)
- `before` dict: the before image (`{}` for INSERTs)
- `after` dict: the after image (`{}` for DELETEs)

### Call site change in `transform_event`

`before_row` and `after_row` already exist at lines 161-162. Pass them through:

```python
# Before
data[cf.target_field] = _evaluate_computed_field(row, cf)

# After
data[cf.target_field] = _evaluate_computed_field(row, cf, before_row, after_row)
```

### Example expressions

```python
# Delta calculation
"after['QTY'] - before['QTY']"

# Safe delta with fallback
"(after.get('QTY', 0) or 0) - (before.get('QTY', 0) or 0)"

# String concat (unchanged, still works)
"str(CPY_CD) + '-' + str(WHSE)"
```

## Files modified

| File | Change |
|------|--------|
| `ct_csnx/transformer.py` | Update `_evaluate_computed_field` signature and eval context; update call site in `transform_event` |

## No changes needed

- No model changes
- No API changes
- No config UI changes
- No Docker rebuild needed (cdc-service rebuilds on `docker compose up --build`)
