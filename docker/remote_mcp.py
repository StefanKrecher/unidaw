#!/usr/bin/env python3
"""Single-user, stateless MCP Streamable HTTP adapter for upstream UniDAW.

Implements the JSON-response transport of MCP 2025-03-26/06-18/11-25.
No new audio commands, OAuth server, SSE streams, or multi-user isolation.
The official stdio adapter remains unchanged; this adapter reuses its tools
and command implementation. The container supervisor owns the daemon.
"""
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading

VERSIONS = ("2025-03-26", "2025-06-18", "2025-11-25")
INTERNAL_PORT = 7401
MAX_BODY = 1024 * 1024
TOKEN_PATH = Path.home() / ".config/unidaw/mcp-http-token"
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43,128}")


def load_token(path=TOKEN_PATH):
    """Create once, mode 0600; refuse unsafe or malformed existing files."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(secrets.token_urlsafe(32) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="ascii") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise RuntimeError("MCP token file must be a regular private file (0600)")
        if info.st_uid != os.getuid() or info.st_size > 129:
            raise RuntimeError("MCP token file has unsafe ownership or size")
        token = stream.read(130).strip()
    if not TOKEN_PATTERN.fullmatch(token):
        raise RuntimeError("MCP token file is invalid; see DOCKER.md for rotation")
    return token


def configured_addresses():
    port = int(os.environ.get("UNIDAW_MCP_PORT", "7401"))
    if not 1 <= port <= 65535:
        raise ValueError("Invalid MCP published port")
    hosts = {"localhost:" + str(p) for p in (port, INTERNAL_PORT)}
    hosts.update("127.0.0.1:" + str(p) for p in (port, INTERNAL_PORT))
    origins = {"http://" + host for host in hosts}
    hosts.update(x.strip().lower() for x in os.environ.get(
        "UNIDAW_MCP_ALLOWED_HOSTS", "").split(",") if x.strip())
    origins.update(x.strip() for x in os.environ.get(
        "UNIDAW_MCP_ALLOWED_ORIGINS", "").split(",") if x.strip())
    return hosts, origins


def rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def rpc_result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def tool_result(value, error=False):
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
            "isError": error}


class MCPService:
    def __init__(self, bridge):
        self.bridge = bridge
        self.lock = threading.Lock()
        self.tools = [dict(t) for t in bridge.TOOLS]
        for tool in self.tools:
            if tool["name"] == "unidaw_start":
                tool["description"] = (
                    "Check the supervised UniDAW daemon and return the currently open project. "
                    "The Docker supervisor starts the daemon; this tool never starts a second copy."
                )

    def healthy(self):
        try:
            return self.bridge.unidaw_running() and bool(self.bridge.token())
        except Exception:
            return False

    def execute(self, name, args):
        if name not in {t["name"] for t in self.tools}:
            return tool_result({"ok": False, "error": "unknown tool"}, True)
        if name == "unidaw_start" and args:
            return tool_result({"ok": False, "error": "unidaw_start takes no arguments"}, True)
        if name == "unidaw_command":
            if (not isinstance(args.get("op"), str) or not args["op"].strip()
                    or not isinstance(args.get("params", {}), dict)
                    or "op" in args.get("params", {})
                    or set(args) - {"op", "params"}):
                return tool_result({"ok": False, "error": "invalid command arguments"}, True)
        # One shared DAW, not one project per HTTP session. Reject competing
        # HTTP calls rather than racing mutations. Local UI/stdio remain trusted.
        if not self.lock.acquire(blocking=False):
            return tool_result({"ok": False, "error": "DAW busy; retry after current call"}, True)
        try:
            if not self.healthy():
                return tool_result({"ok": False, "error": "supervised UniDAW is not ready"}, True)
            if name == "unidaw_start":
                value = {"ok": True, "tree": self.bridge.open_tree(), "note": "supervised daemon running"}
            else:
                value = self.bridge.call_tool(name, args)
            return tool_result(value, isinstance(value, dict) and value.get("ok") is False)
        except Exception:
            # Do not expose transport exceptions, credentials or tracebacks.
            return tool_result({"ok": False, "error": "UniDAW command failed; inspect local diagnostics"}, True)
        finally:
            self.lock.release()

    def dispatch(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return 400, rpc_error(None, -32600, "Invalid Request")
        method = message.get("method")
        request_id = message.get("id")
        if "id" not in message and isinstance(method, str):
            # Notifications do not produce responses or execute tool calls.
            return 202, None
        if not isinstance(method, str) or not isinstance(request_id, (str, int)) or isinstance(request_id, bool):
            return 400, rpc_error(None, -32600, "Invalid Request")
        params = message.get("params", {})
        if not isinstance(params, dict):
            return 200, rpc_error(request_id, -32602, "Invalid params")
        if method == "initialize":
            version = params.get("protocolVersion")
            if not isinstance(version, str):
                return 200, rpc_error(request_id, -32602, "Missing protocolVersion")
            return 200, rpc_result(request_id, {
                "protocolVersion": version if version in VERSIONS else VERSIONS[-1],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "unidaw", "version": self.bridge.VERSION},
                "instructions": "Single trusted user. This controls the same project as the local UniDAW UI."
            })
        if method == "ping":
            return 200, rpc_result(request_id, {})
        if method == "tools/list":
            return 200, rpc_result(request_id, {"tools": self.tools})
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if not isinstance(name, str) or not isinstance(args, dict):
                return 200, rpc_error(request_id, -32602, "Invalid tool params")
            return 200, rpc_result(request_id, self.execute(name, args))
        return 200, rpc_error(request_id, -32601, "Method not found")


class MCPHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, address, service, token, hosts, origins):
        self.service = service
        self.token = token.encode("ascii")
        self.hosts = {host.lower() for host in hosts}
        self.origins = set(origins)
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(address, Handler)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(15)
        return sock, addr

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        # A malformed or disconnected client must not dump arbitrary content.
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = "UniDAW-MCP"
    sys_version = ""

    def log_message(self, fmt, *args):
        # No request URLs, headers, token, or tool arguments in logs.
        pass

    def respond(self, status, value=None, headers=None):
        data = b"" if value is None else json.dumps(
            value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        if data:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        for key, val in (headers or {}).items():
            self.send_header(key, val)
        self.end_headers()
        if data:
            self.wfile.write(data)
        self.close_connection = True

    def fail(self, status, text, headers=None):
        self.respond(status, rpc_error(None, -32000, text), headers)

    def validate_address(self):
        host = self.headers.get_all("Host") or []
        origin = self.headers.get_all("Origin") or []
        if len(host) != 1 or host[0].lower() not in self.server.hosts:
            self.fail(403, "Forbidden Host")
            return False
        if len(origin) > 1 or (origin and origin[0] not in self.server.origins):
            self.fail(403, "Forbidden Origin")
            return False
        return True

    def authenticate(self):
        values = self.headers.get_all("Authorization") or []
        # Compare bytes in constant time; no credential in error responses.
        supplied = values[0].encode("latin-1") if len(values) == 1 else b""
        if not hmac.compare_digest(supplied, b"Bearer " + self.server.token):
            self.fail(401, "Bearer token required", {"WWW-Authenticate": 'Bearer realm="unidaw-mcp"'})
            return False
        return True

    def validate_mcp(self):
        if not self.validate_address():
            return False
        if self.path != "/mcp":
            self.fail(404, "Not found")
            return False
        if not self.authenticate():
            return False
        versions = self.headers.get_all("MCP-Protocol-Version") or []
        if len(versions) > 1 or (versions and versions[0] not in VERSIONS):
            self.fail(400, "Unsupported MCP protocol version")
            return False
        return True

    def do_GET(self):
        if self.path == "/health":
            if self.validate_address():
                ok = self.server.service.healthy()
                self.respond(200 if ok else 503, {"ok": ok})
            return
        if self.validate_mcp():
            self.fail(405, "This JSON-only endpoint does not offer a GET SSE stream", {"Allow": "POST"})

    def do_DELETE(self):
        if self.validate_mcp():
            self.fail(405, "Stateless endpoint has no session to delete", {"Allow": "POST"})

    def do_OPTIONS(self):
        if self.validate_address():
            self.fail(405, "Browser CORS is not enabled", {"Allow": "POST"})

    def do_POST(self):
        if not self.validate_mcp():
            return
        accept = {v.split(";", 1)[0].strip().lower()
                  for v in self.headers.get("Accept", "").split(",")}
        if not {"application/json", "text/event-stream"} <= accept:
            self.fail(406, "Accept must include application/json and text/event-stream")
            return
        if self.headers.get_content_type() != "application/json":
            self.fail(415, "Content-Type must be application/json")
            return
        if self.headers.get("Transfer-Encoding") is not None or self.headers.get("Content-Encoding") not in (None, "identity"):
            self.fail(400, "Unsupported request encoding")
            return
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0]) > 10:
            self.fail(400, "A valid Content-Length is required")
            return
        length = int(lengths[0])
        if length > MAX_BODY:
            self.fail(413, "Request too large")
            return
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("short body")
            def reject_constant(value):
                raise ValueError("nonfinite JSON number")
            message = json.loads(raw.decode("utf-8"), parse_constant=reject_constant)
        except (OSError, UnicodeError, ValueError, RecursionError):
            self.respond(400, rpc_error(None, -32700, "Parse error"))
            return
        status, response = self.server.service.dispatch(message)
        self.respond(status, response)


def main():
    import unidaw_mcp as bridge
    hosts, origins = configured_addresses()
    token = load_token()
    with MCPHTTPServer(("0.0.0.0", INTERNAL_PORT), MCPService(bridge), token, hosts, origins) as server:
        print("UniDAW MCP Streamable HTTP ready on container port 7401 (Bearer auth required)", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
