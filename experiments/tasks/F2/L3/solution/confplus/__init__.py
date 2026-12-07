import copy
import re

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
}


def _constraints(value, schema, path, errors):
    if "enum" in schema and not any(type(value) is type(o) and value == o for o in schema["enum"]):
        errors.append(f"{path}: value not allowed")
    if _TYPES["number"](value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: must be >= {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: must be <= {schema['maximum']}")
    if isinstance(value, str) and "pattern" in schema and not re.fullmatch(schema["pattern"], value):
        errors.append(f"{path}: does not match pattern")


def _check(value, schema, path, errors):
    expected = schema.get("type")
    if expected and not _TYPES[expected](value):
        errors.append(f"{path}: expected {expected}")
        return value
    _constraints(value, schema, path, errors)
    if isinstance(value, dict) and expected == "object":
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
        for trigger, needed in schema.get("dependencies", {}).items():
            if trigger in value and value[trigger] is not None and value[trigger] is not False:
                errors.extend(f"{path}.{key}: required by {trigger}" for key in needed if key not in out)
        return out
    if isinstance(value, list) and expected == "array":
        return [_check(item, schema.get("items", {}), f"{path}[{i}]", errors) for i, item in enumerate(value)]
    return copy.deepcopy(value)


def validate(data, schema):
    errors = []
    normalized = _check(data, schema, "$", errors)
    return normalized, sorted(errors)
