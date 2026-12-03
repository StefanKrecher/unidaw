#!/usr/bin/env bash
# A private, persistent instance in a Codespace.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
repo="$PWD"
export COMPOSE_PROJECT_NAME=unidaw-codespace
export COMPOSE_FILE="$repo/compose.yaml:$repo/.devcontainer/compose.codespaces.yaml"
export UNIDAW_CODESPACE_DATA_DIR="${UNIDAW_CODESPACE_DATA_DIR:-$(dirname "$repo")/.unidaw-data}"
export UNIDAW_PACKAGING_REVISION="$(git rev-parse HEAD)"
# Codespaces can normalize workspace ownership to the interactive user.
# Match that identity instead of assuming that UID 10001 will survive.
# Overrides exist for the disposable CI migration test only.
export UNIDAW_CODESPACE_UID="${UNIDAW_CODESPACE_UID:-$(id -u)}"
export UNIDAW_CODESPACE_GID="${UNIDAW_CODESPACE_GID:-$(id -g)}"
for n in "$UNIDAW_CODESPACE_UID" "$UNIDAW_CODESPACE_GID"; do
    if [[ ! "$n" =~ ^[1-9][0-9]{0,8}$ ]]; then
        echo 'A non-root numeric Codespaces UID/GID is required.' >&2; exit 1
    fi
done
local_image="unidaw-codespaces:uid-$UNIDAW_CODESPACE_UID-gid-$UNIDAW_CODESPACE_GID-sha-$UNIDAW_PACKAGING_REVISION"
published_image="ghcr.io/stefankrecher/unidaw:codespaces-sha-$UNIDAW_PACKAGING_REVISION"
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
        sudo install -d -m 0700 -o "$UNIDAW_CODESPACE_UID" -g "$UNIDAW_CODESPACE_GID" "$UNIDAW_CODESPACE_DATA_DIR/$part"
        # Migrate old persisted data without following symlinks or changing file modes.
        sudo find "$UNIDAW_CODESPACE_DATA_DIR/$part" -xdev \
            \( ! -uid "$UNIDAW_CODESPACE_UID" -o ! -gid "$UNIDAW_CODESPACE_GID" \) \
            -exec chown -h "$UNIDAW_CODESPACE_UID:$UNIDAW_CODESPACE_GID" -- {} +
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
    # Stop any old daemon before migrating its persistent files.
    docker compose stop unidaw
    prepare_storage
    # A locally edited working tree must not claim to be the tested registry image.
    if [[ -z "${UNIDAW_CODESPACE_IMAGE:-}" ]] && ! git diff --quiet HEAD --; then
        export UNIDAW_IMAGE="$local_image"
        export UNIDAW_PACKAGING_REVISION=unknown
        docker compose build
    elif [[ -z "${UNIDAW_CODESPACE_IMAGE:-}" ]] && [[ "$UNIDAW_CODESPACE_UID:$UNIDAW_CODESPACE_GID" != 1000:1000 ]]; then
        # The published Codespaces variant is tested with 1000:1000.
        export UNIDAW_IMAGE="$local_image"
        if ! docker image inspect "$UNIDAW_IMAGE" >/dev/null 2>&1; then docker compose build; fi
    elif docker image inspect "$UNIDAW_IMAGE" >/dev/null 2>&1; then
        echo 'Using the existing matching image.'
    elif docker pull "$UNIDAW_IMAGE"; then
        echo 'Using the tested image from the registry.'
    elif [[ -n "${UNIDAW_CODESPACE_IMAGE:-}" ]]; then
        echo 'Explicitly selected image unavailable; refusing fallback.' >&2; exit 1
    else
        echo 'Registry image unavailable; building the checked-out source.'
        export UNIDAW_IMAGE="$local_image"
        if ! docker image inspect "$UNIDAW_IMAGE" >/dev/null 2>&1; then docker compose build; fi
    fi
    # Reject an image whose configured identity is inconsistent with the mounts.
    actual="$(docker run --rm --entrypoint id "$UNIDAW_IMAGE" -u)"
    group="$(docker run --rm --entrypoint id "$UNIDAW_IMAGE" -g)"
    if [[ "$actual:$group" != "$UNIDAW_CODESPACE_UID:$UNIDAW_CODESPACE_GID" ]]; then
        echo 'Image UID/GID does not match the persistent workspace.' >&2; exit 1
    fi
    docker compose up -d --no-build --pull never --wait --wait-timeout 180
    docker compose ps
    # Verify both endpoints, not just container creation. Do not print secrets.
    curl -fsS --max-time 5 http://127.0.0.1:7400/health >/dev/null
    curl -fsS --max-time 5 http://127.0.0.1:7401/health >/dev/null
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
