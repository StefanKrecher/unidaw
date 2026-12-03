# UniDAW Docker (unofficial, experimental)

This addition packages the **unmodified upstream UniDAW v0.1.0 release**
(AGPL-3.0-only) for a single trusted user. Its integrated browser UI and HTTP API
run in one Linux/amd64 container. The matching MCP stdio bridge is included,
and an authenticated MCP Streamable HTTP endpoint starts automatically.
This is not an upstream-supported deployment. See upstream `CONTRIBUTING.md`.

## Status and scope

The configuration is designed from the v0.1.0 source and the upstream AppImage
smoke tests. Do not claim that Docker builds, browser playback, or professional
mixing have been validated until the corresponding tests actually pass. The
GitHub Actions workflow runs the actual image build and end-to-end checks.
It publishes the tested container to GHCR only after all checks pass on the
owner's docker-support branch. It does not deploy a server or call an LLM.

## Requirements

- Docker Engine with Docker Compose v2 (recent stable release; Engine 28+ or
  current Docker Desktop recommended for localhost-only published ports).
- Linux/amd64 container support. On Windows, use Docker Desktop with WSL2 and
  Linux containers. Native ARM builds are not supported; emulation is untested.
- Internet access for the image build and any optional model downloads.
- Ports 7400 (UI) and 7401 (MCP) free on the host. The MCP port can be changed
  via `UNIDAW_MCP_PORT`. Do not change only the UI port: UniDAW explicitly
  checks `Host` and `Origin` against port 7400.

## Start

From the repository root:

```sh
docker compose up --build -d --wait
docker compose ps
docker compose logs -f
```

Open <http://localhost:7400/> or <http://127.0.0.1:7400/>. The original HTML UI
is already bundled in the AppImage; no separate Node server or frontend build
is needed. Create/open a project under `/home/unidaw/projects` (e.g.
`/home/unidaw/projects/first-song`). Drop WAV stems into the timeline on separate
tracks, align them, adjust the mixer and export a WAV. Exported files may be
retrieved via the UI's rendered-file links or `docker compose cp`.

```sh
docker compose cp unidaw:/home/unidaw/projects/first-song ./first-song-backup
```

The runtime uses `--no-audio`, which is intended for offline processing and
rendering. Do not expect real-time transport audio, live recording, hardware
monitoring, or native plugin windows in this configuration. Browser playback
of rendered files is distinct from real-time DAW audio. Only the Linux
plugins shipped with/available to UniDAW can run; Windows VST binaries cannot.

## Pull a tested image from GitHub Container Registry

The CI publishes the **same image it tested**, not a second build, under
`ghcr.io/stefankrecher/unidaw:sha-<full-git-sha>`, `:docker-support`, and
`:latest` (the last successful docker-support build). The workflow summary
records the registry digest and verifies a pull-back of the exact image ID.
Prefer the commit tag or registry digest for reproducibility. GitHub initially
creates a private package; its owner can grant Codespaces access or make it
public in Package settings. Public visibility is irreversible; do not assume
anonymous access until it is explicitly enabled.

To use a published image instead of building, set `UNIDAW_IMAGE` to its tag
or digest in your shell or local `.env`, then:

```sh
docker compose pull
docker compose up -d --no-build --pull never --wait
```

If private, authenticate to GHCR with your own read:packages credentials.
Never save credentials in the repository. Public source and build scripts
remain independently accessible.

## GitHub Codespaces (cloud trial, no local Docker)

See [CODESPACES.md](CODESPACES.md) for setup and private local port forwarding.
The devcontainer installs Docker-in-Docker and invokes an idempotent start
script, preferring the exact checked-out commit's tested GHCR image, falling
back to a build if unavailable. The separately tested Codespaces image
uses workspace UID/GID 1000 (tag `:codespaces-sha-<full-git-sha>`); other
non-root workspace IDs get a matching local build. Old Codespaces file
ownership is repaired on start without widening private token permissions.
The ordinary Docker image retains UID/GID 10001.
Project/config/model data is in a persistent
workspace directory outside Git and survives a devcontainer rebuild; deleting
the Codespace deletes it. The CI exercises the bootstrap on a Linux runner;
actual Codespace allocation and the port tunnel require a user session.

## Storage, updates, shutdown

Compose preserves the `projects`, `config` and `data` volumes. Configuration
includes the session state so the last project can be restored. `data` is used
for ML models. Keep all project media under the project folder, and back up the
volumes before updates. `docker compose down` stops the app without deleting
those volumes. **Do not use `docker compose down --volumes` on valuable data.**
The CI workflow uses that option only on its disposable test environment.

Use `docker compose restart unidaw` to restart. The image is intentionally
pinned to v0.1.0 (including the AppImage SHA-256 and the MCP Git blob). Update the
release URL, digest, MCP commit/blob and image tag together for newer releases.

## Optional ML models

The first build does not download the ~1.2 GB optional models. If you need
stem separation, audio-to-MIDI or ML sound matching, review the upstream model
licenses and run:

```sh
docker compose exec -T unidaw /opt/unidaw/squashfs-root/AppRun fetch-models
docker compose restart unidaw
```

The model downloader validates hashes. The models persist in the `data` volume.
The default CI deliberately does not download these models.

## MCP (local trusted client)

The upstream MCP bridge is stdio, not an HTTP endpoint. Configure a client
that supports a local subprocess using this config (example):

```json
{
  "mcpServers": {
    "unidaw": {
      "command": "docker",
      "args": ["compose", "--project-directory", "/absolute/path/to/unidaw", "exec", "-T", "unidaw", "python3", "/opt/unidaw/unidaw_mcp.py"]
    }
  }
}
```

Replace `/absolute/path/to/unidaw` with the actual directory containing
`compose.yaml` (on Windows, use JSON-escaped backslashes or forward slashes).
Run the client after `docker compose up`. It reads the session token in the
container; do not copy this token into public configuration. You can list the
MCP tools from your client and ask it to import or process your own stems.
Cloud MCP services cannot directly use a local stdio process without a separate
secure integration. The independent HTTP transport below is now also available.

## MCP Streamable HTTP (automatically started)

The container also runs a stateless JSON-response Streamable HTTP adapter at
`http://127.0.0.1:7401/mcp`. It negotiates MCP revisions 2025-03-26,
2025-06-18 and 2025-11-25 and reuses the original tool definitions and DAW
commands. No SSE GET stream, session IDs, or legacy HTTP+SSE are offered.
The original stdio transport remains unchanged. Both control the same DAW.

Every `/mcp` request needs a separate randomly generated 256-bit bearer token
stored in the persistent config volume (mode 0600). It is not the DAW's
session token, is never printed by the server, and survives container
recreation. Obtain it in a trusted local terminal (do not share the output):

```sh
docker compose exec -T unidaw cat /home/unidaw/.config/unidaw/mcp-http-token
```

Configure an HTTP-capable MCP client with the URL and the header
`Authorization: Bearer YOUR_TOKEN`. Example for a client supporting a
`type: http` configuration:

```json
{
  "mcpServers": {
    "unidaw": {
      "type": "http",
      "url": "http://127.0.0.1:7401/mcp",
      "headers": {"Authorization": "Bearer YOUR_TOKEN"}
    }
  }
}
```

Prefer your client's secret store or environment-variable expansion to storing
the token in plaintext. Do not commit credentials. To rotate the token, stop
the container, remove only the token file from the persisted config volume,
then start again:

```sh
docker compose stop unidaw
docker compose run --rm --no-deps --entrypoint rm unidaw /home/unidaw/.config/unidaw/mcp-http-token
docker compose up -d --wait
```

The endpoint checks the bearer token, explicit Host/Origin allowlists,
protocol version, content type and body size. It does not expose a browser
CORS API. One HTTP tool call can run at a time; the UI and stdio client share
the same project and can still interfere, so coordinate editing. Calls may
take up to the upstream timeout (600 s); a lost connection is not a guarantee
that a command stopped. Inspect state before retrying mutating commands.

### Optional private remote access and HTTPS

Both ports are localhost-only by default. For private access from another
computer, forward the ports through SSH (or use a trusted VPN plus a private
proxy):

```sh
ssh -N -L 7400:127.0.0.1:7400 -L 7401:127.0.0.1:7401 user@server
```

To change the published MCP port, set `UNIDAW_MCP_PORT=8401` in your local
Compose `.env` or shell and recreate the container. Internal port stays 7401.

For HTTPS, `docker/mcp.Caddyfile.example` is an optional **host-side** reverse
proxy example. Install/configure Caddy independently, use your real DNS name,
allow that exact hostname with `UNIDAW_MCP_ALLOWED_HOSTS=mcp.example.com`,
and recreate Compose. If using a custom MCP host port, update the upstream
address in the proxy template. For clients that send an Origin header, set
`UNIDAW_MCP_ALLOWED_ORIGINS` to a comma-separated list of explicitly trusted
origins, never a wildcard. The reverse proxy should preserve Host, Origin and
Authorization and route only `/mcp`; never proxy the UI port. The template is
not an activated public deployment. Use TLS and restrict access (firewall/VPN)
to trusted users. The bearer token gives full DAW access, including filesystem
operations within the container; this is not a multi-user security boundary.

ChatGPT custom plugins generally need OAuth for authenticated MCP servers;
this adapter provides a private static bearer token, not an OAuth server or
authorization discovery. Do not switch authentication off to connect ChatGPT.
An OAuth resource-server integration or suitable private MCP tunnel is a
separate integration task. A real ChatGPT/Claude connection has not been
validated by the HTTP smoke test.

## Automated tests

```sh
python3 -m unittest discover -s docker -p 'test_*.py' -v
docker compose up --build -d --wait
python3 docker/smoke_test.py
python3 docker/remote_mcp_smoke.py
docker compose up -d --force-recreate --wait
python3 docker/smoke_test.py --verify
python3 docker/remote_mcp_smoke.py --verify
```

On Windows use `python` instead of `python3` if necessary. The first test checks
only the Python test helpers (including simulated MCP responses); the smoke
script runs against the real DAW. Run the latter **only in a disposable test
Compose project** (e.g. set `COMPOSE_PROJECT_NAME=unidaw-smoke` in a shell and
ensure port 7400 is free). It creates a new project with synthetic audio and
changes the currently open project. It does not modify existing recordings or
call paid AI services. The smoke results include `docker-test-results/` with a
synthetic WAV, its digest, loudness, peak and project metadata.

`.github/workflows/docker-ci.yml` builds the image on an Ubuntu GitHub-hosted
runner and executes the same smoke tests, including the preserved HTTP checks,
MCP initialize/list/call, two synthetic stems, EQ/compressor/limiter,
WAV rendering/download, and a forced container recreation with checksum
verification. Additional HTTP MCP checks cover authentication, Host/Origin,
protocol negotiation, tool listing, real WAV analysis and token persistence.
The CI also installs the pinned official MCP Python SDK (1.26.0) in an
isolated test-only environment and exercises actual tool discovery and calls
over HTTP and a Caddy HTTPS reverse proxy. The TLS probe uses an ephemeral
local CA and verifies the certificate without installing it into the system
trust store. It does not configure real public DNS or publicly deploy UniDAW.
Artifacts and diagnostics are retained for 7 days. GitHub may
require enabling Actions in a new fork. Push to `docker-support` or `main`
with changed deployment files to trigger CI. Manual `workflow_dispatch` is
available when the workflow exists on the default branch. The workflow does
publish only after all checks pass on the owner's docker-support branch;
it never makes changes to upstream.

The smoke test checks actual signal and file integrity, not the subjective
quality of a mix, advanced ML functionality, cross-platform GUI interaction,
performance under large production projects or a real LLM's behavior.

## Security model

- The upstream daemon listens only on `127.0.0.1:7400` inside the container.
- An internal TCP relay forwards connections from container port 17400 to
  that loopback address, without rewriting the upstream security headers.
- Compose publishes port 17400 only at host `127.0.0.1:7400`. The app runs as a
  non-root user (UID 10001) without added capabilities. Other containers with
  access to the same Docker network can reach the relay; do not attach
  untrusted services. Local processes on the host can reach the UI.
- The HTTP MCP service is published at host loopback only, with mandatory
  independent bearer authentication. Its token is stored in the config volume;
  the trusted local UI and local Docker users have privileged access to it.
- **Not an internet-facing service.** The upstream UI contains its own session
  token, and the HTTP API assumes a trusted local user. In v0.1.0 `/audio`
  can read files readable by the daemon. Do not mount sensitive host folders,
  expose the Docker socket, publish the port on `0.0.0.0`, or share with
  untrusted users. This is not a multi-tenant isolation or authentication layer.
- For a private VPS, use an SSH local port forward while keeping the server
  port bound to localhost: `ssh -N -L 7400:127.0.0.1:7400 user@server`.
  Public access requires a separate security design, not just header rewriting.

## License and contributing

The upstream AppImage contains its own notices and license information. The
corresponding upstream source is available at
<https://github.com/unihad/unidaw/tree/v0.1.0>. This unofficial deployment is
provided under the repository's existing AGPL-3.0-only license. If you later
redistribute the image, satisfy the applicable source and license obligations;
see [docker/SOURCE.md](docker/SOURCE.md) for matching source access.
The image carries original notices, packaging revision and source-package
inventory. Registry publishing runs only after successful tests.

Upstream does not accept external pull requests. Share a tested public fork
and its results via an issue, respecting the upstream contribution policy.
