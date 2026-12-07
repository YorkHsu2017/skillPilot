import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from logpro import open_log, parse_line, summarize


def make(ip="10.0.0.1", time="10/Oct/2026:13:55:36 +0800", request="GET / HTTP/1.1",
         status=200, agent="ua", rtime="0.100"):
    return f'{ip} - - [{time}] "{request}" {status} 1 "-" "{agent}" {rtime}'


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


class HiddenParseTest(unittest.TestCase):
    def test_ipv6_backslash_and_offset(self):
        record = parse_line(make(ip="2001:db8::1", agent='a\\\\b', time="31/Dec/2026:22:30:00 -0300"))
        self.assertEqual(record["ip"], "2001:db8::1")
        self.assertEqual(record["user_agent"], "a\\b")
        self.assertEqual(record["time"], utc(2027, 1, 1, 1, 30))

    def test_bad_inputs_never_raise(self):
        for line in [make(time="99/Foo/2026:13:55:36 +0800"), make(request="GET /x"), make(rtime="x"), ""]:
            self.assertIsNone(parse_line(line), line)


class HiddenSummaryTest(unittest.TestCase):
    def test_window_bounds_and_non_utc_bounds(self):
        lines = [make(time="10/Oct/2026:06:00:00 +0000"), make(time="10/Oct/2026:06:59:59 +0000"),
                 make(time="10/Oct/2026:07:00:00 +0000"), "junk", ""]
        since = datetime(2026, 10, 10, 14, tzinfo=timezone(timedelta(hours=8)))
        result = summarize(lines, since=since, until=utc(2026, 10, 10, 7))
        self.assertEqual((result["total"], result["malformed"]), (2, 1))
        self.assertEqual(summarize(lines, until=utc(2026, 10, 10, 6))["total"], 0)
        self.assertEqual(summarize(lines, since=utc(2026, 10, 10, 7))["by_hour"], {"2026-10-10T07": 1})

    def test_window_applies_to_all_stats(self):
        lines = [make(time="10/Oct/2026:05:00:00 +0000", ip="10.9.9.9", status=500, rtime="9.000"),
                 make(time="10/Oct/2026:08:00:00 +0000", ip="10.1.1.1", rtime="0.010")]
        result = summarize(lines, since=utc(2026, 10, 10, 6))
        self.assertEqual(result["top_ips"], [["10.1.1.1", 1]])
        self.assertEqual(result["status"], {"200": 1})
        self.assertEqual(result["p95_ms"], 10)

    def test_hour_bucket_day_rollover(self):
        result = summarize([make(time="31/Dec/2026:23:30:00 -0100")])
        self.assertEqual(result["by_hour"], {"2027-01-01T00": 1})

    def test_ties_p95_and_empty(self):
        ips = ["10.0.0.2", "10.0.0.1", "10.0.0.3", "10.0.0.4", "10.0.0.4", "10.0.0.5"]
        result = summarize([make(ip=ip, rtime=f"0.{i:03d}") for i, ip in enumerate(ips, 1)])
        self.assertEqual(result["top_ips"], [["10.0.0.4", 2], ["10.0.0.1", 1], ["10.0.0.2", 1]])
        self.assertEqual(result["p95_ms"], 6)
        empty = summarize([])
        self.assertEqual((empty["p95_ms"], empty["by_hour"]), (None, {}))


class HiddenOpenLogTest(unittest.TestCase):
    def test_streams_and_replaces_bad_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = os.path.join(tmp, "a.log")
            with open(plain, "wb") as handle:
                handle.write(make().encode() + b"\n\xff\xfe junk\n")
            lines = open_log(plain)
            self.assertIs(iter(lines), lines)
            result = summarize(lines)
            self.assertEqual((result["total"], result["malformed"]), (1, 1))

    def test_cli_gzip_with_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.log.gz")
            with gzip.open(path, "wt", encoding="utf-8") as handle:
                handle.write(make(time="10/Oct/2026:05:00:00 +0000") + "\n")
                handle.write(make(time="10/Oct/2026:06:30:00 +0000") + "\n")
            output = subprocess.run(
                [sys.executable, "-m", "logpro", path, "--since", "2026-10-10T06:00:00Z",
                 "--until", "2026-10-10T15:00:00+08:00"],
                capture_output=True, text=True, check=True,
            ).stdout
        data = json.loads(output)
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["by_hour"], {"2026-10-10T06": 1})
        self.assertEqual(output.strip(), json.dumps(data, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
