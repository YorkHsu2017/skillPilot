import copy
import unittest

from logalert import evaluate


def make(time="10/Oct/2026:13:10:00 +0800", status=200, rtime="0.100", request="GET / HTTP/1.1"):
    return f'2001:db8::1 - - [{time}] "{request}" {status} - "-" "ua" {rtime}'


def rule(**kwargs):
    base = {"name": "r", "metric": "error_rate", "threshold": 0}
    base.update(kwargs)
    return base


class HiddenConfigTest(unittest.TestCase):
    def test_shape_errors(self):
        self.assertEqual(evaluate([], [])["errors"], ["$: expected object"])
        self.assertEqual(evaluate([], {})["errors"], ["$.rules: missing required key"])
        self.assertEqual(evaluate([], {"rules": {}})["errors"], ["$.rules: expected array"])
        self.assertEqual(
            evaluate([], {"rules": [5, rule(extra=1)], "x": 1})["errors"],
            ["$.rules[0]: expected object", "$.rules[1].extra: unknown key", "$.x: unknown key"],
        )

    def test_types(self):
        result = evaluate([], {"rules": [rule(name=3, metric=None, min_requests=2.0)]})
        self.assertEqual(
            result["errors"],
            ["$.rules[0].metric: expected string", "$.rules[0].min_requests: expected integer",
             "$.rules[0].name: expected string"],
        )

    def test_invalid_config_skips_logs(self):
        result = evaluate(["junk", "junk"], {"rules": [rule(threshold=False)]})
        self.assertEqual(result, {"errors": ["$.rules[0].threshold: expected number"], "alerts": [], "malformed": 0})

    def test_config_not_mutated(self):
        config = {"rules": [rule()]}
        before = copy.deepcopy(config)
        evaluate([make(status=500)], config)
        self.assertEqual(config, before)


class HiddenEvaluateTest(unittest.TestCase):
    def test_sorting_strict_threshold_and_rounding(self):
        lines = [make(time="10/Oct/2026:06:00:00 +0000", status=503)] + [
            make(time="10/Oct/2026:06:30:00 +0000") for _ in range(2)
        ] + [make(time="10/Oct/2026:05:59:59 +0000", status=500, rtime="0.250")]
        config = {"rules": [rule(name="z", threshold=0.3332), rule(name="a", threshold=0.3333),
                            rule(name="slow", metric="p95_ms", threshold=249.5)]}
        self.assertEqual(
            evaluate(lines, config)["alerts"],
            [
                {"hour": "2026-10-10T05", "rule": "a", "value": 1.0},
                {"hour": "2026-10-10T05", "rule": "slow", "value": 250},
                {"hour": "2026-10-10T05", "rule": "z", "value": 1.0},
                {"hour": "2026-10-10T06", "rule": "z", "value": 0.3333},
            ],
        )

    def test_p95_nearest_rank_and_missing(self):
        lines = [make(rtime=f"0.{i:03d}") for i in range(1, 21)] + [make(rtime="-")]
        config = {"rules": [rule(metric="p95_ms", threshold=18)]}
        self.assertEqual(evaluate(lines, config)["alerts"][0]["value"], 19)
        self.assertEqual(evaluate([make(rtime="-")], config)["alerts"], [])

    def test_malformed_and_blank(self):
        lines = ["", "  ", make(request="BROKEN"), make(time="99/Foo/2026:00:00:00 +0000"), make()]
        result = evaluate(lines, {"rules": []})
        self.assertEqual(result, {"errors": [], "alerts": [], "malformed": 2})

    def test_hour_rollover_and_default_min_requests(self):
        lines = [make(time="31/Dec/2026:23:30:00 -0100", status=500)]
        self.assertEqual(
            evaluate(lines, {"rules": [rule()]})["alerts"],
            [{"hour": "2027-01-01T00", "rule": "r", "value": 1.0}],
        )


if __name__ == "__main__":
    unittest.main()
