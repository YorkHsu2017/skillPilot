import copy

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
}


def _check(value, schema, path, errors):
    expected = schema.get("type")
    if expected and not _TYPES[expected](value):
        errors.append(f"{path}: expected {expected}")
        return value
    if expected == "object":
        props = schema.get("properties", {})
        out = {}
        for key, item in value.items():
            if key in props:
                out[key] = _check(item, props[key], f"{path}.{key}", errors)
            elif schema.get("additional", False):
                out[key] = copy.deepcopy(item)
            else:
                errors.append(f"{path}.{key}: unknown key")
        for key, sub in props.items():
            if key in value:
                continue
            if "default" in sub:
                out[key] = copy.deepcopy(sub["default"])
            elif key in schema.get("required", []):
                errors.append(f"{path}.{key}: missing required key")
        return out
    if expected == "array":
        return [_check(item, schema.get("items", {}), f"{path}[{i}]", errors) for i, item in enumerate(value)]
    return copy.deepcopy(value)


def validate(data, schema):
    errors = []
    normalized = _check(data, schema, "$", errors)
    return normalized, sorted(errors)
