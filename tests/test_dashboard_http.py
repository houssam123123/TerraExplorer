import http.client
import json
import threading
import unittest
from dashboard import Cache, make_handler, demo_records, ThreadingHTTPServer

class DashboardHTTPTests(unittest.TestCase):

    def test_loopback_read_only(self):
        cache = Cache(lambda: demo_records("test"), "demo", "test", True)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cache, 0))
        port = srv.server_address[1]
        srv.RequestHandlerClass = make_handler(cache, port)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            def request(method, path, headers=None):
                with_client = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    with_client.request(method, path, headers=headers or {})
                    r = with_client.getresponse()
                    return r.status, r.read()
                finally:
                    with_client.close()
            for path in ("/", "/app.js", "/styles.css", "/session-model.js"):
                self.assertEqual(request("GET", path)[0], 200)
            status, data = request("GET", "/api/history")
            self.assertEqual(status, 200)
            obj = json.loads(data)
            self.assertTrue(obj["simulated"])
            self.assertEqual(len(obj["records"]), 18)
            self.assertIsInstance(obj["read_at_ms"], int)
            self.assertEqual(obj["limit"], 50)
            self.assertEqual(request("GET", "/api/commands")[0], 404)
            self.assertEqual(request("GET", "/api/history?session=x")[0], 404)
            self.assertEqual(request("GET", "/api/history", {"Host": "evil.invalid"})[0], 403)
            self.assertEqual(request("GET", "/api/history", {"Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(request("POST", "/api/history")[0], 501)
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(2)

if __name__ == "__main__":unittest.main()
