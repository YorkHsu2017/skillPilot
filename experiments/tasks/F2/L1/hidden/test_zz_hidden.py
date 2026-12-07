import copy
import unittest

from confcheck import validate

NESTED = {
    "type": "object",
    "properties": {
        "servers": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["host"],
                "properties": {
                    "host": {"type": "string"},
                    "port": {"type": "integer", "default": 80},
                    "weight": {"type": "number"},
                    "tags": {"type": "object", "additional": True},
                },
            },
        },
        "limits": {"type": "object", "default": {"rps": 10}, "properties": {"rps": {"type": "integer"}}},
        "anything": {},
    },
}


class HiddenValidateTest(unittest.TestCase):
    def test_nested_paths(self):
        data = {"servers": [{"host": "a"}, {"port": "x"}, {"host": "c", "weight": True, "x": 1}]}
        _, errors = validate(data, NESTED)
        self.assertEqual(
            errors,
            [
                "$.servers[1].host: missing required key",
                "$.servers[1].port: expected integer",
                "$.servers[2].weight: expected number",
                "$.servers[2].x: unknown key",
            ],
        )

    def test_sorted_as_plain_strings(self):
        data = {"servers": [{"host": "h"} for _ in range(11)]}
        data["servers"][2]["host"] = 1
        data["servers"][10]["host"] = 1
        _, errors = validate(data, NESTED)
        self.assertEqual(errors, ["$.servers[10].host: expected string", "$.servers[2].host: expected string"])

    def test_numbers(self):
        _, errors = validate({"servers": [{"host": "a", "port": 3.0, "weight": 2}]}, NESTED)
        self.assertEqual(errors, ["$.servers[0].port: expected integer"])
        _, errors = validate({"servers": [{"host": "a", "weight": 2.5}]}, NESTED)
        self.assertEqual(errors, [])

    def test_wrong_type_stops_descent(self):
        _, errors = validate({"servers": {"host": 1}}, NESTED)
        self.assertEqual(errors, ["$.servers: expected array"])

    def test_defaults_are_deep_copies_and_input_untouched(self):
        data = {"servers": [{"host": "a", "tags": {"k": [1]}}]}
        schema = copy.deepcopy(NESTED)
        before = copy.deepcopy(data)
        normalized, errors = validate(data, schema)
        self.assertEqual(errors, [])
        self.assertEqual(data, before)
        self.assertEqual(schema, NESTED)
        self.assertEqual(normalized["servers"][0], {"host": "a", "port": 80, "tags": {"k": [1]}})
        self.assertEqual(normalized["limits"], {"rps": 10})
        normalized["limits"]["rps"] = 99
        normalized["servers"][0]["tags"]["k"].append(2)
        self.assertEqual(NESTED["properties"]["limits"]["default"], {"rps": 10})
        self.assertEqual(data["servers"][0]["tags"]["k"], [1])

    def test_required_with_default_is_not_missing(self):
        schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer", "default": 1}}}
        self.assertEqual(validate({}, schema), ({"a": 1}, []))
        self.assertEqual(validate({"a": "x"}, schema)[1], ["$.a: expected integer"])

    def test_untyped_node_accepts_anything(self):
        normalized, errors = validate({"anything": [1, {"b": None}]}, NESTED)
        self.assertEqual(errors, [])
        self.assertEqual(normalized["anything"], [1, {"b": None}])

    def test_scalar_root(self):
        self.assertEqual(validate(5, {"type": "integer"}), (5, []))
        self.assertEqual(validate(False, {"type": "number"})[1], ["$: expected number"])


if __name__ == "__main__":
    unittest.main()
