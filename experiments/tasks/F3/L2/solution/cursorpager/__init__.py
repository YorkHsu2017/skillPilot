import json
import time
import urllib.error
import urllib.request
from urllib.parse import quote

_IDEMPOTENT = {"GET", "HEAD", "PUT", "DELETE"}


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body


class CursorClient:
    def __init__(self, base_url, *, max_retries=3, timeout=5.0, sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self.timeout = timeout
        self.sleep = sleep

    def _send(self, method, url, body):
        data = None if body is None else json.dumps(body).encode()
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def request(self, method, path, body=None):
        attempt = 0
        while True:
            status, headers, raw = self._send(method, self.base_url + path, body)
            if status < 400:
                return status, json.loads(raw) if raw else None
            retryable = status == 429 or status >= 500
            if not retryable or method not in _IDEMPOTENT or attempt >= self.max_retries:
                raise ApiError(status, raw.decode("utf-8", errors="replace"))
            after = (headers.get("Retry-After") or "").strip()
            self.sleep(int(after) if after.isdigit() else 0.5 * 2 ** attempt)
            attempt += 1

    def fetch_all(self, path, limit=50):
        joiner = "&" if "?" in path else "?"
        items, cursor = [], None
        while True:
            query = f"limit={limit}" + (f"&cursor={quote(cursor, safe='')}" if cursor else "")
            _, page = self.request("GET", path + joiner + query)
            items.extend(page["data"])
            cursor = page.get("next_cursor")
            if not cursor:
                return items
