import copy
import math
import re

_INT = re.compile(r"\s*[+-]?[0-9]+\s*")
_BOOL = {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}


def _convert(text, schema, path, errors):
    kind = schema.get("type")
    if kind == "array":
        if not text.strip():
            return []
        items = schema.get("items", {})
        return [_convert(part.strip(), items, f"{path}[{i}]", errors) for i, part in enumerate(text.split(","))]
    if kind == "integer":
        if _INT.fullmatch(text):
            return int(text)
    elif kind == "number":
        if _INT.fullmatch(text):
            return int(text)
        try:
            value = float(text)
            if math.isfinite(value):
                return value
        except ValueError:
            pass
    elif kind == "boolean":
        if text.strip().lower() in _BOOL:
            return _BOOL[text.strip().lower()]
    else:
        return text
    errors.append(f"{path}: expected {kind}")
    return text


def _place(tree, schema, parts, text, errors):
    node, target, path = schema, tree, "$"
    for index, part in enumerate(parts):
        path += f".{part}"
        last = index == len(parts) - 1
        if node.get("type") != "object" or not part:
            errors.append(f"$.{'.'.join(parts)}: unknown key")
            return
        props = node.get("properties", {})
        if part not in props:
            if node.get("additional", False) and last:
                target[part] = text
            else:
                errors.append(f"$.{'.'.join(parts)}: unknown key")
            return
        node = props[part]
        if last:
            if node.get("type") == "object":
                errors.append(f"{path}: unknown key")
            else:
                target[part] = _convert(text, node, path, errors)
            return
        if node.get("type") == "object":
            target = target.setdefault(part, {})


def _fill(target, schema, path, errors):
    for key, sub in schema.get("properties", {}).items():
        if key in target:
            if sub.get("type") == "object":
                _fill(target[key], sub, f"{path}.{key}", errors)
        elif "default" in sub:
            target[key] = copy.deepcopy(sub["default"])
        elif key in schema.get("required", []):
            errors.append(f"{path}.{key}: missing required key")


def load(env, schema, prefix="APP"):
    errors = []
    tree = {}
    head = prefix + "__"
    for name in sorted(env):
        if name.startswith(head):
            parts = name[len(head):].lower().split("__")
            _place(tree, schema, parts, env[name], errors)
    _fill(tree, schema, "$", errors)
    return tree, sorted(errors)
