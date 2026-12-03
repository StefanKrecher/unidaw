#!/usr/bin/env bash
# Real Docker regression: emulate ownership normalization in Codespaces,
# migrate legacy UID 10001 data and verify the dedicated UID 1000 image.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
repo="$PWD"
export UNIDAW_CODESPACE_DATA_DIR="$(mktemp -d "$RUNNER_TEMP/unidaw-codespaces.XXXXXX")"
export UNIDAW_CODESPACE_UID=10001 UNIDAW_CODESPACE_GID=10001
export UNIDAW_CODESPACE_IMAGE=unidaw-docker:0.1.0
export UNIDAW_IMAGE="$UNIDAW_CODESPACE_IMAGE"
export COMPOSE_PROJECT_NAME=unidaw-codespace
export COMPOSE_FILE="$repo/compose.yaml:$repo/.devcontainer/compose.codespaces.yaml"
artifacts=docker-test-results/codespaces
cleanup() {
    docker compose logs --no-color > docker-test-results/codespaces-compose.log 2>&1 || true
    docker compose down --remove-orphans || true
    sudo rm -rf -- "$UNIDAW_CODESPACE_DATA_DIR"
}
trap cleanup EXIT
bash .devcontainer/unidaw.sh start
docker compose port unidaw 17400 | grep -Fx '127.0.0.1:7400'
docker compose port unidaw 7401 | grep -Fx '127.0.0.1:7401'
cid="$(docker compose ps -q unidaw)"
docker inspect "$cid" --format '{{json .Mounts}}' | python3 -c '
import json, os, sys
mounts = {m["Destination"]: m for m in json.load(sys.stdin)}
for name, dest in [("projects","/home/unidaw/projects"),("config","/home/unidaw/.config/unidaw"),("data","/home/unidaw/.local/share/unidaw")]:
    m=mounts[dest]
    assert m["Type"]=="bind" and m["Source"]==os.path.join(os.environ["UNIDAW_CODESPACE_DATA_DIR"],name), m
'
python3 docker/smoke_test.py --artifacts "$artifacts"
python3 docker/remote_mcp_smoke.py --artifacts "$artifacts"
before="$(docker compose exec -T unidaw sha256sum /home/unidaw/.config/unidaw/mcp-http-token)"
# Reproduce the reported failure exactly: regular private token, ownership
# changed from 10001 to Codespaces UID 1000 while the old daemon runs.
sudo chown -h 1000 "$UNIDAW_CODESPACE_DATA_DIR/config/api-token-7400"
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7401/health)" = 503
if docker compose exec -T unidaw test -r /home/unidaw/.config/unidaw/api-token-7400; then
    echo 'Failed to reproduce ownership regression' >&2; exit 1
fi
echo 'PASS: reproduced original UID 1000 / UID 10001 token-read failure'
bash .devcontainer/unidaw.sh down

# Build and test the separately published Codespaces image. It has a real
# passwd entry with the workspace user's UID and remains non-root.
export UNIDAW_CODESPACE_UID=1000 UNIDAW_CODESPACE_GID=1000
export UNIDAW_EXPECTED_UID=1000
export UNIDAW_CODESPACE_IMAGE=unidaw-docker:codespaces-0.1.0
export UNIDAW_IMAGE="$UNIDAW_CODESPACE_IMAGE"
docker compose build
bash .devcontainer/unidaw.sh start
test "$(docker compose exec -T unidaw id -u)" = 1000
test "$(docker compose exec -T unidaw id -g)" = 1000
python3 docker/smoke_test.py --verify --artifacts "$artifacts"
python3 docker/remote_mcp_smoke.py --verify --artifacts "$artifacts"
after="$(docker compose exec -T unidaw sha256sum /home/unidaw/.config/unidaw/mcp-http-token)"
test "$before" = "$after"

# Simulate Codespaces normalizing ownership after startup. Matching UID/GID
# means that this no longer causes permission errors, even with mode 0600.
sudo chown -hR 1000:1000 "$UNIDAW_CODESPACE_DATA_DIR"/{projects,config,data}
curl -fsS http://127.0.0.1:7401/health
python3 docker/smoke_test.py --artifacts "$artifacts"
python3 docker/remote_mcp_smoke.py --artifacts "$artifacts"
bash .devcontainer/unidaw.sh down
bash .devcontainer/unidaw.sh start
python3 docker/smoke_test.py --verify --artifacts "$artifacts"
python3 docker/remote_mcp_smoke.py --verify --artifacts "$artifacts"
test "$(docker compose exec -T unidaw stat -c '%u:%g:%a' /home/unidaw/.config/unidaw/api-token-7400)" = 1000:1000:600
test "$(docker compose exec -T unidaw stat -c '%u:%g:%a' /home/unidaw/.config/unidaw/mcp-http-token)" = 1000:1000:600
echo 'PASS: Codespaces ownership migration, UID normalization, private tokens, project and WAV persistence'
