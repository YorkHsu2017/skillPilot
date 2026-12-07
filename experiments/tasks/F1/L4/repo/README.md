# logalert

Evaluate alert rules against web server access logs. Standard library only; must run on
Python 3.8+. Run the tests with `python -m unittest`.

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
- `REQUEST_TIME` is seconds (up to 3 decimals) or `-` when unknown;
  `request_time_ms = round(seconds * 1000)`.

Lines that do not match are **malformed**. Blank (whitespace-only) lines are ignored completely.

## Rules config

```json
{"rules": [{"name": "too-slow", "metric": "p95_ms", "threshold": 250, "min_requests": 5}]}
```

The config is validated before anything is evaluated. Required shape:

- root: object with required key `rules` (array); no other keys.
- each rule: object with required keys `name` (string), `metric` (string), `threshold`
  (number), and optional `min_requests` (integer, default `1`); no other keys.
- `metric` must be `"error_rate"` or `"p95_ms"`; otherwise the message is `unsupported metric`.

Errors are strings `"<path>: <message>"`. Paths: root `$`, object key `.key`, array index
`[i]`, e.g. `$.rules[0].threshold`. Messages: `expected <type>` (types: `object`, `array`,
`string`, `integer`, `number`), `missing required key` (path where the key would be),
`unknown key`, `unsupported metric`.

- Report **all** errors, sorted ascending as plain strings.
- `bool` is not an `integer` or a `number`. A float is not an `integer`, even `3.0`.
  An integer is a valid `number`.
- When a node has the wrong type, its children are not checked.
- Never mutate the config passed in.

## API

`logalert.evaluate(lines: Iterable[str], config) -> dict`

```
{"errors": [...], "alerts": [...], "malformed": <number of malformed lines>}
```

If the config has errors, `alerts` is `[]` and the log lines are not evaluated
(`malformed` is then `0`).

Otherwise valid lines are grouped by UTC hour (`"%Y-%m-%dT%H"`). For every hour and every
rule (with defaults applied):

- `error_rate` = lines with status >= 500 divided by lines in that hour, rounded to 4 decimals.
- `p95_ms` = nearest-rank 95th percentile of `request_time_ms` among that hour's lines that
  have one (sorted ascending, index `ceil(0.95 * n) - 1`). If no line has one, the rule
  does not fire for that hour.
- The rule fires when the hour has at least `min_requests` lines **and** the value is
  strictly greater than `threshold`.

Each alert is `{"hour": "2026-10-10T05", "rule": "<name>", "value": <metric value>}`.
Alerts are sorted by `hour`, then by `rule`.
