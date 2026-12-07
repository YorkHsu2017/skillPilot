import unittest

from apicheck import ApiError, check
from tests.mockserver import MockServer

SCHEMA = {
    "type": "object",
    "required": ["id", "price"],
    "properties": {
        "id": {"type": "string"},
        "price": {"type": "number"},
        "qty": {"type": "integer"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
}


class Sleeps(list):
    def __call__(self, seconds):
        self.append(seconds)


class CheckTest(unittest.TestCase):
    def test_validates_all_pages(self):
        with MockServer() as server:
            server.add("GET", "/api/products", (200, {"items": [{"id": "a", "price": 1.5}]},
                                                {"Link": '</api/products?page=2>; rel="next"'}))
            server.add("GET", "/api/products?page=2", (200, {"items": [
                {"id": "b", "price": "9", "qty": True, "tags": ["x", 1]},
                {"price": 2, "color": "red"},
            ]}))
            result = check(server.url("/api"), "/products", SCHEMA, sleep=Sleeps())
        self.assertEqual(result["checked"], 3)
        self.assertEqual(result["valid"], 1)
        self.assertEqual(
            result["invalid"],
            [
                {"index": 1, "id": "b", "errors": ["$.price: expected number", "$.qty: expected integer",
                                                   "$.tags[1]: expected string"]},
                {"index": 2, "id": None, "errors": ["$.color: unknown key", "$.id: missing required key"]},
            ],
        )

    def test_retry(self):
        with MockServer() as server:
            server.add("GET", "/p", (503, "busy"), (200, {"items": []}))
            sleeps = Sleeps()
            self.assertEqual(check(server.url(), "/p", SCHEMA, sleep=sleeps)["checked"], 0)
            self.assertEqual(sleeps, [0.5])

    def test_error_raises(self):
        with MockServer() as server:
            server.add("GET", "/p", (401, "auth"))
            with self.assertRaises(ApiError) as ctx:
                check(server.url(), "/p", SCHEMA, sleep=Sleeps())
            self.assertEqual((ctx.exception.status, ctx.exception.body), (401, "auth"))


if __name__ == "__main__":
    unittest.main()
