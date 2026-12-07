import unittest

from confcheck import validate

SCHEMA = {
    "type": "object",
    "required": ["name", "port"],
    "properties": {
        "name": {"type": "string"},
        "port": {"type": "integer"},
        "debug": {"type": "boolean", "default": False},
        "hosts": {"type": "array", "items": {"type": "string"}},
    },
}


class ValidateTest(unittest.TestCase):
    def test_valid_with_default(self):
        normalized, errors = validate({"name": "api", "port": 80}, SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(normalized, {"name": "api", "port": 80, "debug": False})

    def test_collects_all_errors_sorted(self):
        _, errors = validate({"port": "80", "hosts": ["a", 2], "extra": 1}, SCHEMA)
        self.assertEqual(
            errors,
            [
                "$.extra: unknown key",
                "$.hosts[1]: expected string",
                "$.name: missing required key",
                "$.port: expected integer",
            ],
        )

    def test_bool_is_not_integer(self):
        _, errors = validate({"name": "api", "port": True}, SCHEMA)
        self.assertEqual(errors, ["$.port: expected integer"])

    def test_root_type(self):
        _, errors = validate([], SCHEMA)
        self.assertEqual(errors, ["$: expected object"])


if __name__ == "__main__":
    unittest.main()
