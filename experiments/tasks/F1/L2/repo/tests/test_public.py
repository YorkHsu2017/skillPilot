import unittest
from datetime import datetime, timezone

from applog import parse_line, summarize

LINE = (
    '2026-10-10T13:55:36+08:00 203.0.113.9 "GET /api/items?id=3 HTTP/1.1" 200 127 '
    '"Mozilla/5.0 (X11; Linux)"'
)


class ParseLineTest(unittest.TestCase):
    def test_basic_fields(self):
        record = parse_line(LINE)
        self.assertEqual(record["ip"], "203.0.113.9")
        self.assertEqual(record["method"], "GET")
        self.assertEqual(record["path"], "/api/items?id=3")
        self.assertEqual(record["status"], 200)
        self.assertEqual(record["duration_ms"], 127)
        self.assertEqual(record["user_agent"], "Mozilla/5.0 (X11; Linux)")

    def test_time_is_utc(self):
        record = parse_line(LINE)
        self.assertEqual(record["time"], datetime(2026, 10, 10, 5, 55, 36, tzinfo=timezone.utc))

    def test_escaped_quote_in_user_agent(self):
        line = '2026-10-10T00:00:00+00:00 10.0.0.1 "POST /login HTTP/1.1" 302 - "curl \\"x\\" 8.0"'
        record = parse_line(line)
        self.assertEqual(record["user_agent"], 'curl "x" 8.0')
        self.assertIsNone(record["duration_ms"])

    def test_malformed(self):
        self.assertIsNone(parse_line("garbage"))
        self.assertIsNone(parse_line(LINE.replace('"GET /api/items?id=3 HTTP/1.1"', '"-"')))


class SummarizeTest(unittest.TestCase):
    def test_summary(self):
        lines = [
            LINE,
            LINE.replace("203.0.113.9", "10.0.0.2").replace(" 200 ", " 404 "),
            "not a log line",
            LINE.replace(" 127 ", " 300 "),
        ]
        result = summarize(lines)
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["malformed"], 1)
        self.assertEqual(result["status"], {"200": 2, "404": 1})
        self.assertEqual(result["top_ips"], [["203.0.113.9", 2], ["10.0.0.2", 1]])
        self.assertEqual(result["p95_ms"], 300)


if __name__ == "__main__":
    unittest.main()
