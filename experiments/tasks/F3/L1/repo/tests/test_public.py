import json
import unittest

from pager import ApiError, Client
from tests.mockserver import MockServer


class Sleeps(list):
    def __call__(self, seconds):
        self.append(seconds)


class RequestTest(unittest.TestCase):
    def test_get_json(self):
        with MockServer() as server:
            server.add("GET", "/api/items/1", (200, {"id": 1}))
            client = Client(server.url("/api"), sleep=Sleeps())
            self.assertEqual(client.request("GET", "/items/1"), (200, {"id": 1}))
            self.assertEqual(server.requests[0]["headers"]["Accept"], "application/json")

    def test_post_body(self):
        with MockServer() as server:
            server.add("POST", "/items", (201, {"ok": True}))
            status, data = Client(server.url(), sleep=Sleeps()).request("POST", "/items", {"name": "a"})
            self.assertEqual((status, data), (201, {"ok": True}))
            sent = server.requests[0]
            self.assertEqual(json.loads(sent["body"]), {"name": "a"})
            self.assertEqual(sent["headers"]["Content-Type"], "application/json")

    def test_retry_then_success(self):
        with MockServer() as server:
            server.add("GET", "/x", (503, "busy"), (200, {"ok": 1}))
            sleeps = Sleeps()
            self.assertEqual(Client(server.url(), sleep=sleeps).request("GET", "/x"), (200, {"ok": 1}))
            self.assertEqual(sleeps, [0.5])

    def test_client_error_raises(self):
        with MockServer() as server:
            server.add("GET", "/x", (404, "nope"))
            with self.assertRaises(ApiError) as ctx:
                Client(server.url(), sleep=Sleeps()).request("GET", "/x")
            self.assertEqual((ctx.exception.status, ctx.exception.body), (404, "nope"))


class GetAllTest(unittest.TestCase):
    def test_follows_link_header(self):
        with MockServer() as server:
            server.add("GET", "/items", (200, {"items": [1, 2]}, {"Link": '</items?page=2>; rel="next"'}))
            server.add("GET", "/items?page=2", (200, {"items": [3]}))
            self.assertEqual(Client(server.url(), sleep=Sleeps()).get_all("/items"), [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
