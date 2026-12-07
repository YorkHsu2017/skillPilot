import unittest

from pager import ApiError, Client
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
                Client(server.url(), sleep=sleeps).request("GET", "/x")
            self.assertEqual((ctx.exception.status, ctx.exception.body), (500, "last"))
            self.assertEqual(sleeps, [0.5, 1.0, 2.0])
            self.assertEqual(len(server.requests), 4)

    def test_retry_after_and_custom_max(self):
        with MockServer() as server:
            server.add("PUT", "/x", (429, "slow", {"Retry-After": "3"}), (503, "", {"Retry-After": "soon"}),
                       (200, None))
            sleeps = Sleeps()
            client = Client(server.url(), max_retries=5, sleep=sleeps)
            self.assertEqual(client.request("PUT", "/x", {"a": 1}), (200, None))
            self.assertEqual(sleeps, [3, 1.0])

    def test_zero_retries(self):
        with MockServer() as server:
            server.add("DELETE", "/x", (503, "busy"))
            sleeps = Sleeps()
            with self.assertRaises(ApiError):
                Client(server.url(), max_retries=0, sleep=sleeps).request("DELETE", "/x")
            self.assertEqual((sleeps, len(server.requests)), ([], 1))

    def test_post_and_patch_not_retried(self):
        for method in ["POST", "PATCH"]:
            with MockServer() as server:
                server.add(method, "/x", (503, "busy"), (200, {}))
                sleeps = Sleeps()
                with self.assertRaises(ApiError) as ctx:
                    Client(server.url(), sleep=sleeps).request(method, "/x", {})
                self.assertEqual((ctx.exception.status, sleeps, len(server.requests)), (503, [], 1))

    def test_4xx_not_retried_and_body_decoded(self):
        with MockServer() as server:
            server.add("GET", "/x", (400, "bad \u00e9"))
            sleeps = Sleeps()
            with self.assertRaises(ApiError) as ctx:
                Client(server.url(), sleep=sleeps).request("GET", "/x")
            self.assertEqual((ctx.exception.body, sleeps), ("bad \u00e9", []))
            self.assertIsInstance(ctx.exception, Exception)


class HiddenPaginationTest(unittest.TestCase):
    def test_link_order_absolute_and_relative(self):
        with MockServer() as server:
            server.add("GET", "/api/v1/items",
                       (200, {"items": ["a"]}, {"Link": '</api/v1/items?p=0>; rel="prev", <page2>; rel="next"'}))
            server.add("GET", "/api/v1/page2",
                       (200, {"items": ["b"]}, {"Link": f'<{server.url("/api/v1/items?p=3")}>; rel="next"'}))
            server.add("GET", "/api/v1/items?p=3", (200, {"items": []}, {"Link": '</x>; rel="prev"'}))
            items = Client(server.url("/api/v1"), sleep=Sleeps()).get_all("/items")
            self.assertEqual(items, ["a", "b"])

    def test_pages_are_retried(self):
        with MockServer() as server:
            server.add("GET", "/items", (200, {"items": [1]}, {"Link": '</items?page=2>; rel="next"'}))
            server.add("GET", "/items?page=2", (429, "", {"Retry-After": "0"}), (200, {"items": [2]}))
            sleeps = Sleeps()
            self.assertEqual(Client(server.url(), sleep=sleeps).get_all("/items"), [1, 2])
            self.assertEqual(sleeps, [0])

    def test_page_error_raises(self):
        with MockServer() as server:
            server.add("GET", "/items", (200, {"items": [1]}, {"Link": '</gone>; rel="next"'}))
            with self.assertRaises(ApiError) as ctx:
                Client(server.url(), sleep=Sleeps()).get_all("/items")
            self.assertEqual(ctx.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
