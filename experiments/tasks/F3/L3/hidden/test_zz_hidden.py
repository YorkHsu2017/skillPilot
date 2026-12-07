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

    def advance(self, seconds):
        self.now += seconds


def client(server, fake, **kwargs):
    return Client(server.url(), sleep=fake.sleep, clock=fake.clock, **kwargs)


class HiddenRetryTest(unittest.TestCase):
    def test_backoff_give_up_and_retry_after(self):
        with MockServer() as server:
            server.add("GET", "/x", (500, "e"), (429, "", {"Retry-After": "2"}), (500, "e"), (500, "last"))
            fake = FakeTime()
            with self.assertRaises(ApiError) as ctx:
                client(server, fake).request("GET", "/x")
            self.assertEqual((ctx.exception.status, ctx.exception.body), (500, "last"))
            self.assertEqual(fake.sleeps, [0.5, 2, 2.0])

    def test_post_not_retried(self):
        with MockServer() as server:
            server.add("POST", "/x", (503, ""), (200, {}))
            fake = FakeTime()
            with self.assertRaises(ApiError):
                client(server, fake).request("POST", "/x", {"a": 1})
            self.assertEqual((fake.sleeps, len(server.requests)), ([], 1))


class HiddenCacheTest(unittest.TestCase):
    def test_cached_link_header_drives_pagination(self):
        with MockServer() as server:
            link = {"ETag": "W/\"p1\"", "Link": '</items?page=2>; rel="next"'}
            server.add("GET", "/items", (200, {"items": [1]}, link), (304, None))
            server.add("GET", "/items?page=2", (200, {"items": [2]}))
            c = client(server, FakeTime())
            self.assertEqual(c.get_all("/items"), [1, 2])
            self.assertEqual(c.get_all("/items"), [1, 2])
            self.assertEqual(server.requests[2]["headers"]["If-None-Match"], 'W/"p1"')
            self.assertNotIn("If-None-Match", server.requests[3]["headers"])

    def test_new_etag_replaces_entry(self):
        with MockServer() as server:
            server.add("GET", "/d", (200, {"v": 1}, {"ETag": "a"}), (200, {"v": 2}, {"ETag": "b"}), (304, None))
            c = client(server, FakeTime())
            self.assertEqual([c.request("GET", "/d")[1] for _ in range(3)], [{"v": 1}, {"v": 2}, {"v": 2}])
            self.assertEqual([r["headers"].get("If-None-Match") for r in server.requests], [None, "a", "b"])

    def test_cache_is_per_url_and_get_only(self):
        with MockServer() as server:
            server.add("GET", "/d?x=1", (200, {"v": 1}, {"ETag": "a"}))
            server.add("GET", "/d?x=2", (200, {"v": 2}))
            server.add("PUT", "/d?x=1", (200, {"put": True}, {"ETag": "z"}))
            c = client(server, FakeTime())
            c.request("GET", "/d?x=1")
            c.request("GET", "/d?x=2")
            c.request("PUT", "/d?x=1", {})
            c.request("GET", "/d?x=1")
            headers = [r["headers"].get("If-None-Match") for r in server.requests]
            self.assertEqual(headers, [None, None, None, "a"])

    def test_304_without_cache_and_retry_then_hit(self):
        with MockServer() as server:
            server.add("GET", "/n", (304, None))
            with self.assertRaises(ApiError) as ctx:
                client(server, FakeTime()).request("GET", "/n")
            self.assertEqual(ctx.exception.status, 304)
            server.add("GET", "/d", (200, {"v": 1}, {"ETag": "a"}), (503, ""), (304, None))
            fake = FakeTime()
            c = client(server, fake)
            c.request("GET", "/d")
            self.assertEqual(c.request("GET", "/d"), (200, {"v": 1}))
            self.assertEqual(fake.sleeps, [0.5])

    def test_no_etag_no_cache(self):
        with MockServer() as server:
            server.add("GET", "/d", (200, {"v": 1}))
            c = client(server, FakeTime())
            c.request("GET", "/d")
            c.request("GET", "/d")
            self.assertNotIn("If-None-Match", server.requests[1]["headers"])


class HiddenRateLimitTest(unittest.TestCase):
    def test_partial_wait_and_no_wait_after_gap(self):
        with MockServer() as server:
            server.add("GET", "/x", (200, {}))
            fake = FakeTime()
            c = client(server, fake, min_interval=1.0)
            c.request("GET", "/x")
            fake.advance(0.25)
            c.request("GET", "/x")
            fake.advance(5)
            c.request("GET", "/x")
            self.assertEqual(fake.sleeps, [0.75])

    def test_retry_delay_then_rate_limit(self):
        with MockServer() as server:
            server.add("GET", "/x", (503, ""), (503, "", {"Retry-After": "3"}), (200, {"ok": 1}))
            fake = FakeTime()
            c = client(server, fake, min_interval=2.0)
            self.assertEqual(c.request("GET", "/x"), (200, {"ok": 1}))
            self.assertEqual(fake.sleeps, [0.5, 1.5, 3])

    def test_pages_are_rate_limited(self):
        with MockServer() as server:
            server.add("GET", "/i", (200, {"items": [1]}, {"Link": '<i2>; rel="next"'}))
            server.add("GET", "/i2", (200, {"items": [2]}))
            fake = FakeTime()
            self.assertEqual(client(server, fake, min_interval=0.5).get_all("/i"), [1, 2])
            self.assertEqual(fake.sleeps, [0.5])

    def test_zero_interval_never_sleeps(self):
        with MockServer() as server:
            server.add("GET", "/x", (200, {}))
            fake = FakeTime()
            c = client(server, fake)
            for _ in range(3):
                c.request("GET", "/x")
            self.assertEqual(fake.sleeps, [])


if __name__ == "__main__":
    unittest.main()
