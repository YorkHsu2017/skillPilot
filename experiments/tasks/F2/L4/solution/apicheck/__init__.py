import json
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
}


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body


def _errors(value, schema, path, out):
    expected = schema.get("type")
    if expected and not _TYPES[expected](value):
        out.append(f"{path}: expected {expected}")
        return
    if expected == "object":
        props = schema.get("properties", {})
        for key, item in value.items():
            if key in props:
                _errors(item, props[key], f"{path}.{key}", out)
            elif not schema.get("additional", False):
                out.append(f"{path}.{key}: unknown key")
        for key in schema.get("required", []):
            if key not in value and "default" not in props.get(key, {}):
                out.append(f"{path}.{key}: missing required key")
    elif expected == "array":
        for i, item in enumerate(value):
            _errors(item, schema.get("items", {}), f"{path}[{i}]", out)


def _next_link(header):
    for part in (header or "").split(","):
        url, _, params = part.partition(";")
        if 'rel="next"' in [p.strip() for p in params.split(";")]:
            return url.strip().strip("<>")
    return None


def _get(url, max_retries, timeout, sleep):
    attempt = 0
    while True:
        request = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.headers, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            status, headers, raw = exc.code, exc.headers, exc.read()
        if not (status == 429 or status >= 500) or attempt >= max_retries:
            raise ApiError(status, raw.decode("utf-8", errors="replace"))
        after = (headers.get("Retry-After") or "").strip()
        sleep(int(after) if after.isdigit() else 0.5 * 2 ** attempt)
        attempt += 1


def check(base_url, path, schema, *, max_retries=3, timeout=5.0, sleep=time.sleep):
    url, items = base_url.rstrip("/") + path, []
    while url:
        headers, page = _get(url, max_retries, timeout, sleep)
        items.extend(page["items"])
        link = _next_link(headers.get("Link"))
        url = urljoin(url, link) if link else None
    invalid = []
    for index, item in enumerate(items):
        errors = []
        _errors(item, schema, "$", errors)
        if errors:
            ident = item.get("id") if isinstance(item, dict) else None
            invalid.append({"index": index, "id": ident, "errors": sorted(errors)})
    return {"checked": len(items), "valid": len(items) - len(invalid), "invalid": invalid}
