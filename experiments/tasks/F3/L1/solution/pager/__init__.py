import json
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin

_IDEMPOTENT = {"GET", "HEAD", "PUT", "DELETE"}


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body


def next_link(header):
    for part in (header or "").split(","):
        if ";" not in part:
            continue
        url, _, params = part.partition(";")
        rels = [p.strip() for p in params.split(";")]
        if 'rel="next"' in rels or "rel=next" in rels:
            return url.strip().strip("<>")
    return None


class Client:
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

    def _call(self, method, url, body=None):
        attempt = 0
        while True:
            status, headers, raw = self._send(method, url, body)
            if status < 400:
                return status, headers, raw
            retryable = status == 429 or status >= 500
            if not retryable or method not in _IDEMPOTENT or attempt >= self.max_retries:
                raise ApiError(status, raw.decode("utf-8", errors="replace"))
            after = (headers.get("Retry-After") or "").strip()
            self.sleep(int(after) if after.isdigit() else 0.5 * 2 ** attempt)
            attempt += 1

    def request(self, method, path, body=None):
        status, _, raw = self._call(method, self.base_url + path, body)
        return status, json.loads(raw) if raw else None

    def get_all(self, path):
        url = self.base_url + path
        items = []
        while url:
            _, headers, raw = self._call("GET", url)
            items.extend(json.loads(raw)["items"])
            link = next_link(headers.get("Link"))
            url = urljoin(url, link) if link else None
        return items
