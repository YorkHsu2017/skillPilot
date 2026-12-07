import copy
import unittest

from apicheck import ApiError, check
from tests.mockserver import MockServer

SCHEMA = {
    "type": "object",
    "required": ["id", "dims", "region"],
    "properties": {
        "id": {},
        "region": {"type": "string", "default": "eu"},
        "dims": {
            "type": "object",
            "required": ["w"],
            "properties": {"w": {"type": "integer"}, "h": {"type": "integer"}},
        },
        "meta": {"type": "object", "additional": True},
        "sizes": {"type": "array", "items": {"type": "number"}},
    },
}


class Sleeps(list):
    def __call__(self, seconds):
        self.append(seconds)


def run(items, schema=SCHEMA):
    with MockServer() as server:
        server.add("GET", "/i", (200, {"items": items}))
        return check(server.url(), "/i", schema, sleep=Sleeps())


class HiddenValidationTest(unittest.TestCase):
    def test_nested_and_number_rules(self):
        result = run([
            {"id": 1, "dims": {"w": 3.0, "h": False}, "sizes": [1, 2.5, True]},
            {"id": "ok", "dims": {"w": 1}, "meta": {"anything": [1]}},
            {"id": "x", "dims": [], "sizes": "nope"},
        ])
        self.assertEqual(result["valid"], 1)
        self.assertEqual(result["invalid"], [
            {"index": 0, "id": 1, "errors": ["$.dims.h: expected integer", "$.dims.w: expected integer",
                                             "$.sizes[2]: expected number"]},
            {"index": 2, "id": "x", "errors": ["$.dims: expected object", "$.sizes: expected array"]},
        ])

    def test_non_object_items_and_missing_nested(self):
        result = run([5, None, {"dims": {}}])
        self.assertEqual(result["invalid"], [
            {"index": 0, "id": None, "errors": ["$: expected object"]},
            {"index": 1, "id": None, "errors": ["$: expected object"]},
            {"index": 2, "id": None, "errors": ["$.dims.w: missing required key", "$.id: missing required key"]},
        ])

    def test_sorted_as_plain_strings(self):
        schema = {"type": "array", "items": {"type": "integer"}}
        sizes = [1] * 11
        sizes[2] = sizes[10] = "x"
        result = run([sizes], schema)
        self.assertEqual(result["invalid"][0]["errors"], ["$[10]: expected integer", "$[2]: expected integer"])

    def test_schema_not_mutated(self):
        schema = copy.deepcopy(SCHEMA)
        run([{"id": 1, "dims": {"w": 1}}], schema)
        self.assertEqual(schema, SCHEMA)


class HiddenHttpTest(unittest.TestCase):
    def test_link_order_relative_absolute_and_page_retry(self):
        with MockServer() as server:
            server.add("GET", "/v1/i", (200, {"items": [{"id": "a", "dims": {"w": 1}}]},
                                        {"Link": '</v1/i?p=0>; rel="prev", <i2>; rel="next"'}))
            server.add("GET", "/v1/i2", (429, "", {"Retry-After": "2"}),
                       (200, {"items": [7]}, {"Link": f'<{server.url("/v1/i3")}>; rel="next"'}))
            server.add("GET", "/v1/i3", (200, {"items": []}))
            sleeps = Sleeps()
            result = check(server.url("/v1"), "/i", SCHEMA, sleep=sleeps)
        self.assertEqual((result["checked"], result["valid"], sleeps), (2, 1, [2]))
        self.assertEqual(result["invalid"][0]["index"], 1)

    def test_backoff_and_give_up(self):
        with MockServer() as server:
            server.add("GET", "/i", (500, ""), (503, "", {"Retry-After": "x"}), (500, ""), (500, "final"))
            sleeps = Sleeps()
            with self.assertRaises(ApiError) as ctx:
                check(server.url(), "/i", SCHEMA, sleep=sleeps)
        self.assertEqual((ctx.exception.status, ctx.exception.body), (500, "final"))
        self.assertEqual(sleeps, [0.5, 1.0, 2.0])

    def test_max_retries_and_4xx(self):
        with MockServer() as server:
            server.add("GET", "/i", (503, ""))
            with self.assertRaises(ApiError):
                check(server.url(), "/i", SCHEMA, max_retries=0, sleep=Sleeps())
            self.assertEqual(len(server.requests), 1)
        with MockServer() as server:
            server.add("GET", "/i", (200, {"items": []}, {"Link": '</gone>; rel="next"'}))
            sleeps = Sleeps()
            with self.assertRaises(ApiError) as ctx:
                check(server.url(), "/i", SCHEMA, sleep=sleeps)
            self.assertEqual((ctx.exception.status, sleeps), (404, []))


if __name__ == "__main__":
    unittest.main()
