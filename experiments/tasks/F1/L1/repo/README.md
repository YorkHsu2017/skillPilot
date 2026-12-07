# logstats

Summarize web server access logs. Standard library only; must run on Python 3.8+.
Run the tests with `python -m unittest`.

## Log line format

```
IP - USER [TIME] "REQUEST" STATUS BYTES "REFERER" "USER_AGENT" REQUEST_TIME
```

Example:

```
203.0.113.9 - - [10/Oct/2026:13:55:36 +0800] "GET /api/items?id=3 HTTP/1.1" 200 512 "-" "Mozilla/5.0 (X11; Linux)" 0.127
```

- `IP` is IPv4 or IPv6. `USER` is any non-space token.
- `TIME` uses `%d/%b/%Y:%H:%M:%S %z`. It is always converted to UTC.
- Quoted fields may contain spaces and backslash escapes: `\"` means `"` and `\\` means `\`.
- `REQUEST` must be exactly `METHOD PATH PROTOCOL`; anything else makes the line malformed.
- `STATUS` is a 3-digit integer. `BYTES` is an integer or `-`.
- `REQUEST_TIME` is seconds (up to 3 decimals) or `-` when unknown.

A line that does not match this format is **malformed**. Blank (whitespace-only) lines
are ignored completely: they are neither valid nor malformed.

## API

`logstats.parse_line(line: str) -> dict | None`

Returns `None` for malformed lines (never raises). Otherwise a dict with:

| key | value |
| --- | --- |
| `ip` | str |
| `time` | timezone-aware `datetime` in UTC |
| `method`, `path` | str |
| `status` | int |
| `bytes` | int, or `None` for `-` |
| `referer`, `user_agent` | str with escapes decoded |
| `request_time_ms` | `round(seconds * 1000)` as int, or `None` for `-` |

`logstats.summarize(lines: Iterable[str]) -> dict`

```
{
  "total": <number of valid lines>,
  "malformed": <number of malformed lines>,
  "status": {"200": 3, "404": 1},          # keys are strings
  "top_ips": [["10.0.0.1", 5], ...],       # at most 3; count desc, then ip asc
  "p95_ms": 127                            # see below; None if no line has a request time
}
```

`p95_ms` is the nearest-rank 95th percentile of `request_time_ms` over valid lines that
have one: sort the values ascending and take index `ceil(0.95 * n) - 1`.

## CLI

`python -m logstats FILE` prints `json.dumps(summary, sort_keys=True)` for the file
(read as UTF-8, invalid bytes replaced).
