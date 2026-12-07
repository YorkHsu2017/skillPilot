import json
import math
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime
from urllib.parse import urljoin

_Q = r'"((?:[^"\\]|\\.)*)"'
_LINE = re.compile(
    r"^(\S+) \S+ \S+ \[([^\]]+)\] " + _Q + r" (\d{3}) (\d+|-) " + _Q + " " + _Q
    + r" (\d+(?:\.\d+)?|-)$"
)
_ESC = re.compile(r"\\(.)")


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body


def _next_link(header):
    for part in (header or "").split(","):
        url, _, params = part.partition(";")
        if 'rel="next"' in [p.strip() for p in params.split(";")]:
            return url.strip().strip("<>")
    return None


def _get(url, max_retries, timeout, sleep):
    attempt = 0
    while True:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                return response.headers, response.read()
        except urllib.error.HTTPError as exc:
            status, headers, raw = exc.code, exc.headers, exc.read()
        if not (status == 429 or status >= 500) or attempt >= max_retries:
            raise ApiError(status, raw.decode("utf-8", errors="replace"))
        after = (headers.get("Retry-After") or "").strip()
        sleep(int(after) if after.isdigit() else 0.5 * 2 ** attempt)
        attempt += 1


def _parse(line):
    match = _LINE.match(line.strip())
    if not match:
        return None
    ip, raw_time, request, _status, _size, _ref, _agent, rtime = match.groups()
    parts = _ESC.sub(r"\1", request).split(" ")
    if len(parts) != 3 or not all(parts):
        return None
    try:
        datetime.strptime(raw_time, "%d/%b/%Y:%H:%M:%S %z")
    except ValueError:
        return None
    return ip, int(_status), None if rtime == "-" else round(float(rtime) * 1000)


def collect(base_url, *, max_retries=3, timeout=5.0, sleep=time.sleep):
    base = base_url.rstrip("/")
    shards, url = [], base + "/shards"
    while url:
        headers, raw = _get(url, max_retries, timeout, sleep)
        shards.extend(json.loads(raw)["items"])
        link = _next_link(headers.get("Link"))
        url = urljoin(url, link) if link else None
    lines, fetched, missing = [], 0, 0
    for shard in shards:
        try:
            _, raw = _get(base + shard["path"], max_retries, timeout, sleep)
        except ApiError as exc:
            if exc.status != 404:
                raise
            missing += 1
            continue
        fetched += 1
        lines.extend(raw.decode("utf-8", errors="replace").splitlines())
    total = malformed = 0
    status, ips, times = Counter(), Counter(), []
    for line in lines:
        if not line.strip():
            continue
        record = _parse(line)
        if record is None:
            malformed += 1
            continue
        total += 1
        ips[record[0]] += 1
        status[str(record[1])] += 1
        if record[2] is not None:
            times.append(record[2])
    times.sort()
    return {
        "total": total,
        "malformed": malformed,
        "status": dict(status),
        "top_ips": [list(i) for i in sorted(ips.items(), key=lambda i: (-i[1], i[0]))[:3]],
        "p95_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
        "shards": fetched,
        "missing_shards": missing,
    }
