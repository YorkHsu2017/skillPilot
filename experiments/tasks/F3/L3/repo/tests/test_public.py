import unittest

from pagerplus import ApiError, Client
from tests.mockserver import MockServer


class FakeTime:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def client(server, fake, **kwargs):
    return Client(server.url(), sleep=fake.sleep, clock=fake.clock, **kwargs)


class BasicsTest(unittest.TestCase):
    def test_get_and_retry(self):
        with MockServer() as server:
            server.add("GET", "/x", (503, "busy"), (200, {"ok": 1}))
            fake = FakeTime()
            self.assertEqual(client(server, fake).request("GET", "/x"), (200, {"ok": 1}))
            self.assertEqual(fake.sleeps, [0.5])

    def test_error(self):
        with MockServer() as server:
            server.add("GET", "/x", (404, "nope"))
            with self.assertRaises(ApiError) as ctx:
                client(server, FakeTime()).request("GET", "/x")
            self.assertEqual(ctx.exception.status, 404)

    def test_pagination(self):
        with MockServer() as server:
            server.add("GET", "/items", (200, {"items": [1]}, {"Link": '</items?page=2>; rel="next"'}))
            server.add("GET", "/items?page=2", (200, {"items": [2]}))
            self.assertEqual(client(server, FakeTime()).get_all("/items"), [1, 2])


class CacheTest(unittest.TestCase):
    def test_etag_round_trip(self):
        with MockServer() as server:
            server.add("GET", "/doc", (200, {"v": 1}, {"ETag": '"abc"'}), (304, None))
            c = client(server, FakeTime())
            self.assertEqual(c.request("GET", "/doc"), (200, {"v": 1}))
            self.assertEqual(c.request("GET", "/doc"), (200, {"v": 1}))
            self.assertNotIn("If-None-Match", server.requests[0]["headers"])
            self.assertEqual(server.requests[1]["headers"]["If-None-Match"], '"abc"')


class RateLimitTest(unittest.TestCase):
    def test_spacing(self):
        with MockServer() as server:
            server.add("GET", "/x", (200, {}))
            fake = FakeTime()
            c = client(server, fake, min_interval=1.0)
            c.request("GET", "/x")
            c.request("GET", "/x")
            self.assertEqual(fake.sleeps, [1.0])


if __name__ == "__main__":
    unittest.main()
