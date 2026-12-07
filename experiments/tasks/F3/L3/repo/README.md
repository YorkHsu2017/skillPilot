# pagerplus

A JSON HTTP client with retries, `Link`-header pagination, ETag caching, and client-side
rate limiting. Standard library only (`urllib`); must run on Python 3.8+. Run the tests
with `python -m unittest`. `tests/mockserver.py` is a test helper; do not modify it.

## API

```python
from pagerplus import Client, ApiError

client = Client("http://host:8000/api", max_retries=3, timeout=5.0,
                sleep=time.sleep, clock=time.monotonic, min_interval=0.2)
status, data = client.request("GET", "/items?id=1")
items = client.get_all("/items")
```

`Client(base_url, *, max_retries=3, timeout=5.0, sleep=time.sleep, clock=time.monotonic, min_interval=0.0)`

- Request URLs are `base_url + path` (`path` starts with `/`).
- `timeout` is passed to every `urlopen` call.
- `sleep` is used for every wait (retry delays and rate limiting); `clock` returns seconds
  as a float. Tests pass a fake clock that only advances when the fake `sleep` is called.

`Client.request(method, path, body=None) -> (status, data)`

- If `body` is not `None` it is sent as JSON with `Content-Type: application/json`.
- Every request sends `Accept: application/json`.
- `data` is the decoded JSON response, or `None` when the response body is empty.
- Returns only for 2xx responses (and cache hits, see below). Otherwise raises `ApiError`.

`Client.get_all(path) -> list`

- Each page is a GET whose JSON body is `{"items": [...]}`; returns all items in order.
- The next page URL comes from the `Link` response header entry with `rel="next"`, e.g.
  `Link: </api/items?page=2>; rel="next", </api/items?page=0>; rel="prev"`. Entries are
  comma-separated and may appear in any order. The URL may be absolute or relative; a
  relative URL is resolved against the URL of the page that returned it.
- Stops when a page has no `rel="next"` link. Page requests follow the retry, cache, and
  rate-limit rules.

`ApiError(Exception)` has attributes `status` (int) and `body` (response text, decoded as
UTF-8 with invalid bytes replaced).

## Retry rules

- Retryable responses: status `429` and every status `>= 500`.
- Only idempotent methods are retried: `GET`, `HEAD`, `PUT`, `DELETE`. `POST` and `PATCH`
  are never retried; their first failure raises `ApiError`.
- At most `max_retries` retries (so at most `max_retries + 1` attempts). When retries are
  exhausted, raise `ApiError` for the last response.
- Delay before retry number `k` (`k = 0, 1, 2, ...`): if the failed response has a
  `Retry-After` header containing a non-negative integer, wait that many seconds;
  otherwise wait `0.5 * 2 ** k` seconds. Call `sleep(delay)` exactly once per retry.
- Any other status `>= 400` raises `ApiError` immediately without retrying.

## ETag cache (GET only)

- When a GET gets a 2xx response with an `ETag` header, remember that response (status,
  headers, and body) keyed by the full request URL. A later 2xx response replaces it.
- Every later GET to a URL with a cached response sends `If-None-Match: <etag>`.
- A `304` response to such a request is a cache hit: continue exactly as if the cached
  2xx response had been received again (its status, body, and `Link` header). A `304`
  without a cached response raises `ApiError`.
- Other methods never send `If-None-Match` and never read or write the cache.

## Rate limiting

- Before **every** HTTP attempt (first attempts, retries, and pages): if a previous attempt
  started `elapsed = clock() - last_start` seconds ago and `elapsed < min_interval`, call
  `sleep(min_interval - elapsed)` once. Then record `last_start = clock()` and send.
- A retry delay is slept first; the rate-limit check runs after it (so both may happen).
- With `min_interval == 0` the client never sleeps for rate limiting.
