"""Network-level unit tests using a fake upstream, no DAW or third-party SDK."""
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import remote_mcp as m


class Bridge:
    VERSION = "test"
    TOOLS = [{"name": "unidaw_start", "inputSchema": {"type": "object"}},
             {"name": "unidaw_command", "inputSchema": {"type": "object"}}]

    def __init__(self):
        self.calls = []
        self.ready = True

    def unidaw_running(self):
        return self.ready

    def token(self):
        return "internal-token"

    def open_tree(self):
        return {"projectDir": "/project"}

    def call_tool(self, name, args):
        self.calls.append((name, args))
        return {"ok": True, "op": args["op"]}


class TokenTests(unittest.TestCase):
    def test_persistent_private_token_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "token"
            a = m.load_token(p)
            self.assertRegex(a, m.TOKEN_PATTERN)
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            self.assertEqual(a, m.load_token(p))
            p.chmod(0o644)
            with self.assertRaises(RuntimeError):
                m.load_token(p)
            p.chmod(0o600)
            p.write_text("invalid")
            with self.assertRaises(RuntimeError):
                m.load_token(p)

    def test_symlink_refused(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "actual"
            m.load_token(target)
            link = Path(d) / "link"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                m.load_token(link)

    def test_explicit_proxy_allowlists_and_custom_port(self):
        with patch.dict(os.environ, {"UNIDAW_MCP_PORT": "8401",
                                     "UNIDAW_MCP_ALLOWED_HOSTS": "mcp.example.com",
                                     "UNIDAW_MCP_ALLOWED_ORIGINS": "https://mcp.example.com"}):
            hosts, origins = m.configured_addresses()
            self.assertIn("localhost:8401", hosts)
            self.assertIn("127.0.0.1:7401", hosts)
            self.assertIn("mcp.example.com", hosts)
            self.assertIn("https://mcp.example.com", origins)
            self.assertNotIn("https://evil.example.com", origins)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.bridge = Bridge()
        self.token = "a" * 43
        self.service = m.MCPService(self.bridge)
        self.server = m.MCPHTTPServer(("127.0.0.1", 0), self.service, self.token,
                                      {"localhost:7401"}, {"http://localhost:7401"})
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def call(self, body=None, method="POST", path="/mcp", headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        h = {"Host": "localhost:7401", "Authorization": "Bearer " + self.token,
             "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        h.update(headers or {})
        try:
            conn.request(method, path, body=raw if raw is not None else
                         (json.dumps(body).encode() if body is not None else None), headers=h)
            response = conn.getresponse()
            data = response.read()
            return response.status, json.loads(data) if data else None, response.getheaders()
        finally:
            conn.close()

    def rpc(self, method, params=None, id=1):
        return {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}

    def test_initialize_versions(self):
        for version in (*m.VERSIONS, "unsupported"):
            status, value, headers = self.call(self.rpc("initialize", {"protocolVersion": version}))
            self.assertEqual(status, 200)
            self.assertEqual(value["result"]["protocolVersion"], version if version in m.VERSIONS else m.VERSIONS[-1])
            self.assertNotIn("mcp-session-id", {k.lower() for k, _ in headers})

    def test_list_call_and_notification(self):
        status, value, _ = self.call(self.rpc("tools/list"))
        self.assertEqual(status, 200)
        self.assertEqual(len(value["result"]["tools"]), 2)
        args = {"op": "ping"}
        body = self.rpc("tools/call", {"name": "unidaw_command", "arguments": args})
        status, value, _ = self.call(body)
        self.assertEqual(status, 200)
        self.assertFalse(value["result"]["isError"])
        self.assertEqual(self.bridge.calls, [("unidaw_command", args)])
        body.pop("id")
        self.assertEqual(self.call(body)[:2], (202, None))
        self.assertEqual(len(self.bridge.calls), 1)

    def test_no_access_without_token_and_bad_hosts(self):
        body = self.rpc("tools/list")
        for headers, status in [({"Authorization": ""}, 401),
                                ({"Authorization": "Bearer bad"}, 401),
                                ({"Host": "evil.invalid"}, 403),
                                ({"Origin": "https://evil.invalid"}, 403),
                                ({"MCP-Protocol-Version": "unknown"}, 400)]:
            self.assertEqual(self.call(body, headers=headers)[0], status)
        self.assertEqual(self.call(body, headers={"Origin": "http://localhost:7401"})[0], 200)

    def test_transport_status_and_invalid_input(self):
        self.assertEqual(self.call(method="GET")[0], 405)
        self.assertEqual(self.call(method="DELETE")[0], 405)
        self.assertEqual(self.call(method="GET", headers={"Authorization": ""})[0], 401)
        self.assertEqual(self.call(self.rpc("ping"), headers={"Accept": "text/plain"})[0], 406)
        self.assertEqual(self.call(self.rpc("ping"), headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.call(raw=b"{bad")[0], 400)
        self.assertEqual(self.call(raw=b"[]")[0], 400)
        self.assertEqual(self.call(self.rpc("ping"), headers={"Content-Length": str(m.MAX_BODY + 1)})[0], 413)
        self.assertEqual(self.call(self.rpc("unknown"))[1]["error"]["code"], -32601)

    def test_readiness_and_supervision(self):
        self.assertEqual(self.call(method="GET", path="/health")[0], 200)
        body = self.rpc("tools/call", {"name": "unidaw_start"})
        self.assertFalse(self.call(body)[1]["result"]["isError"])
        self.bridge.ready = False
        self.assertEqual(self.call(method="GET", path="/health")[0], 503)
        self.assertTrue(self.call(body)[1]["result"]["isError"])
        self.assertEqual(self.bridge.calls, [])

    def test_busy_and_bad_arguments_do_not_execute(self):
        body = self.rpc("tools/call", {"name": "unidaw_command", "arguments": {"op": "ping"}})
        self.service.lock.acquire()
        try:
            self.assertTrue(self.call(body)[1]["result"]["isError"])
        finally:
            self.service.lock.release()
        body["params"]["arguments"]["params"] = {"op": "render"}
        self.assertTrue(self.call(body)[1]["result"]["isError"])
        self.assertEqual(self.bridge.calls, [])


if __name__ == "__main__":
    unittest.main()
