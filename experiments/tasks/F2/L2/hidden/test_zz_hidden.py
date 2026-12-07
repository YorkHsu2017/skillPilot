import copy
import unittest

from envconf import load

SCHEMA = {
    "type": "object",
    "properties": {
        "port": {"type": "integer"},
        "ports": {"type": "array", "items": {"type": "integer"}},
        "weights": {"type": "array", "items": {"type": "number"}},
        "flags": {"type": "array", "items": {"type": "boolean"}, "default": [True]},
        "raw": {},
        "labels": {"type": "object", "additional": True, "properties": {}},
        "db": {
            "type": "object",
            "required": ["url", "pool"],
            "properties": {
                "url": {"type": "string"},
                "pool": {"type": "integer", "default": 5},
                "replica": {"type": "object", "required": ["url"], "properties": {"url": {"type": "string"}}},
            },
        },
        "cache": {"type": "object", "default": {"ttl": 60}, "properties": {"ttl": {"type": "integer"}}},
    },
}


class HiddenConversionTest(unittest.TestCase):
    def test_integers(self):
        self.assertEqual(load({"APP__PORT": " -7 "}, SCHEMA)[0]["port"], -7)
        for bad in ["1.0", "1e3", "", "0x10", "1_000", "abc"]:
            self.assertEqual(load({"APP__PORT": bad}, SCHEMA)[1], ["$.port: expected integer"], bad)

    def test_numbers(self):
        config, errors = load({"APP__WEIGHTS": "1, 2.5,-3e2"}, SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(config["weights"], [1, 2.5, -300.0])
        self.assertIsInstance(config["weights"][0], int)
        _, errors = load({"APP__WEIGHTS": "nan,inf,x"}, SCHEMA)
        self.assertEqual(errors, ["$.weights[0]: expected number", "$.weights[1]: expected number",
                                  "$.weights[2]: expected number"])

    def test_array_items_and_empty(self):
        config, errors = load({"APP__PORTS": "1,x,3", "APP__FLAGS": "TRUE,no,0"}, SCHEMA)
        self.assertEqual(errors, ["$.ports[1]: expected integer"])
        self.assertEqual(config["flags"], [True, False, False])
        self.assertEqual(load({"APP__PORTS": ""}, SCHEMA)[0]["ports"], [])

    def test_untyped_and_case(self):
        config, errors = load({"APP__RAW": " keep  me ", "app__port": "1", "APP__Port": "2"}, SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(config["raw"], " keep  me ")
        self.assertEqual(config["port"], 2)


class HiddenStructureTest(unittest.TestCase):
    def test_unknown_paths(self):
        env = {"APP__PORT__X": "1", "APP__DB": "x", "APP__DB__COLOR": "red", "APP__NOPE__DEEP": "1"}
        _, errors = load(env, SCHEMA)
        self.assertEqual(
            errors,
            ["$.db.color: unknown key", "$.db.url: missing required key", "$.db: unknown key",
             "$.nope.deep: unknown key", "$.port.x: unknown key"],
        )

    def test_additional_keeps_raw(self):
        config, errors = load({"APP__LABELS__TEAM": "core", "APP__LABELS__TIER": "1"}, SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(config["labels"], {"team": "core", "tier": "1"})

    def test_nested_required_and_defaults(self):
        config, errors = load({"APP__DB__URL": "pg://"}, SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(config["db"], {"url": "pg://", "pool": 5})
        self.assertEqual(config["cache"], {"ttl": 60})
        self.assertEqual(config["flags"], [True])
        _, errors = load({"APP__DB__REPLICA__URL": "r://"}, SCHEMA)
        self.assertEqual(errors, ["$.db.url: missing required key"])

    def test_no_mutation_and_deep_copies(self):
        schema = copy.deepcopy(SCHEMA)
        env = {"APP__PORT": "1"}
        config, _ = load(env, schema)
        config["cache"]["ttl"] = 0
        config["flags"].append(False)
        self.assertEqual(schema, SCHEMA)
        self.assertEqual(env, {"APP__PORT": "1"})
        self.assertEqual(load({}, schema)[0]["cache"], {"ttl": 60})


if __name__ == "__main__":
    unittest.main()
