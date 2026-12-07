import unittest
from datetime import datetime, timezone

from applog import parse_line, summarize


def make(time="2026-10-10T13:55:36+08:00", ip="10.0.0.1", request="GET / HTTP/1.1",
         status=200, duration="100", agent="ua"):
    return f'{time} {ip} "{request}" {status} {duration} "{agent}"'


class HiddenParseTest(unittest.TestCase):
    def test_zulu_time(self):
        record = parse_line(make(time="2026-10-10T05:55:36Z"))
        self.assertEqual(record["time"], datetime(2026, 10, 10, 5, 55, 36, tzinfo=timezone.utc))

    def test_fractional_seconds(self):
        record = parse_line(make(time="2026-10-10T05:55:36.250Z"))
        self.assertEqual(record["time"], datetime(2026, 10, 10, 5, 55, 36, 250000, tzinfo=timezone.utc))

    def test_negative_offset_crosses_day(self):
        record = parse_line(make(time="2026-12-31T22:30:00-03:00"))
        self.assertEqual(record["time"], datetime(2027, 1, 1, 1, 30, tzinfo=timezone.utc))
        self.assertEqual(record["time"].utcoffset().total_seconds(), 0)

    def test_ipv6_and_backslash(self):
        record = parse_line(make(ip="2001:db8::1", agent='a\\\\b \\"c\\"'))
        self.assertEqual(record["ip"], "2001:db8::1")
        self.assertEqual(record["user_agent"], 'a\\b "c"')

    def test_bad_inputs_never_raise(self):
        for line in [
            make(time="2026-10-10T13:55:36"),
            make(time="2026-13-40T13:55:36Z"),
            make(time="yesterday"),
            make(request="GET /only-two"),
            make(status="20x"),
            make(duration="1.5"),
            make(duration="-3"),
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
        lines = [make(duration=str(i)) for i in range(1, 21)]
        self.assertEqual(summarize(lines)["p95_ms"], 19)
        lines = [make(duration=str(i)) for i in range(21, 0, -1)]
        self.assertEqual(summarize(lines)["p95_ms"], 20)

    def test_p95_skips_missing_and_none_when_empty(self):
        result = summarize([make(duration="-"), make(duration="1500"), make(duration="-")])
        self.assertEqual((result["p95_ms"], result["total"]), (1500, 3))
        self.assertIsNone(summarize([make(duration="-")])["p95_ms"])
        self.assertIsNone(summarize([])["p95_ms"])

    def test_status_keys_are_strings(self):
        result = summarize([make(status=500), make(status=500), make(status=201)])
        self.assertEqual(result["status"], {"500": 2, "201": 1})


if __name__ == "__main__":
    unittest.main()
