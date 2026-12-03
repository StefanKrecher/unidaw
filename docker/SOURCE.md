# Source access for the unofficial UniDAW Docker image

The image contains the unmodified upstream v0.1.0 AppImage, SHA-256
`3c03392f07ad0a8fb3da02f6aee82742189f77a0b44a8f1460b37918b94c0d20`.
The official MCP stdio bridge comes from the same upstream commit. The Docker
packaging and HTTP adapter are separate additions under AGPL-3.0-only.

## Exact matching source, freely accessible without registry credentials

- Upstream source: https://github.com/unihad/unidaw/tree/5cada1f8454f85e9ccd4c77de490939caa19f83e
- Upstream release: https://github.com/unihad/unidaw/releases/tag/v0.1.0
- Docker packaging source: the exact commit URL in `PACKAGING-SOURCE` in this
  directory, also identified by the OCI `org.opencontainers.image.revision`
  label. Public fork: https://github.com/StefanKrecher/unidaw.
- The unmodified original AppImage license/source notices are retained at
  `/opt/unidaw/squashfs-root/usr/share/doc/unidaw/`.
- The upstream `THIRD_PARTY_LICENSES.md` and `docs/appimage.md` document
  dependency sources, exact versions and build scripts:
  https://github.com/unihad/unidaw/blob/v0.1.0/THIRD_PARTY_LICENSES.md
  and https://github.com/unihad/unidaw/blob/v0.1.0/docs/appimage.md.

Obtain the upstream source with its pinned recursive submodules:

```sh
git clone https://github.com/unihad/unidaw.git
cd unidaw
git checkout 5cada1f8454f85e9ccd4c77de490939caa19f83e
git submodule update --init --recursive
# Follow docs/appimage.md and tools/fetch_ml.sh / tools/build_appimage.sh.
```

Ubuntu packages retain their distribution copyright notices.
`ubuntu-packages.tsv` records installed binary and source package versions.
Corresponding package source is available through Ubuntu's source archives
and https://launchpad.net/ubuntu/+source/ using the recorded versions.
Bundled AppImage libraries have source/license details in upstream notices.
No optional ML model weights are distributed in this image.

To build the packaging, clone the public fork at the revision in
`PACKAGING-SOURCE` and use its Dockerfile. For local builds without a revision
argument use the working tree from which the image was built.

Redistributors must preserve notices and ensure continued access to exact
Corresponding Source, including applicable third-party sources, for as long
as the relevant licenses require. Report unavailable source links to the
fork maintainer. See LICENSE for the complete AGPLv3 terms.
This is not an upstream-supported distribution.
