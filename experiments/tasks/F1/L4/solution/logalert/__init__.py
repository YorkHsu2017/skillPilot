import math
import re
from collections import defaultdict
from datetime import datetime, timezone

_Q = r'"((?:[^"\\]|\\.)*)"'
_LINE = re.compile(
    r"^(\S+) \S+ \S+ \[([^\]]+)\] " + _Q + r" (\d{3}) (\d+|-) " + _Q + " " + _Q
    + r" (\d+(?:\.\d+)?|-)$"
)
_ESC = re.compile(r"\\(.)")
_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}
_RULE = {
    "type": "object",
    "required": ["name", "metric", "threshold"],
    "properties": {
        "name": {"type": "string"},
        "metric": {"type": "string", "enum": ["error_rate", "p95_ms"]},
        "threshold": {"type": "number"},
        "min_requests": {"type": "integer", "default": 1},
    },
}
_SCHEMA = {"type": "object", "required": ["rules"], "properties": {"rules": {"type": "array", "items": _RULE}}}


def _check(value, schema, path, errors):
    expected = schema["type"]
    if not _TYPES[expected](value):
        errors.append(f"{path}: expected {expected}")
        return value
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: unsupported metric")
    if expected == "object":
        props = schema["properties"]
        out = {}
        for key, item in value.items():
            if key in props:
                out[key] = _check(item, props[key], f"{path}.{key}", errors)
            else:
                errors.append(f"{path}.{key}: unknown key")
        for key, sub in props.items():
            if key not in value:
                if "default" in sub:
                    out[key] = sub["default"]
                elif key in schema["required"]:
                    errors.append(f"{path}.{key}: missing required key")
        return out
    if expected == "array":
        return [_check(item, schema["items"], f"{path}[{i}]", errors) for i, item in enumerate(value)]
    return value


def parse_line(line):
    match = _LINE.match(line.strip())
    if not match:
        return None
    ip, raw_time, request, status, _size, _ref, _agent, rtime = match.groups()
    parts = _ESC.sub(r"\1", request).split(" ")
    if len(parts) != 3 or not all(parts):
        return None
    try:
        when = datetime.strptime(raw_time, "%d/%b/%Y:%H:%M:%S %z").astimezone(timezone.utc)
    except ValueError:
        return None
    return {
        "time": when,
        "status": int(status),
        "request_time_ms": None if rtime == "-" else round(float(rtime) * 1000),
    }


def evaluate(lines, config):
    errors = []
    normalized = _check(config, _SCHEMA, "$", errors)
    if errors:
        return {"errors": sorted(errors), "alerts": [], "malformed": 0}
    hours = defaultdict(list)
    malformed = 0
    for line in lines:
        if not line.strip():
            continue
        record = parse_line(line)
        if record is None:
            malformed += 1
            continue
        hours[record["time"].strftime("%Y-%m-%dT%H")].append(record)
    alerts = []
    for hour, records in hours.items():
        times = sorted(r["request_time_ms"] for r in records if r["request_time_ms"] is not None)
        values = {
            "error_rate": round(sum(r["status"] >= 500 for r in records) / len(records), 4),
            "p95_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
        }
        for rule in normalized["rules"]:
            value = values[rule["metric"]]
            if value is not None and len(records) >= rule["min_requests"] and value > rule["threshold"]:
                alerts.append({"hour": hour, "rule": rule["name"], "value": value})
    alerts.sort(key=lambda item: (item["hour"], item["rule"]))
    return {"errors": [], "alerts": alerts, "malformed": malformed}
