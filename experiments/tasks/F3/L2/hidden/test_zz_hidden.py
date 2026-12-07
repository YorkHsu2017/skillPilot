import unittest

from cursorpager import ApiError, CursorClient
from tests.mockserver import MockServer


class Sleeps(list):
    def __call__(self, seconds):
        self.append(seconds)


class HiddenRetryTest(unittest.TestCase):
    def test_exponential_backoff_then_give_up(self):
        with MockServer() as server:
            server.add("GET", "/x", (500, "e1"), (502, "e2"), (500, "e3"), (500, "last"))
            sleeps = Sleeps()
            with self.assertRaises(ApiError) as ctx:
                CursorClient(server.url(), sleep=sleeps).request("GET", "/x")
            self.assertEqual((ctx.exception.status, ctx.exception.body), (500, "last"))
            self.assertEqual((sleeps, len(server.requests)), ([0.5, 1.0, 2.0], 4))

    def test_retry_after_and_custom_max(self):
        with MockServer() as server:
            server.add("DELETE", "/x", (429, "", {"Retry-After": "4"}), (500, "", {"Retry-After": "later"}),
                       (204, None))
            sleeps = Sleeps()
            self.assertEqual(CursorClient(server.url(), max_retries=5, sleep=sleeps).request("DELETE", "/x"),
                             (204, None))
            self.assertEqual(sleeps, [4, 1.0])

    def test_zero_retries(self):
        with MockServer() as server:
            server.add("HEAD", "/x", (503, ""))
            sleeps = Sleeps()
            with self.assertRaises(ApiError):
                CursorClient(server.url(), max_retries=0, sleep=sleeps).request("HEAD", "/x")
            self.assertEqual((sleeps, len(server.requests)), ([], 1))

    def test_post_and_patch_not_retried(self):
        for method in ["POST", "PATCH"]:
            with MockServer() as server:
                server.add(method, "/x", (429, "slow"), (200, {}))
                sleeps = Sleeps()
                with self.assertRaises(ApiError) as ctx:
                    CursorClient(server.url(), sleep=sleeps).request(method, "/x", {})
                self.assertEqual((ctx.exception.status, sleeps, len(server.requests)), (429, [], 1))

    def test_4xx_not_retried(self):
        with MockServer() as server:
            server.add("GET", "/x", (409, "conflict \u00e9"))
            sleeps = Sleeps()
            with self.assertRaises(ApiError) as ctx:
                CursorClient(server.url(), sleep=sleeps).request("GET", "/x")
            self.assertEqual((ctx.exception.body, sleeps), ("conflict \u00e9", []))


class HiddenCursorTest(unittest.TestCase):
    def test_special_cursor_and_existing_query(self):
        cursor = "a+b/c= d&e"
        with MockServer() as server:
            server.add("GET", "/api/orders?status=open&limit=50",
                       (200, {"data": ["x"], "next_cursor": cursor}))
            server.add("GET", "/api/orders?status=open&limit=50&cursor=a%2Bb%2Fc%3D%20d%26e",
                       (200, {"data": ["y"]}))
            client = CursorClient(server.url("/api"), sleep=Sleeps())
            self.assertEqual(client.fetch_all("/orders?status=open"), ["x", "y"])

    def test_empty_string_cursor_stops(self):
        with MockServer() as server:
            server.add("GET", "/o?limit=1", (200, {"data": [1], "next_cursor": ""}))
            self.assertEqual(CursorClient(server.url(), sleep=Sleeps()).fetch_all("/o", limit=1), [1])
            self.assertEqual(len(server.requests), 1)

    def test_empty_page_with_cursor_continues(self):
        with MockServer() as server:
            server.add("GET", "/o?limit=5", (200, {"data": [], "next_cursor": "n"}))
            server.add("GET", "/o?limit=5&cursor=n", (200, {"data": [9], "next_cursor": None}))
            self.assertEqual(CursorClient(server.url(), sleep=Sleeps()).fetch_all("/o", limit=5), [9])

    def test_pages_are_retried_and_errors_raise(self):
        with MockServer() as server:
            server.add("GET", "/o?limit=50", (200, {"data": [1], "next_cursor": "2"}))
            server.add("GET", "/o?limit=50&cursor=2", (503, "", {"Retry-After": "0"}),
                       (200, {"data": [2], "next_cursor": "3"}))
            sleeps = Sleeps()
            with self.assertRaises(ApiError) as ctx:
                CursorClient(server.url(), sleep=sleeps).fetch_all("/o")
            self.assertEqual((ctx.exception.status, sleeps), (404, [0]))


if __name__ == "__main__":
    unittest.main()
