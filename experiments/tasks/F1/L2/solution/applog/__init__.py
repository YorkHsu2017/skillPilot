import math
import re
from collections import Counter
from datetime import datetime, timezone

_Q = r'"((?:[^"\\]|\\.)*)"'
_LINE = re.compile(r"^(\S+) (\S+) " + _Q + r" (\d{3}) (\d+|-) " + _Q + "$")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
_ESC = re.compile(r"\\(.)")


def _unescape(text):
    return _ESC.sub(r"\1", text)


def _parse_time(text):
    if not _TIME.match(text):
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    head, _, rest = text.partition(".")
    if rest:
        digits = re.match(r"\d+", rest).group()
        text = head + "." + (digits + "000000")[:6] + rest[len(digits):]
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc)
    except ValueError:
        return None


def parse_line(line):
    match = _LINE.match(line.strip())
    if not match:
        return None
    raw_time, ip, request, status, duration, agent = match.groups()
    parts = _unescape(request).split(" ")
    when = _parse_time(raw_time)
    if when is None or len(parts) != 3 or not all(parts):
        return None
    return {
        "time": when,
        "ip": ip,
        "method": parts[0],
        "path": parts[1],
        "status": int(status),
        "user_agent": _unescape(agent),
        "duration_ms": None if duration == "-" else int(duration),
    }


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
        if record["duration_ms"] is not None:
            times.append(record["duration_ms"])
    times.sort()
    top = sorted(ips.items(), key=lambda item: (-item[1], item[0]))[:3]
    return {
        "total": total,
        "malformed": malformed,
        "status": dict(status),
        "top_ips": [list(item) for item in top],
        "p95_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
    }
