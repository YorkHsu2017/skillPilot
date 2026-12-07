import unittest

from envconf import load

SCHEMA = {
    "type": "object",
    "required": ["name", "server"],
    "properties": {
        "name": {"type": "string"},
        "debug": {"type": "boolean", "default": False},
        "server": {
            "type": "object",
            "required": ["port"],
            "properties": {
                "port": {"type": "integer"},
                "hosts": {"type": "array", "items": {"type": "string"}},
            },
        },
        "ratio": {"type": "number"},
    },
}


class LoadTest(unittest.TestCase):
    def test_basic(self):
        env = {
            "APP__NAME": "api",
            "APP__SERVER__PORT": "8080",
            "APP__SERVER__HOSTS": "a.example, b.example",
            "APP__RATIO": "0.5",
            "HOME": "/root",
        }
        config, errors = load(env, SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(
            config,
            {
                "name": "api",
                "debug": False,
                "server": {"port": 8080, "hosts": ["a.example", "b.example"]},
                "ratio": 0.5,
            },
        )

    def test_booleans(self):
        env = {"APP__NAME": "x", "APP__SERVER__PORT": "1", "APP__DEBUG": "Yes"}
        self.assertTrue(load(env, SCHEMA)[0]["debug"])

    def test_errors_collected_and_sorted(self):
        env = {"APP__SERVER__PORT": "80a", "APP__COLOR": "red", "APP__DEBUG": "maybe"}
        _, errors = load(env, SCHEMA)
        self.assertEqual(
            errors,
            [
                "$.color: unknown key",
                "$.debug: expected boolean",
                "$.name: missing required key",
                "$.server.port: expected integer",
            ],
        )

    def test_custom_prefix(self):
        config, errors = load({"SVC__NAME": "a", "SVC__SERVER__PORT": "2", "APP__NAME": "b"}, SCHEMA, prefix="SVC")
        self.assertEqual((config["name"], errors), ("a", []))


if __name__ == "__main__":
    unittest.main()
