# cursorpager

A small JSON HTTP client with retries and cursor pagination. Standard library only
(`urllib`); must run on Python 3.8+. Run the tests with `python -m unittest`.
`tests/mockserver.py` is a test helper; do not modify it.

## API

```python
from cursorpager import CursorClient, ApiError

client = CursorClient("http://host:8000/api", max_retries=3, timeout=5.0, sleep=time.sleep)
status, data = client.request("GET", "/orders/7")
orders = client.fetch_all("/orders?status=open", limit=50)
```

`CursorClient(base_url, *, max_retries=3, timeout=5.0, sleep=time.sleep)`

- Request URLs are `base_url + path` (`path` starts with `/`).
- `timeout` is passed to every `urlopen` call.
- `sleep` is called for every retry delay (tests pass a fake that records the delays).

`CursorClient.request(method, path, body=None) -> (status, data)`

- If `body` is not `None` it is sent as JSON with `Content-Type: application/json`.
- Every request sends `Accept: application/json`.
- `data` is the decoded JSON response, or `None` when the response body is empty.
- Returns only for 2xx responses. Otherwise raises `ApiError`.

`CursorClient.fetch_all(path, limit=50) -> list`

- The first page is `GET path` with query parameter `limit=<limit>` added; later pages also
  add `cursor=<next_cursor>`. Parameters are appended with `?` or, if `path` already has a
  query string, with `&`. The order is `limit` first, then `cursor`. The cursor value must
  be URL-encoded (`urllib.parse.quote(cursor, safe="")`); cursors may contain `+`, `/`,
  `=`, spaces, and other special characters.
- Each page's JSON body is `{"data": [...], "next_cursor": "..." | null}`. Returns all
  `data` items in order.
- Stops when `next_cursor` is `null`, missing, or `""`. Each page request follows the
  retry rules.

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
  otherwise wait `0.5 * 2 ** k` seconds. Call `sleep(delay)` exactly once per retry and
  never call it otherwise.
- Any other status `>= 400` raises `ApiError` immediately without retrying.
