import unittest

from confplus import validate

SCHEMA = {
    "type": "object",
    "required": ["name"],
    "dependencies": {"tls": ["cert", "key"]},
    "properties": {
        "name": {"type": "string", "pattern": "[a-z][a-z0-9-]*"},
        "port": {"type": "integer", "minimum": 1, "maximum": 65535},
        "mode": {"type": "string", "enum": ["dev", "prod"], "default": "dev"},
        "tls": {"type": "boolean"},
        "cert": {"type": "string"},
        "key": {"type": "string"},
    },
}


class ValidateTest(unittest.TestCase):
    def test_valid(self):
        normalized, errors = validate({"name": "api-1", "port": 443}, SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(normalized, {"name": "api-1", "port": 443, "mode": "dev"})

    def test_constraints(self):
        _, errors = validate({"name": "Api", "port": 0, "mode": "test"}, SCHEMA)
        self.assertEqual(
            errors,
            ["$.mode: value not allowed", "$.name: does not match pattern", "$.port: must be >= 1"],
        )

    def test_dependencies(self):
        _, errors = validate({"name": "a", "tls": True, "cert": "c.pem"}, SCHEMA)
        self.assertEqual(errors, ["$.key: required by tls"])
        _, errors = validate({"name": "a", "tls": False}, SCHEMA)
        self.assertEqual(errors, [])

    def test_base_rules_still_apply(self):
        _, errors = validate({"port": True, "extra": 1}, SCHEMA)
        self.assertEqual(
            errors,
            ["$.extra: unknown key", "$.name: missing required key", "$.port: expected integer"],
        )


if __name__ == "__main__":
    unittest.main()
