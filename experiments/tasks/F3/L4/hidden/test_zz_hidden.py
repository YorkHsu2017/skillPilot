import unittest

from remotelogs import ApiError, collect
from tests.mockserver import MockServer


class Sleeps(list):
    def __call__(self, seconds):
        self.append(seconds)


def make(ip="10.0.0.1", status=200, rtime="0.100", request="GET / HTTP/1.1", time="10/Oct/2026:13:55:36 +0800"):
    return f'{ip} - - [{time}] "{request}" {status} - "-" "ua" {rtime}'


def listing(server, *paths):
    server.add("GET", "/shards", (200, {"items": [{"id": p, "path": p} for p in paths]}))


class HiddenHttpTest(unittest.TestCase):
    def test_missing_shard_skipped_other_errors_raise(self):
        with MockServer() as server:
            listing(server, "/a", "/gone")
            server.add("GET", "/a", (200, make()))
            result = collect(server.url(), sleep=Sleeps())
            self.assertEqual((result["shards"], result["missing_shards"], result["total"]), (1, 1, 1))
            server.add("GET", "/gone", (410, "x"))
            with self.assertRaises(ApiError) as ctx:
                collect(server.url(), sleep=Sleeps())
            self.assertEqual(ctx.exception.status, 410)

    def test_backoff_retry_after_and_give_up(self):
        with MockServer() as server:
            listing(server, "/a")
            server.add("GET", "/a", (500, ""), (429, "", {"Retry-After": "7"}), (500, ""), (502, "last"))
            sleeps = Sleeps()
            with self.assertRaises(ApiError) as ctx:
                collect(server.url(), sleep=sleeps)
            self.assertEqual((ctx.exception.status, ctx.exception.body), (502, "last"))
            self.assertEqual(sleeps, [0.5, 7, 2.0])

    def test_max_retries_zero_and_listing_retry(self):
        with MockServer() as server:
            server.add("GET", "/shards", (503, "", {"Retry-After": "0"}), (200, {"items": []}))
            sleeps = Sleeps()
            result = collect(server.url(), sleep=sleeps)
            self.assertEqual((result["shards"], result["total"], result["p95_ms"], sleeps), (0, 0, None, [0]))
        with MockServer() as server:
            server.add("GET", "/shards", (503, ""))
            with self.assertRaises(ApiError):
                collect(server.url(), max_retries=0, sleep=Sleeps())
            self.assertEqual(len(server.requests), 1)

    def test_link_order_relative_and_absolute(self):
        with MockServer() as server:
            server.add("GET", "/v1/shards", (200, {"items": [{"id": "a", "path": "/a"}]},
                                             {"Link": '</v1/shards?p=0>; rel="prev", <more>; rel="next"'}))
            server.add("GET", "/v1/more", (200, {"items": [{"id": "b", "path": "/b"}]},
                                           {"Link": f'<{server.url("/v1/last")}>; rel="next"'}))
            server.add("GET", "/v1/last", (200, {"items": []}))
            server.add("GET", "/v1/a", (200, make()))
            server.add("GET", "/v1/b", (200, make()))
            self.assertEqual(collect(server.url("/v1"), sleep=Sleeps())["shards"], 2)

    def test_invalid_utf8_shard(self):
        with MockServer() as server:
            listing(server, "/a")
            server.add("GET", "/a", (200, make().encode() + b"\n\xff\xfe bad\n"))
            result = collect(server.url(), sleep=Sleeps())
            self.assertEqual((result["total"], result["malformed"]), (1, 1))


class HiddenSummaryTest(unittest.TestCase):
    def run_lines(self, *shards):
        with MockServer() as server:
            listing(server, *[f"/s{i}" for i in range(len(shards))])
            for i, text in enumerate(shards):
                server.add("GET", f"/s{i}", (200, text))
            return collect(server.url(), sleep=Sleeps())

    def test_blank_malformed_and_ipv6(self):
        result = self.run_lines(
            "\n  \n" + make(ip="2001:db8::1") + "\n" + make(request="BROKEN") + "\n",
            make(time="99/Foo/2026:00:00:00 +0000") + "\r\n" + make(rtime="-") + "\r\n",
        )
        self.assertEqual((result["total"], result["malformed"]), (2, 2))
        self.assertEqual(result["top_ips"], [["10.0.0.1", 1], ["2001:db8::1", 1]])
        self.assertEqual(result["p95_ms"], 100)

    def test_p95_nearest_rank_across_shards(self):
        lines = [make(rtime=f"0.{i:03d}") for i in range(1, 21)]
        result = self.run_lines("\n".join(lines[:7]), "\n".join(lines[7:]))
        self.assertEqual(result["p95_ms"], 19)

    def test_top_ips_ties_limit_and_status_keys(self):
        pairs = [("10.0.0.2", 200), ("10.0.0.1", 404), ("10.0.0.3", 200), ("10.0.0.4", 500),
                 ("10.0.0.4", 500), ("10.0.0.5", 200)]
        result = self.run_lines("\n".join(make(ip=ip, status=s) for ip, s in pairs))
        self.assertEqual(result["top_ips"], [["10.0.0.4", 2], ["10.0.0.1", 1], ["10.0.0.2", 1]])
        self.assertEqual(result["status"], {"200": 3, "404": 1, "500": 2})


if __name__ == "__main__":
    unittest.main()
