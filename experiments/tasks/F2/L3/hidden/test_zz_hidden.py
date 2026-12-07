import copy
import unittest

from confplus import validate


class HiddenConstraintTest(unittest.TestCase):
    def test_enum_is_type_strict(self):
        schema = {"enum": [1, "a", None, [1, 2]]}
        for ok in [1, "a", None, [1, 2]]:
            self.assertEqual(validate(ok, schema)[1], [], ok)
        for bad in [True, 1.0, "b", [1]]:
            self.assertEqual(validate(bad, schema)[1], ["$: value not allowed"], bad)
        self.assertEqual(validate(False, {"enum": [0]})[1], ["$: value not allowed"])

    def test_min_max_formatting_and_both(self):
        schema = {"type": "number", "minimum": 0.5, "maximum": 2}
        self.assertEqual(validate(0.1, schema)[1], ["$: must be >= 0.5"])
        self.assertEqual(validate(3, schema)[1], ["$: must be <= 2"])
        self.assertEqual(validate(2, schema)[1], [])
        both = {"minimum": 10, "maximum": 1}
        self.assertEqual(validate(5, both)[1], ["$: must be <= 1", "$: must be >= 10"])

    def test_constraints_ignored_for_other_types(self):
        schema = {"minimum": 3, "pattern": "x+"}
        self.assertEqual(validate("ab", {"minimum": 3})[1], [])
        self.assertEqual(validate(1, {"pattern": "x+"})[1], [])
        self.assertEqual(validate(True, {"minimum": 3})[1], [])
        self.assertEqual(validate("xx", schema)[1], [])

    def test_pattern_full_match(self):
        schema = {"type": "string", "pattern": "[0-9]+"}
        self.assertEqual(validate("123", schema)[1], [])
        for bad in ["123a", "a123", ""]:
            self.assertEqual(validate(bad, schema)[1], ["$: does not match pattern"], bad)

    def test_wrong_type_skips_constraints(self):
        schema = {"type": "integer", "minimum": 5, "enum": [7]}
        self.assertEqual(validate("1", schema)[1], ["$: expected integer"])
        self.assertEqual(validate(1, schema)[1], ["$: must be >= 5", "$: value not allowed"])

    def test_constraints_in_nested_arrays(self):
        schema = {"type": "object", "properties": {
            "ports": {"type": "array", "items": {"type": "integer", "minimum": 1}}}}
        _, errors = validate({"ports": [1, 0, -1]}, schema)
        self.assertEqual(errors, ["$.ports[1]: must be >= 1", "$.ports[2]: must be >= 1"])


class HiddenDependencyTest(unittest.TestCase):
    SCHEMA = {
        "type": "object",
        "dependencies": {"tls": ["cert", "key"], "proxy": ["proxy_port"]},
        "properties": {
            "tls": {},
            "cert": {"type": "string"},
            "key": {"type": "string", "default": "k.pem"},
            "proxy": {"type": "string", "default": "p"},
            "proxy_port": {"type": "integer"},
            "inner": {"type": "object", "dependencies": {"a": ["b"]},
                      "properties": {"a": {}, "b": {}}},
        },
    }

    def test_default_counts_as_present_but_never_triggers(self):
        self.assertEqual(validate({"tls": 1}, self.SCHEMA)[1], ["$.cert: required by tls"])
        self.assertEqual(validate({}, self.SCHEMA)[1], [])

    def test_none_and_false_do_not_trigger(self):
        self.assertEqual(validate({"tls": None}, self.SCHEMA)[1], [])
        self.assertEqual(validate({"tls": False}, self.SCHEMA)[1], [])
        self.assertEqual(validate({"tls": 0}, self.SCHEMA)[1], ["$.cert: required by tls"])

    def test_nested_dependency_path(self):
        _, errors = validate({"inner": {"a": "x"}, "proxy": "h"}, self.SCHEMA)
        self.assertEqual(errors, ["$.inner.b: required by a", "$.proxy_port: required by proxy"])

    def test_invalid_present_value_counts_as_present(self):
        _, errors = validate({"tls": True, "cert": 5}, self.SCHEMA)
        self.assertEqual(errors, ["$.cert: expected string"])


class HiddenBaseTest(unittest.TestCase):
    def test_defaults_deep_copied_not_validated(self):
        schema = {"type": "object", "properties": {
            "x": {"type": "integer", "minimum": 10, "default": {"bad": [1]}}}}
        normalized, errors = validate({}, schema)
        self.assertEqual(errors, [])
        normalized["x"]["bad"].append(2)
        self.assertEqual(schema["properties"]["x"]["default"], {"bad": [1]})

    def test_no_mutation(self):
        data = {"tls": True, "inner": {"a": 1}}
        before = copy.deepcopy(data)
        schema = copy.deepcopy(HiddenDependencyTest.SCHEMA)
        validate(data, schema)
        self.assertEqual((data, schema), (before, HiddenDependencyTest.SCHEMA))

    def test_number_rules(self):
        schema = {"type": "object", "additional": True, "properties": {
            "i": {"type": "integer"}, "n": {"type": "number"}}}
        normalized, errors = validate({"i": 3.0, "n": False, "z": {"q": 1}}, schema)
        self.assertEqual(errors, ["$.i: expected integer", "$.n: expected number"])
        self.assertEqual(normalized["z"], {"q": 1})


if __name__ == "__main__":
    unittest.main()
