#!/usr/bin/env bash
# A private, persistent instance in a Codespace.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
repo="$PWD"
export COMPOSE_PROJECT_NAME=unidaw-codespace
export COMPOSE_FILE="$repo/compose.yaml:$repo/.devcontainer/compose.codespaces.yaml"
export UNIDAW_CODESPACE_DATA_DIR="${UNIDAW_CODESPACE_DATA_DIR:-$(dirname "$repo")/.unidaw-data}"
export UNIDAW_PACKAGING_REVISION="$(git rev-parse HEAD)"
local_image="unidaw-codespaces:sha-$UNIDAW_PACKAGING_REVISION"
published_image="ghcr.io/stefankrecher/unidaw:sha-$UNIDAW_PACKAGING_REVISION"
export UNIDAW_IMAGE="${UNIDAW_CODESPACE_IMAGE:-$published_image}"
prepare_storage() {
    if [[ -L "$UNIDAW_CODESPACE_DATA_DIR" ]]; then
        echo 'Refusing symlinked storage directory' >&2; exit 1
    fi
    sudo install -d -m 0700 -o "$(id -u)" -g "$(id -g)" "$UNIDAW_CODESPACE_DATA_DIR"
    local part
    for part in projects config data; do
        if [[ -L "$UNIDAW_CODESPACE_DATA_DIR/$part" ]]; then
            echo 'Refusing symlinked data subdirectory' >&2; exit 1
        fi
        sudo install -d -m 0700 -o 10001 -g 10001 "$UNIDAW_CODESPACE_DATA_DIR/$part"
    done
}
wait_docker() {
    local n
    for n in $(seq 1 60); do
        if docker info >/dev/null 2>&1; then return; fi
        sleep 1
    done
    echo 'Docker-in-Docker is not ready; inspect Codespace creation logs.' >&2
    exit 1
}
start() {
    wait_docker
    prepare_storage
    # A locally edited working tree must not claim to be the tested registry image.
    if [[ -z "${UNIDAW_CODESPACE_IMAGE:-}" ]] && ! git diff --quiet HEAD --; then
        export UNIDAW_IMAGE="$local_image"
        export UNIDAW_PACKAGING_REVISION=unknown
        docker compose build
    elif docker image inspect "$UNIDAW_IMAGE" >/dev/null 2>&1; then
        echo 'Using the existing matching image.'
    elif docker pull "$UNIDAW_IMAGE"; then
        echo 'Using the tested image from the registry.'
    elif [[ -n "${UNIDAW_CODESPACE_IMAGE:-}" ]]; then
        echo 'Explicitly selected image unavailable; refusing fallback.' >&2; exit 1
    else
        echo 'Registry image unavailable; building the checked-out source.'
        export UNIDAW_IMAGE="$local_image"
        docker compose build
    fi
    docker compose up -d --no-build --pull never --wait --wait-timeout 180
    docker compose ps
    printf '\nUniDAW runs in this Codespace, with BOTH ports bound to loopback.\n'
    printf 'On your own computer: gh codespace ports forward 7400:7400 7401:7401 -c %s\n' "${CODESPACE_NAME:-<codespace-name>}"
    printf 'Open http://localhost:7400/ and use MCP at http://localhost:7401/mcp.\n'
    printf 'Do not make either Codespaces port public or organization-visible.\n'
}
case "${1:-start}" in
    start) start ;;
    stop) docker compose stop ;;
    down) docker compose down ;;
    status) docker compose ps ;;
    logs) docker compose logs --tail 100 -f ;;
    token) docker compose exec -T unidaw cat /home/unidaw/.config/unidaw/mcp-http-token ;;
    models) docker compose exec -T unidaw /opt/unidaw/squashfs-root/AppRun fetch-models; docker compose restart unidaw ;;
    *) echo "Usage: bash .devcontainer/unidaw.sh {start|stop|down|status|logs|token|models}" >&2; exit 2 ;;
esac
