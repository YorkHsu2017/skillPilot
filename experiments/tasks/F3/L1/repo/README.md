# pager

A small JSON HTTP client with retries and `Link`-header pagination. Standard library only
(`urllib`); must run on Python 3.8+. Run the tests with `python -m unittest`.
`tests/mockserver.py` is a test helper; do not modify it.

## API

```python
from pager import Client, ApiError

client = Client("http://host:8000/api", max_retries=3, timeout=5.0, sleep=time.sleep)
status, data = client.request("GET", "/items?id=1")
items = client.get_all("/items")
```

`Client(base_url, *, max_retries=3, timeout=5.0, sleep=time.sleep)`

- Request URLs are `base_url + path` (`path` starts with `/`).
- `timeout` is passed to every `urlopen` call.
- `sleep` is called for every retry delay (tests pass a fake that records the delays).

`Client.request(method, path, body=None) -> (status, data)`

- If `body` is not `None` it is sent as JSON with `Content-Type: application/json`.
- Every request sends `Accept: application/json`.
- `data` is the decoded JSON response, or `None` when the response body is empty.
- Returns only for 2xx responses. Otherwise raises `ApiError`.

`Client.get_all(path) -> list`

- Each page is a GET whose JSON body is `{"items": [...]}`; returns all items in order.
- The next page URL comes from the `Link` response header entry with `rel="next"`, e.g.
  `Link: </api/items?page=2>; rel="next", </api/items?page=0>; rel="prev"`. Entries are
  comma-separated and may appear in any order. The URL may be absolute or relative; a
  relative URL is resolved against the URL of the page that returned it.
- Stops when a page has no `rel="next"` link. Each page request follows the retry rules.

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
