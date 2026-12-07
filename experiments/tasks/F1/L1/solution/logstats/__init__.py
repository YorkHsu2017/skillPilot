import math
import re
from collections import Counter
from datetime import datetime, timezone

_Q = r'"((?:[^"\\]|\\.)*)"'
_LINE = re.compile(
    r"^(\S+) \S+ \S+ \[([^\]]+)\] " + _Q + r" (\d{3}) (\d+|-) " + _Q + " " + _Q
    + r" (\d+(?:\.\d+)?|-)$"
)
_ESC = re.compile(r"\\(.)")


def _unescape(text):
    return _ESC.sub(r"\1", text)


def parse_line(line):
    match = _LINE.match(line.strip())
    if not match:
        return None
    ip, raw_time, request, status, size, referer, agent, rtime = match.groups()
    parts = _unescape(request).split(" ")
    if len(parts) != 3 or not all(parts):
        return None
    try:
        when = datetime.strptime(raw_time, "%d/%b/%Y:%H:%M:%S %z").astimezone(timezone.utc)
    except ValueError:
        return None
    return {
        "ip": ip,
        "time": when,
        "method": parts[0],
        "path": parts[1],
        "status": int(status),
        "bytes": None if size == "-" else int(size),
        "referer": _unescape(referer),
        "user_agent": _unescape(agent),
        "request_time_ms": None if rtime == "-" else round(float(rtime) * 1000),
    }


def p95(values):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def summarize(lines):
    total = malformed = 0
    status = Counter()
    ips = Counter()
    times = []
    for line in lines:
        if not line.strip():
            continue
        record = parse_line(line)
        if record is None:
            malformed += 1
            continue
        total += 1
        status[str(record["status"])] += 1
        ips[record["ip"]] += 1
        if record["request_time_ms"] is not None:
            times.append(record["request_time_ms"])
    top = sorted(ips.items(), key=lambda item: (-item[1], item[0]))[:3]
    return {
        "total": total,
        "malformed": malformed,
        "status": dict(status),
        "top_ips": [list(item) for item in top],
        "p95_ms": p95(times),
    }
