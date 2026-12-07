import gzip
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


def open_log(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            yield line


def parse_iso(text):
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise ValueError("timestamp needs an offset")
    return value


def summarize(lines, since=None, until=None):
    total = malformed = 0
    status = Counter()
    ips = Counter()
    hours = Counter()
    times = []
    for line in lines:
        if not line.strip():
            continue
        record = parse_line(line)
        if record is None:
            malformed += 1
            continue
        if (since is not None and record["time"] < since) or (
            until is not None and record["time"] >= until
        ):
            continue
        total += 1
        status[str(record["status"])] += 1
        ips[record["ip"]] += 1
        hours[record["time"].strftime("%Y-%m-%dT%H")] += 1
        if record["request_time_ms"] is not None:
            times.append(record["request_time_ms"])
    times.sort()
    top = sorted(ips.items(), key=lambda item: (-item[1], item[0]))[:3]
    return {
        "total": total,
        "malformed": malformed,
        "status": dict(status),
        "top_ips": [list(item) for item in top],
        "p95_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
        "by_hour": dict(hours),
    }
