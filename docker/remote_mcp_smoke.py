#!/usr/bin/env python3
"""Exercise remote MCP on the real Docker service and check token persistence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

from smoke_test import inside, require, say

PORT = os.environ.get("UNIDAW_MCP_PORT", "7401")
URL = "http://127.0.0.1:" + PORT + "/mcp"
TOKEN_FILE = "/home/unidaw/.config/unidaw/mcp-http-token"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify", action="store_true")
    p.add_argument("--artifacts", type=Path, default=Path("docker-test-results"))
    args = p.parse_args()
    token = inside("cat", TOKEN_FILE).strip()
    require(len(token) >= 43, "missing or weak HTTP token")
    require(inside("stat", "-c", "%a", TOKEN_FILE).strip() == "600", "token permissions not private")
    require(token != inside("cat", "/home/unidaw/.config/unidaw/api-token-7400").strip(),
            "HTTP and internal DAW tokens must differ")
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}

    def send(message=None, expected=200, method="POST", extra=None):
        req = urllib.request.Request(URL, data=json.dumps(message).encode() if message is not None else None,
                                     headers=dict(headers, **(extra or {})), method=method)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read()
        require(status == expected, f"MCP {method}: expected HTTP {expected}, got {status}")
        return json.loads(raw) if raw else None

    def rpc(method, params=None):
        return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}

    init = rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                              "clientInfo": {"name": "docker-smoke", "version": "1"}})
    send(init, expected=401, extra={"Authorization": ""})
    send(init, expected=401, extra={"Authorization": "Bearer wrong"})
    send(init, expected=403, extra={"Origin": "https://evil.invalid"})
    send(init, expected=403, extra={"Host": "evil.invalid"})
    require(send(init)["result"]["protocolVersion"] == "2025-11-25", "initialize failed")
    headers["MCP-Protocol-Version"] = "2025-11-25"
    send({"jsonrpc": "2.0", "method": "notifications/initialized"}, expected=202)
    tools = send(rpc("tools/list"))["result"]["tools"]
    require({t["name"] for t in tools} == {"unidaw_start", "unidaw_command"}, "unexpected tool list")
    send(method="GET", expected=405)
    send(method="DELETE", expected=405)
    send(rpc("ping"), expected=400, extra={"MCP-Protocol-Version": "invalid"})

    def command(op, **params):
        value = send(rpc("tools/call", {"name": "unidaw_command",
                     "arguments": {"op": op, "params": params}}))["result"]
        require(not value["isError"], f"MCP tool failed: {op}")
        return json.loads(value["content"][0]["text"])

    require(command("ping").get("ok") is True, "remote MCP cannot reach DAW")
    result = send(rpc("tools/call", {"name": "unidaw_start"}))["result"]
    require(not result["isError"], "remote MCP readiness tool failed")
    artifacts = args.artifacts
    manifest = json.loads((artifacts / "manifest.json").read_text())
    tree = command("treeState")
    require(tree.get("projectDir") == manifest["project"], "remote MCP sees wrong project")
    analysis = command("analyze", file=manifest["render"])
    require(analysis.get("ok") is True and isinstance(analysis.get("lufs"), (int, float)),
            "remote MCP cannot analyze rendered WAV")
    # Keep only a digest in memory / a private temporary file, never in uploaded artifacts.
    fingerprint = Path(".mcp-token-smoke.sha256")
    digest = hashlib.sha256(token.encode()).hexdigest()
    if args.verify:
        require(fingerprint.read_text() == digest, "HTTP MCP token changed across recreation")
        fingerprint.unlink()
    else:
        fingerprint.write_text(digest)
        fingerprint.chmod(0o600)
    say("Remote MCP: auth, origin/host checks, initialize, list, commands, actual WAV analysis"
        + (", persistent token after recreation" if args.verify else ""))


if __name__ == "__main__":
    main()
