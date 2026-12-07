import gzip
import os
import tempfile
import unittest
from datetime import datetime, timezone

from logpro import open_log, parse_line, summarize


def make(ip="10.0.0.1", time="10/Oct/2026:13:55:36 +0800", status=200, agent="ua", rtime="0.100"):
    return f'{ip} - - [{time}] "GET / HTTP/1.1" {status} 1 "-" "{agent}" {rtime}'


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


class ParseLineTest(unittest.TestCase):
    def test_fields_and_utc(self):
        record = parse_line(make(agent='curl \\"x\\"'))
        self.assertEqual(record["time"], utc(2026, 10, 10, 5, 55, 36))
        self.assertEqual(record["user_agent"], 'curl "x"')
        self.assertEqual(record["request_time_ms"], 100)

    def test_malformed(self):
        self.assertIsNone(parse_line("garbage"))


class SummarizeTest(unittest.TestCase):
    def test_summary_with_hours(self):
        lines = [
            make(time="10/Oct/2026:13:10:00 +0800"),
            make(time="10/Oct/2026:14:10:00 +0800", ip="10.0.0.2", status=404, rtime="0.300"),
            "junk",
        ]
        result = summarize(lines)
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["malformed"], 1)
        self.assertEqual(result["status"], {"200": 1, "404": 1})
        self.assertEqual(result["p95_ms"], 300)
        self.assertEqual(result["by_hour"], {"2026-10-10T05": 1, "2026-10-10T06": 1})

    def test_window(self):
        lines = [
            make(time="10/Oct/2026:05:00:00 +0000"),
            make(time="10/Oct/2026:06:00:00 +0000"),
            make(time="10/Oct/2026:07:00:00 +0000"),
        ]
        result = summarize(lines, since=utc(2026, 10, 10, 6), until=utc(2026, 10, 10, 7))
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["by_hour"], {"2026-10-10T06": 1})


class OpenLogTest(unittest.TestCase):
    def test_gzip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "access.log.gz")
            with gzip.open(path, "wt", encoding="utf-8") as handle:
                handle.write(make() + "\n" + make() + "\n")
            self.assertEqual(summarize(open_log(path))["total"], 2)


if __name__ == "__main__":
    unittest.main()
