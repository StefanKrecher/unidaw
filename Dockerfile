# Uses the official release, without changes to the UniDAW audio engine or UI.
FROM ubuntu:22.04

ARG TARGETARCH=amd64
ARG UNIDAW_PACKAGING_REVISION=unknown
ARG UNIDAW_UID=10001
ARG UNIDAW_GID=10001
LABEL org.opencontainers.image.title="UniDAW Docker (unofficial)" \
      org.opencontainers.image.source="https://github.com/StefanKrecher/unidaw" \
      org.opencontainers.image.revision="$UNIDAW_PACKAGING_REVISION" \
      org.opencontainers.image.version="0.1.0" \
      org.opencontainers.image.licenses="AGPL-3.0-only" \
      io.unidaw.runtime.uid="$UNIDAW_UID" \
      io.unidaw.runtime.gid="$UNIDAW_GID" \
      org.opencontainers.image.documentation="https://github.com/StefanKrecher/unidaw/blob/$UNIDAW_PACKAGING_REVISION/DOCKER.md"
RUN test "$TARGETARCH" = amd64 \
    && apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl python3 libasound2 socat \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/unidaw
# Pinned to the actual v0.1.0 release asset and its GitHub-reported SHA-256.
RUN curl --fail --location --silent --show-error --retry 3 --max-time 300 \
    https://github.com/unihad/unidaw/releases/download/v0.1.0/unidaw-0.1.0-x86_64.AppImage \
    -o unidaw.AppImage \
    && echo '3c03392f07ad0a8fb3da02f6aee82742189f77a0b44a8f1460b37918b94c0d20  unidaw.AppImage' | sha256sum -c - \
    && chmod 0755 unidaw.AppImage \
    && ./unidaw.AppImage --appimage-extract >/dev/null \
    && rm unidaw.AppImage \
    && test -f squashfs-root/usr/share/unidaw/ui/flow.html

# Match the MCP bridge to the binary release, not to the evolving main branch.
# Verify the Git blob identity reported by the upstream repository.
RUN curl --fail --location --silent --show-error --retry 3 --max-time 60 \
    https://raw.githubusercontent.com/unihad/unidaw/5cada1f8454f85e9ccd4c77de490939caa19f83e/mcp/unidaw_mcp.py \
    -o /opt/unidaw/unidaw_mcp.py \
    && python3 -c 'import hashlib,pathlib; b=pathlib.Path("/opt/unidaw/unidaw_mcp.py").read_bytes(); assert hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()=="09053381c7abccb6ccd59bd9594518faa053a599", "MCP source blob mismatch"'

RUN test "$UNIDAW_UID" -gt 0 && test "$UNIDAW_GID" -gt 0 \
    && groupadd --gid "$UNIDAW_GID" unidaw \
    && useradd --create-home --uid "$UNIDAW_UID" --gid "$UNIDAW_GID" unidaw \
    && install -d -o unidaw -g unidaw /home/unidaw/projects \
       /home/unidaw/.config/unidaw /home/unidaw/.local/share/unidaw
COPY docker/entrypoint.sh /usr/local/bin/unidaw-entrypoint
COPY docker/remote_mcp.py /opt/unidaw/remote_mcp.py
COPY LICENSE THIRD_PARTY_LICENSES.md docker/SOURCE.md /opt/unidaw/source-notices/
RUN printf '%s\n' "https://github.com/StefanKrecher/unidaw/tree/$UNIDAW_PACKAGING_REVISION" > /opt/unidaw/source-notices/PACKAGING-SOURCE \
    && dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' > /opt/unidaw/source-notices/ubuntu-packages.tsv
# Also tolerate CRLF checkouts on Windows.
RUN sed -i 's/\r$//' /usr/local/bin/unidaw-entrypoint \
    && chmod 0755 /usr/local/bin/unidaw-entrypoint

ENV HOME=/home/unidaw
USER unidaw
WORKDIR /home/unidaw
EXPOSE 17400 7401
ENTRYPOINT ["/usr/local/bin/unidaw-entrypoint"]
