#!/usr/bin/env bash
set -Eeuo pipefail

# This process supervises all three children. An unexpected exit of any child
# stops the container rather than leaving a half-working HTTP endpoint.
daemon_pid=''
relay_pid=''
mcp_pid=''
cleanup() {
    local pid
    for pid in "$mcp_pid" "$relay_pid" "$daemon_pid"; do
        if [[ -n "$pid" ]]; then kill -TERM "$pid" 2>/dev/null || true; fi
    done
    for pid in "$mcp_pid" "$relay_pid" "$daemon_pid"; do
        if [[ -n "$pid" ]]; then wait "$pid" 2>/dev/null || true; fi
    done
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

# The upstream server stays loopback-only, with its original Host/Origin/token
# checks. The host publishes the relay only at 127.0.0.1:7400 (see compose).
/opt/unidaw/squashfs-root/AppRun unidaw --port 7400 --no-audio \
    --log "$HOME/.config/unidaw/events.jsonl" \
    --session "$HOME/.config/unidaw/session.json" &
daemon_pid=$!
socat TCP-LISTEN:17400,bind=0.0.0.0,reuseaddr,fork TCP:127.0.0.1:7400 &
relay_pid=$!
python3 /opt/unidaw/remote_mcp.py &
mcp_pid=$!

# Preserve nonzero exit status; even an unsolicited clean exit is unexpected.
set +e
wait -n "$daemon_pid" "$relay_pid" "$mcp_pid"
status=$?
set -e
printf 'UniDAW daemon, TCP relay or HTTP MCP service exited (status %s)\n' "$status" >&2
if [[ "$status" -eq 0 ]]; then exit 1; fi
exit "$status"
