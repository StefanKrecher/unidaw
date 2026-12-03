#!/usr/bin/env bash
# Exercise the Codespaces startup and persistent bind mount layout on a
# normal Linux Actions runner. Does not allocate a real Codespace.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
repo="$PWD"
export UNIDAW_CODESPACE_DATA_DIR="$(mktemp -d "$RUNNER_TEMP/unidaw-codespaces.XXXXXX")"
export UNIDAW_CODESPACE_IMAGE=unidaw-docker:0.1.0
export UNIDAW_IMAGE="$UNIDAW_CODESPACE_IMAGE"
export COMPOSE_PROJECT_NAME=unidaw-codespace
export COMPOSE_FILE="$repo/compose.yaml:$repo/.devcontainer/compose.codespaces.yaml"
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
python3 docker/smoke_test.py --artifacts docker-test-results/codespaces
before="$(docker compose exec -T unidaw sha256sum /home/unidaw/.config/unidaw/mcp-http-token)"
bash .devcontainer/unidaw.sh down
bash .devcontainer/unidaw.sh start
python3 docker/smoke_test.py --verify --artifacts docker-test-results/codespaces
after="$(docker compose exec -T unidaw sha256sum /home/unidaw/.config/unidaw/mcp-http-token)"
test "$before" = "$after"
echo 'PASS: Codespaces bootstrap, private ports, persistent workspace storage and token'
