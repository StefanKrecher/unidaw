# UniDAW Docker (unofficial, experimental)

This addition packages the **unmodified upstream UniDAW v0.1.0 release**
(AGPL-3.0-only) for a single trusted user. Its integrated browser UI and HTTP API
run in one Linux/amd64 container. The matching MCP stdio bridge is included.
This is not an upstream-supported deployment. See upstream `CONTRIBUTING.md`.

## Status and scope

The configuration is designed from the v0.1.0 source and the upstream AppImage
smoke tests. Do not claim that Docker builds, browser playback, or professional
mixing have been validated until the corresponding tests actually pass. The
GitHub Actions workflow runs the actual image build and end-to-end checks.
It does not publish an image, deploy a server, or call any external LLM.

## Requirements

- Docker Engine with Docker Compose v2 (recent stable release; Engine 28+ or
  current Docker Desktop recommended for localhost-only published ports).
- Linux/amd64 container support. On Windows, use Docker Desktop with WSL2 and
  Linux containers. Native ARM builds are not supported; emulation is untested.
- Internet access for the image build and any optional model downloads.
- Port 7400 free on the host. Do not change only the published host port:
  UniDAW explicitly checks `Host` and `Origin` against port 7400.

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
secure integration. No remote MCP HTTP transport is provided here.

## Automated tests

```sh
python3 -m unittest discover -s docker -p 'test_*.py' -v
docker compose up --build -d --wait
python3 docker/smoke_test.py
docker compose up -d --force-recreate --wait
python3 docker/smoke_test.py --verify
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
verification. Artifacts and diagnostics are retained for 7 days. GitHub may
require enabling Actions in a new fork. Push to `docker-support` or `main`
with changed deployment files to trigger CI. Manual `workflow_dispatch` is
available when the workflow exists on the default branch. The workflow does
not push images or make changes to upstream.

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
this CI only builds and tests it, and does not publish an image.

Upstream does not accept external pull requests. Share a tested public fork
and its results via an issue, respecting the upstream contribution policy.
