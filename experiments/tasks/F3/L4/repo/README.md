# remotelogs

Download access-log shards from an HTTP API and summarize them. Standard library only
(`urllib`); must run on Python 3.8+. Run the tests with `python -m unittest`.
`tests/mockserver.py` is a test helper; do not modify it.

## API

`remotelogs.collect(base_url, *, max_retries=3, timeout=5.0, sleep=time.sleep) -> dict`

1. List shards: `GET base_url + "/shards"`. Each page's JSON body is
   `{"items": [{"id": "s1", "path": "/shards/s1/content"}, ...]}`. The next page URL comes
   from the `Link` response header entry with `rel="next"`, e.g.
   `Link: </shards?page=2>; rel="next", </shards?page=0>; rel="prev"`. Entries are
   comma-separated and may appear in any order. The URL may be absolute or relative; a
   relative URL is resolved against the URL of the page that returned it. Stop when a
   page has no `rel="next"` link.
2. Fetch every shard: `GET base_url + shard["path"]`. The body is plain text (not JSON),
   decoded as UTF-8 with invalid bytes replaced; lines end with `\n` or `\r\n`. A shard
   that answers `404` is skipped and counted in `missing_shards`.
3. Summarize all lines of all fetched shards together (format below).

Returns the summary plus `"shards"` (number of shards fetched) and `"missing_shards"`.

`remotelogs.ApiError(Exception)` has attributes `status` (int) and `body` (response text,
decoded as UTF-8 with invalid bytes replaced). It is raised for any failed request
(except a shard `404`).

## HTTP retry rules (all requests)

- `timeout` is passed to every `urlopen` call; `sleep` is called for every retry delay.
- Retryable responses: status `429` and every status `>= 500`.
- At most `max_retries` retries (so at most `max_retries + 1` attempts). When retries are
  exhausted, raise `ApiError` for the last response.
- Delay before retry number `k` (`k = 0, 1, 2, ...`): if the failed response has a
  `Retry-After` header containing a non-negative integer, wait that many seconds;
  otherwise wait `0.5 * 2 ** k` seconds. Call `sleep(delay)` exactly once per retry and
  never call it otherwise.
- Any other status `>= 400` is not retried.

## Log line format

```
IP - USER [TIME] "REQUEST" STATUS BYTES "REFERER" "USER_AGENT" REQUEST_TIME
```

Example:

```
203.0.113.9 - - [10/Oct/2026:13:55:36 +0800] "GET /api/items?id=3 HTTP/1.1" 200 512 "-" "Mozilla/5.0 (X11; Linux)" 0.127
```

- `IP` is IPv4 or IPv6. `USER` is any non-space token.
- `TIME` uses `%d/%b/%Y:%H:%M:%S %z`.
- Quoted fields may contain spaces and backslash escapes: `\"` means `"` and `\\` means `\`.
- `REQUEST` must be exactly `METHOD PATH PROTOCOL`; anything else makes the line malformed.
- `STATUS` is a 3-digit integer. `BYTES` is an integer or `-`.
- `REQUEST_TIME` is seconds (up to 3 decimals) or `-` when unknown;
  `request_time_ms = round(seconds * 1000)`.

A line that does not match is **malformed**. Blank (whitespace-only) lines are ignored
completely: they are neither valid nor malformed.

## Summary

```
{
  "total": <number of valid lines>,
  "malformed": <number of malformed lines>,
  "status": {"200": 3, "404": 1},          # keys are strings
  "top_ips": [["10.0.0.1", 5], ...],       # at most 3; count desc, then ip asc
  "p95_ms": 127,                           # None if no line has a request time
  "shards": 2,
  "missing_shards": 0
}
```

`p95_ms` is the nearest-rank 95th percentile of `request_time_ms` over valid lines that
have one: sort the values ascending and take index `ceil(0.95 * n) - 1`.
