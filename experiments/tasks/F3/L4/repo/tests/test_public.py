import unittest

from remotelogs import ApiError, collect
from tests.mockserver import MockServer


class Sleeps(list):
    def __call__(self, seconds):
        self.append(seconds)


def make(ip="10.0.0.1", status=200, rtime="0.100", agent="ua"):
    return f'{ip} - - [10/Oct/2026:13:55:36 +0800] "GET / HTTP/1.1" {status} 1 "-" "{agent}" {rtime}'


class CollectTest(unittest.TestCase):
    def test_two_shards(self):
        with MockServer() as server:
            server.add("GET", "/api/shards", (200, {"items": [
                {"id": "a", "path": "/shards/a"}, {"id": "b", "path": "/shards/b"}]}))
            server.add("GET", "/api/shards/a", (200, make() + "\n" + make(ip="10.0.0.2", status=500) + "\n"))
            server.add("GET", "/api/shards/b", (200, "junk\n" + make(rtime="0.300", agent='x \\"y\\"')))
            result = collect(server.url("/api"), sleep=Sleeps())
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["malformed"], 1)
        self.assertEqual(result["status"], {"200": 2, "500": 1})
        self.assertEqual(result["top_ips"], [["10.0.0.1", 2], ["10.0.0.2", 1]])
        self.assertEqual(result["p95_ms"], 300)
        self.assertEqual((result["shards"], result["missing_shards"]), (2, 0))

    def test_paginated_listing_and_retry(self):
        with MockServer() as server:
            server.add("GET", "/shards", (200, {"items": [{"id": "a", "path": "/s/a"}]},
                                          {"Link": '</shards?page=2>; rel="next"'}))
            server.add("GET", "/shards?page=2", (200, {"items": [{"id": "b", "path": "/s/b"}]}))
            server.add("GET", "/s/a", (503, "busy"), (200, make()))
            server.add("GET", "/s/b", (200, make()))
            sleeps = Sleeps()
            result = collect(server.url(), sleep=sleeps)
        self.assertEqual((result["total"], result["shards"]), (2, 2))
        self.assertEqual(sleeps, [0.5])

    def test_listing_error_raises(self):
        with MockServer() as server:
            server.add("GET", "/shards", (403, "denied"))
            with self.assertRaises(ApiError) as ctx:
                collect(server.url(), sleep=Sleeps())
        self.assertEqual((ctx.exception.status, ctx.exception.body), (403, "denied"))


if __name__ == "__main__":
    unittest.main()
