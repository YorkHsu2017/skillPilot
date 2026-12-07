# applog

Summarize application gateway logs. Standard library only; must run on Python 3.8+.
Run the tests with `python -m unittest`.

## Log line format

```
TIME IP "REQUEST" STATUS DURATION_MS "USER_AGENT"
```

Example:

```
2026-10-10T13:55:36+08:00 203.0.113.9 "GET /api/items?id=3 HTTP/1.1" 200 127 "Mozilla/5.0 (X11; Linux)"
```

- `TIME` is ISO 8601 with a mandatory offset: `+08:00`, `-03:00`, or `Z` for UTC.
  Fractional seconds (`2026-10-10T13:55:36.250Z`) may appear. It is always converted to UTC.
- `IP` is IPv4 or IPv6.
- Quoted fields may contain spaces and backslash escapes: `\"` means `"` and `\\` means `\`.
- `REQUEST` must be exactly `METHOD PATH PROTOCOL`; anything else makes the line malformed.
- `STATUS` is a 3-digit integer.
- `DURATION_MS` is a non-negative integer number of milliseconds, or `-` when unknown.

A line that does not match this format is **malformed**. Blank (whitespace-only) lines
are ignored completely: they are neither valid nor malformed.

## API

`applog.parse_line(line: str) -> dict | None`

Returns `None` for malformed lines (never raises). Otherwise a dict with:

| key | value |
| --- | --- |
| `time` | timezone-aware `datetime` in UTC |
| `ip` | str |
| `method`, `path` | str |
| `status` | int |
| `user_agent` | str with escapes decoded |
| `duration_ms` | int, or `None` for `-` |

`applog.summarize(lines: Iterable[str]) -> dict`

```
{
  "total": <number of valid lines>,
  "malformed": <number of malformed lines>,
  "status": {"200": 3, "404": 1},          # keys are strings
  "top_ips": [["10.0.0.1", 5], ...],       # at most 3; count desc, then ip asc
  "p95_ms": 127                            # see below; None if no line has a duration
}
```

`p95_ms` is the nearest-rank 95th percentile of `duration_ms` over valid lines that have
one: sort the values ascending and take index `ceil(0.95 * n) - 1`.
