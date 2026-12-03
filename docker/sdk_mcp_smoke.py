#!/usr/bin/env python3
"""Independent client interoperability check using the official MCP Python SDK.

This script is CI-only: the runtime image has no third-party MCP dependencies.
It never prints credentials, tool schemas, or private project contents.
"""
import argparse
import asyncio
from datetime import timedelta
import json
from pathlib import Path
import ssl

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from smoke_test import inside, require, say


async def probe(url, ca):
    token = inside("cat", "/home/unidaw/.config/unidaw/mcp-http-token").strip()
    require(bool(token), "missing MCP token")
    context = ssl.create_default_context(cafile=ca) if ca else True
    async with httpx.AsyncClient(
        headers={"Authorization": "Bearer " + token},
        timeout=httpx.Timeout(30.0, read=120.0),
        verify=context, trust_env=False, follow_redirects=False,
    ) as http_client:
        # A proxy must preserve the authentication boundary and expose only MCP.
        no_auth = await http_client.post(url, headers={"Authorization": ""},
                                         json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        require(no_auth.status_code == 401, "HTTP client without token was not rejected")
        if ca:
            other = await http_client.get(url.rsplit("/", 1)[0] + "/")
            require(other.status_code == 404, "TLS proxy exposed a non-MCP path")

        async with streamable_http_client(url, http_client=http_client,
                                          terminate_on_close=False) as (read, write, session_id):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as session:
                init = await session.initialize()
                require(init.serverInfo.name == "unidaw", "unexpected MCP identity")
                require(init.protocolVersion in ("2025-03-26", "2025-06-18", "2025-11-25"), "unexpected MCP revision")
                require(session_id() is None, "expected stateless transport")
                listed = await session.list_tools()
                require({t.name for t in listed.tools} == {"unidaw_start", "unidaw_command"},
                        "official SDK could not discover original tools")
                reply = await session.call_tool("unidaw_command", arguments={"op": "ping"})
                require(not reply.isError and json.loads(reply.content[0].text).get("ok") is True,
                        "official SDK could not call the daemon")
                manifest = json.loads(Path("docker-test-results/manifest.json").read_text())
                reply = await session.call_tool("unidaw_command",
                    arguments={"op": "analyze", "params": {"file": manifest["render"]}})
                require(not reply.isError, "official SDK could not analyze exported WAV")
                analysis = json.loads(reply.content[0].text)
                require(analysis.get("ok") is True and isinstance(analysis.get("lufs"), (int, float)),
                        "invalid audio analysis from SDK")
    say("Official MCP SDK interoperability over " + ("verified TLS" if ca else "local HTTP"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:7401/mcp")
    parser.add_argument("--ca", help="Trust only a supplied test CA in addition to default system handling")
    args = parser.parse_args()
    asyncio.run(probe(args.url, args.ca))
