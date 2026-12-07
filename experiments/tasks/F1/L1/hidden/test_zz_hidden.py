import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone

from logstats import parse_line, summarize


def make(ip="10.0.0.1", time="10/Oct/2026:13:55:36 +0800", request="GET / HTTP/1.1",
         status=200, size="10", agent="ua", rtime="0.100"):
    return f'{ip} - - [{time}] "{request}" {status} {size} "-" "{agent}" {rtime}'


class HiddenParseTest(unittest.TestCase):
    def test_ipv6(self):
        record = parse_line(make(ip="2001:db8::1"))
        self.assertEqual(record["ip"], "2001:db8::1")

    def test_negative_offset_crosses_day(self):
        record = parse_line(make(time="31/Dec/2026:22:30:00 -0300"))
        self.assertEqual(record["time"], datetime(2027, 1, 1, 1, 30, tzinfo=timezone.utc))
        self.assertEqual(record["time"].utcoffset().total_seconds(), 0)

    def test_backslash_escape(self):
        record = parse_line(make(agent='a\\\\b \\"c\\"'))
        self.assertEqual(record["user_agent"], 'a\\b "c"')

    def test_missing_request_time(self):
        self.assertIsNone(parse_line(make(rtime="-"))["request_time_ms"])

    def test_bad_inputs_never_raise(self):
        for line in [
            make(time="99/Foo/2026:13:55:36 +0800"),
            make(request="GET /only-two"),
            make(status="20x"),
            make(rtime="fast"),
            '10.0.0.1 - - [10/Oct/2026:13:55:36 +0800] "GET / HTTP/1.1 200 1 "-" "ua" 0.1',
            "",
        ]:
            self.assertIsNone(parse_line(line), line)


class HiddenSummaryTest(unittest.TestCase):
    def test_blank_lines_ignored(self):
        result = summarize([make(), "", "   \n", "junk\n"])
        self.assertEqual((result["total"], result["malformed"]), (1, 1))

    def test_top_ips_ties_and_limit(self):
        ips = ["10.0.0.2", "10.0.0.1", "10.0.0.3", "10.0.0.4", "10.0.0.4", "10.0.0.5"]
        result = summarize(make(ip=ip) for ip in ips)
        self.assertEqual(result["top_ips"], [["10.0.0.4", 2], ["10.0.0.1", 1], ["10.0.0.2", 1]])

    def test_p95_nearest_rank(self):
        lines = [make(rtime=f"0.{i:03d}") for i in range(1, 21)]
        self.assertEqual(summarize(lines)["p95_ms"], 19)
        lines = [make(rtime=f"0.{i:03d}") for i in range(1, 22)]
        self.assertEqual(summarize(lines)["p95_ms"], 20)

    def test_p95_skips_missing_and_none_when_empty(self):
        lines = [make(rtime="-"), make(rtime="1.5"), make(rtime="-")]
        result = summarize(lines)
        self.assertEqual(result["p95_ms"], 1500)
        self.assertEqual(result["total"], 3)
        self.assertIsNone(summarize([make(rtime="-")])["p95_ms"])
        self.assertIsNone(summarize([])["p95_ms"])

    def test_status_keys_are_strings(self):
        result = summarize([make(status=500), make(status=500), make(status=201)])
        self.assertEqual(result["status"], {"500": 2, "201": 1})


class HiddenCliTest(unittest.TestCase):
    def test_cli_prints_sorted_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "access.log")
            with open(path, "wb") as handle:
                handle.write((make() + "\n" + "bad \xff line\n").encode("latin-1"))
            output = subprocess.run(
                [sys.executable, "-m", "logstats", path],
                capture_output=True, text=True, check=True,
            ).stdout
        data = json.loads(output)
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["malformed"], 1)
        self.assertEqual(output.strip(), json.dumps(data, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
