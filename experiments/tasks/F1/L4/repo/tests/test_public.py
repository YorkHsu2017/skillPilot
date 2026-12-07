import unittest

from logalert import evaluate


def make(time="10/Oct/2026:13:10:00 +0800", status=200, rtime="0.100", agent="ua"):
    return f'10.0.0.1 - - [{time}] "GET / HTTP/1.1" {status} 1 "-" "{agent}" {rtime}'


class ConfigTest(unittest.TestCase):
    def test_invalid_config_reports_all_errors(self):
        config = {"rules": [{"name": "x", "metric": "latency", "threshold": "5"}, {"metric": "p95_ms"}]}
        result = evaluate([make()], config)
        self.assertEqual(result["alerts"], [])
        self.assertEqual(
            result["errors"],
            [
                "$.rules[0].metric: unsupported metric",
                "$.rules[0].threshold: expected number",
                "$.rules[1].name: missing required key",
                "$.rules[1].threshold: missing required key",
            ],
        )

    def test_bool_threshold(self):
        result = evaluate([], {"rules": [{"name": "x", "metric": "p95_ms", "threshold": True}]})
        self.assertEqual(result["errors"], ["$.rules[0].threshold: expected number"])


class EvaluateTest(unittest.TestCase):
    def test_error_rate_by_utc_hour(self):
        lines = [
            make(status=500),
            make(status=200),
            make(time="10/Oct/2026:14:10:00 +0800", status=200),
            "junk",
        ]
        config = {"rules": [{"name": "errors", "metric": "error_rate", "threshold": 0.2}]}
        result = evaluate(lines, config)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["malformed"], 1)
        self.assertEqual(result["alerts"], [{"hour": "2026-10-10T05", "rule": "errors", "value": 0.5}])

    def test_p95_with_min_requests(self):
        lines = [make(rtime="0.300"), make(rtime="0.100", agent='a \\"b\\"')]
        config = {"rules": [{"name": "slow", "metric": "p95_ms", "threshold": 250, "min_requests": 2}]}
        self.assertEqual(
            evaluate(lines, config)["alerts"],
            [{"hour": "2026-10-10T05", "rule": "slow", "value": 300}],
        )
        config["rules"][0]["min_requests"] = 3
        self.assertEqual(evaluate(lines, config)["alerts"], [])


if __name__ == "__main__":
    unittest.main()
