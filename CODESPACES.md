# Try UniDAW in GitHub Codespaces

No Docker installation on your PC is required. Codespaces is a development VM,
not an always-on server. It consumes personal compute and storage allowance;
check your GitHub billing settings and do not enable paid usage just for this
trial. Stop the Codespace when finished.

## Create and start (once)

1. Open https://github.com/StefanKrecher/unidaw/tree/docker-support.
2. Choose **Code → Codespaces → Create codespace on docker-support**.
   Choose the smallest compatible Linux x86-64 machine (2 cores recommended).
   The official Docker-in-Docker feature uses a privileged development
   container; trust the repository configuration before accepting it.
3. The startup hook runs `bash .devcontainer/unidaw.sh start`. It waits for
   Docker, pulls the exact revision's tested Codespaces-specific GHCR image if accessible,
   otherwise builds it, prepares persistent storage and starts the original
   UI plus both MCP transports. If creation/startup fails, inspect the
   creation logs and retry that command in the Codespace terminal.

For a private GHCR package, grant this repository Codespaces access in
Package settings (Manage Codespaces access), or use GitHub's documented
private-registry credentials. Without access the local build still works.

## Open the UI safely from your own computer

The upstream UI deliberately rejects non-local Host and Origin headers.
Do **not** make either port public or organization-visible or use the
`*.app.github.dev` URL directly. Instead use the authenticated local port
forward on your PC (install [GitHub CLI](https://cli.github.com/) if needed):

```sh
gh auth login
gh codespace list -R StefanKrecher/unidaw
gh codespace ports forward 7400:7400 7401:7401 -c YOUR_CODESPACE_NAME
```

Leave this local terminal open. Open http://localhost:7400/ in your browser.
The audio engine runs in the Codespace; your PC only receives forwarded
traffic. Local ports 7400/7401 must be free. Do not pass `--all-interfaces`.
Alternatively use local forwarding in a trusted VS Code desktop Codespaces
session, keeping ports private.

The MCP endpoint is http://localhost:7401/mcp. In the **Codespace** terminal:

```sh
bash .devcontainer/unidaw.sh token
```

Set `Authorization: Bearer YOUR_TOKEN` in your local HTTP MCP client, or run
the original stdio bridge in the Codespace. Never share or commit the token,
or expose the trusted-local UI to the internet. This is not a direct
ChatGPT cloud plugin integration.

## Daily operation

Run inside the Codespace:

```sh
bash .devcontainer/unidaw.sh status
bash .devcontainer/unidaw.sh logs
bash .devcontainer/unidaw.sh stop
bash .devcontainer/unidaw.sh start
# Optional ~1.2 GB ML models (review model licenses and disk space first):
bash .devcontainer/unidaw.sh models
```

Choose project directories under `/home/unidaw/projects` in the UI.
Data lives in the persistent workspace sibling `/workspaces/.unidaw-data/`,
with restricted permissions and separate bind mounts for projects, config
and data. It is intentionally outside Git. Restart/rebuild reuses it.

The runtime UID/GID must match the interactive Codespaces user. The previous
UID 10001 configuration could lose access to mode-0600 token files if the
workspace ownership changed to UID 1000 after startup. The dedicated image
uses UID/GID 1000, with a matching passwd entry. For other non-root user IDs,
the script builds a matching local image instead. On start it stops the old
service and migrates ownership inside the three existing data directories
without following symlinks or widening permissions. Both tokens stay 0600.
Do not use `chmod 644` to fix token access.

To upgrade an existing Codespace with this fix, save any unsaved changes and
run `git pull --ff-only` followed by `bash .devcontainer/unidaw.sh start`.
Do not delete the data directory. This migration preserves existing projects
and the persistent MCP bearer token.

Back up your music outside Codespaces before deletion or retention expiry.
To copy a project to the checkout for temporary download, use
`docker cp $(docker ps --filter label=com.docker.compose.project=unidaw-codespace --filter label=com.docker.compose.service=unidaw -q):/home/unidaw/projects/first-song /tmp/first-song`
in the Codespace, then transfer it out; never commit recordings or tokens.
Stop the **Codespace** (not merely the UniDAW container) via
https://github.com/codespaces to stop compute usage; storage may still count.
Deleting a Codespace destroys its project data.

## Verification scope

CI tests the real image with this bootstrap, bind mounts, private ports,
synthetic stem import, rendering, restart and persistence of WAV and token.
It does not allocate a real Codespace or test GitHub's actual port tunnel;
that requires an authenticated Codespaces session. No public port, paid
server, prebuild or ChatGPT plugin is created.
