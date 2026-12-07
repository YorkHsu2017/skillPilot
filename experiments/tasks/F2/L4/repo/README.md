# apicheck

Download every item from a paginated JSON API and validate each one against a schema.
Standard library only (`urllib`); must run on Python 3.8+. Run the tests with
`python -m unittest`. `tests/mockserver.py` is a test helper; do not modify it.

## API

`apicheck.check(base_url, path, schema, *, max_retries=3, timeout=5.0, sleep=time.sleep) -> dict`

```
{
  "checked": <number of items>,
  "valid": <number of items without errors>,
  "invalid": [{"index": 3, "id": "x-7", "errors": ["$.price: expected number"]}, ...]
}
```

- `index` is the item's position in the full downloaded list (0-based). `id` is the item's
  `"id"` value when the item is an object that has one, otherwise `None`. `invalid` is in
  download order. Error paths are relative to the item (`$` is the item itself).
- The schema is never mutated.

`apicheck.ApiError(Exception)` has attributes `status` (int) and `body` (response text,
decoded as UTF-8 with invalid bytes replaced). It is raised for any failed request.

## Downloading

- First page: `GET base_url + path`. Each page's JSON body is `{"items": [...]}`.
- The next page URL comes from the `Link` response header entry with `rel="next"`, e.g.
  `Link: </api/items?page=2>; rel="next", </api/items?page=0>; rel="prev"`. Entries are
  comma-separated and may appear in any order. The URL may be absolute or relative; a
  relative URL is resolved against the URL of the page that returned it.
- Stop when a page has no `rel="next"` link.

Retry rules for every request:

- `timeout` is passed to every `urlopen` call; `sleep` is called for every retry delay.
- Retryable responses: status `429` and every status `>= 500`.
- At most `max_retries` retries (so at most `max_retries + 1` attempts). When retries are
  exhausted, raise `ApiError` for the last response.
- Delay before retry number `k` (`k = 0, 1, 2, ...`): if the failed response has a
  `Retry-After` header containing a non-negative integer, wait that many seconds;
  otherwise wait `0.5 * 2 ** k` seconds. Call `sleep(delay)` exactly once per retry and
  never call it otherwise.
- Any other status `>= 400` raises `ApiError` immediately without retrying.

## Schema language

A schema node is a dict with a `"type"`: one of `object`, `array`, `string`, `integer`,
`number`, `boolean`. A node without `"type"` accepts anything.

- `object` nodes may have `"properties"` (key -> schema), `"required"` (list of keys), and
  `"additional"` (bool, default `false`: keys not in `properties` are errors).
- `array` nodes may have `"items"`: the schema for every element.
- A property schema may have `"default"`; a key with a default is never reported missing.

Errors are strings `"<path>: <message>"`; paths: item root `$`, object key `.key`, array
index `[i]`, e.g. `$.tags[0]`.

| message | when |
| --- | --- |
| `expected <type>` | wrong type, e.g. `$.qty: expected integer` |
| `missing required key` | a required key is absent; the path is where the key would be |
| `unknown key` | key not in `properties` while `additional` is false |

- Report **all** errors of an item, sorted ascending as plain strings.
- `bool` is not an `integer` or a `number`. A float is not an `integer`, even `3.0`.
  An integer is a valid `number`.
- When a node has the wrong type, its children are not checked.
