import json
import unittest

from cursorpager import ApiError, CursorClient
from tests.mockserver import MockServer


class Sleeps(list):
    def __call__(self, seconds):
        self.append(seconds)


class RequestTest(unittest.TestCase):
    def test_get_json(self):
        with MockServer() as server:
            server.add("GET", "/api/orders/7", (200, {"id": 7}))
            client = CursorClient(server.url("/api"), sleep=Sleeps())
            self.assertEqual(client.request("GET", "/orders/7"), (200, {"id": 7}))
            self.assertEqual(server.requests[0]["headers"]["Accept"], "application/json")

    def test_post_body(self):
        with MockServer() as server:
            server.add("POST", "/orders", (201, {"ok": True}))
            client = CursorClient(server.url(), sleep=Sleeps())
            self.assertEqual(client.request("POST", "/orders", {"n": 1}), (201, {"ok": True}))
            self.assertEqual(json.loads(server.requests[0]["body"]), {"n": 1})

    def test_retry_then_success(self):
        with MockServer() as server:
            server.add("GET", "/x", (503, "busy"), (200, {"ok": 1}))
            sleeps = Sleeps()
            self.assertEqual(CursorClient(server.url(), sleep=sleeps).request("GET", "/x"), (200, {"ok": 1}))
            self.assertEqual(sleeps, [0.5])

    def test_client_error_raises(self):
        with MockServer() as server:
            server.add("GET", "/x", (404, "nope"))
            with self.assertRaises(ApiError) as ctx:
                CursorClient(server.url(), sleep=Sleeps()).request("GET", "/x")
            self.assertEqual((ctx.exception.status, ctx.exception.body), (404, "nope"))


class FetchAllTest(unittest.TestCase):
    def test_cursor_pages(self):
        with MockServer() as server:
            server.add("GET", "/orders?limit=2", (200, {"data": [1, 2], "next_cursor": "c2"}))
            server.add("GET", "/orders?limit=2&cursor=c2", (200, {"data": [3], "next_cursor": None}))
            self.assertEqual(CursorClient(server.url(), sleep=Sleeps()).fetch_all("/orders", limit=2), [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
