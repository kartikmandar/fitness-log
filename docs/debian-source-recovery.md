# Recover Debian source for prebuilt Fitness Log images

The public release tool writes `debian-packages.arm64.json` and `debian-packages.amd64.json` for the app images, and `mcp-packages.<architecture>.json` for any optional MCP bridge images. These inventories come from the installed package database in each image. Recover the exact Debian source uploads when preparing a separate binary distribution. The Docker Compose source installation builds the image locally. [Release content audit](release-content-audit.md#if-publishing-binary-packages) · [Debian distributor guidance](https://www.debian.org/CD/vendors/legal)

Run the commands from the Fitness Log source directory using Python 3.11 or newer and `gpgv`. Set `FITNESSLOG_RELEASE_DIR` to the verified release directory. Confirm all applicable inventories against their image archives using the release audit. Then use `plan` to list the exact source versions offline. The plan combines the selected inventories and records the public revision, platform, image configuration and installed-package database digests, and each inventory's checksum. Add an inventory for every image you intend to distribute.

```sh
python3 tools/recover_debian_sources.py plan \
  --inventory "$FITNESSLOG_RELEASE_DIR/debian-packages.arm64.json" \
  --inventory "$FITNESSLOG_RELEASE_DIR/debian-packages.amd64.json"
```

## Recover using uploader signatures

Set `DEBIAN_SOURCE_KEYRING` to an independently trusted Debian maintainer OpenPGP keyring, such as `debian-keyring.gpg` from Debian's `debian-keyring` package. A specific older upload may require a historical maintainer key. [Debian maintainer keyring](https://packages.debian.org/bookworm/debian-keyring) · [Debian keyring service](https://keyring.debian.org/)

Use a new local directory for the packet. Start with one package at the exact version listed by `plan`. For example, both app images in `7275ff0` include packages built from `acl=2.3.1-3`.

```sh
python3 tools/recover_debian_sources.py recover \
  --inventory "$FITNESSLOG_RELEASE_DIR/debian-packages.arm64.json" \
  --inventory "$FITNESSLOG_RELEASE_DIR/debian-packages.amd64.json" \
  --keyring "$DEBIAN_SOURCE_KEYRING" --only 'acl=2.3.1-3' ./debian-source-sample

python3 tools/recover_debian_sources.py verify \
  --inventory "$FITNESSLOG_RELEASE_DIR/debian-packages.arm64.json" \
  --inventory "$FITNESSLOG_RELEASE_DIR/debian-packages.amd64.json" \
  --keyring "$DEBIAN_SOURCE_KEYRING" --only 'acl=2.3.1-3' ./debian-source-sample
```

When staging the full set, replace `--only` with `--all` on `recover` and omit `--only` on `verify`. Recovery downloads from Debian Snapshot. The verifier works offline with the original inventory files and trusted keyring. It checks the signed `.dsc` names, source versions, and complete part lists, and matches each part against its signed SHA-256 digest and size. The packet records the Snapshot archive, pool path, first-seen timestamp and content address for traceability. The descriptor signature and its file checksums authenticate the contents. [Debian Snapshot](https://snapshot.debian.org/) · [Debian source descriptor format](https://www.debian.org/doc/debian-policy/ch-controlfields.html#debian-source-package-control-files-dsc)

## Verify a staged packet using Debian archive signatures

Use `verify-archive` to check a local packet against source indexes signed by the Debian archive. Set `DEBIAN_ARCHIVE_KEYRING` to the independently trusted `debian-archive-keyring.gpg` installed by Debian’s `debian-archive-keyring` package. For each required codename, save its original `InRelease` and the matching compressed `main/source/Sources.xz`. Keep those bytes together. If the current indexes omit an exact source version you need, use the corresponding dated Debian Snapshot index and its own signed metadata. [APT archive authentication](https://manpages.debian.org/bookworm/apt/apt-secure.8.en.html) · [Debian archive keyring](https://packages.debian.org/bookworm/debian-archive-keyring) · [Debian Snapshot](https://snapshot.debian.org/)

Stage the source files in `sources/pkg-<name>/<URL-encoded-version>/` under `DEBIAN_PACKET_DIR`. Keep each original `.dsc` and every listed part in that package directory for `dpkg-source -x`. Versions with an epoch include it in the directory name. For example, `attr` version `1:2.5.1-4` uses `sources/pkg-attr/1%3A2.5.1-4/`. The command runs offline. It binds the selected inventories to the audited release `SHA256SUMS`, checks the archive signature and the signed SHA-256 and size of each supplied index, verifies every source file against its exact package and version stanza, and checks that the `.dsc` describes the same package and parts. Identical file lists in multiple indexes are accepted. Conflicting lists fail verification. [Debian repository format](https://wiki.debian.org/DebianRepository/Format) · [Debian source descriptor format](https://www.debian.org/doc/debian-policy/ch-controlfields.html#debian-source-package-control-files-dsc)

This example verifies a packet for both app images and both MCP bridge images. It assumes the Bookworm and Bookworm Security index files are in `DEBIAN_ARCHIVE_EVIDENCE`. Omit the MCP inventories for an app-only package. Add `--json` to record the verified archive, input, and source checksums.

```sh
python3 tools/recover_debian_sources.py verify-archive \
  --inventory "$FITNESSLOG_RELEASE_DIR/debian-packages.arm64.json" \
  --inventory "$FITNESSLOG_RELEASE_DIR/debian-packages.amd64.json" \
  --inventory "$FITNESSLOG_RELEASE_DIR/mcp-packages.arm64.json" \
  --inventory "$FITNESSLOG_RELEASE_DIR/mcp-packages.amd64.json" \
  --release-checksums "$FITNESSLOG_RELEASE_DIR/SHA256SUMS" \
  --keyring "$DEBIAN_ARCHIVE_KEYRING" \
  --archive bookworm "$DEBIAN_ARCHIVE_EVIDENCE/bookworm.InRelease" \
    "$DEBIAN_ARCHIVE_EVIDENCE/bookworm.Sources.xz" \
  --archive bookworm-security "$DEBIAN_ARCHIVE_EVIDENCE/bookworm-security.InRelease" \
    "$DEBIAN_ARCHIVE_EVIDENCE/bookworm-security.Sources.xz" \
  "$DEBIAN_PACKET_DIR"
```

The four audited `21abecd` images share public source revision `5f1ef058e846d1890b4b32da98a9a8c728d5b265`. The staged packet passed `verify-archive` with networking disabled. Both Bookworm and Bookworm Security signatures verified against the pinned archive keyring, and the verifier matched all 69 exact versions, 222 files, and 296,632,594 source bytes against the signed indexes and paired descriptors. The compressed index SHA-256 digests are `92d11a035571df011f06f28c61cb9825130ef1d92abb2f2e0525e8674dc44af8` and `cb246428ffe944be7baa77966c71f2f272abbe7f2021ffb5b4f54a64014a1690`, respectively. The JSON report records the full signature fingerprints and release and inventory digests.

Keep the source packet and its verification inputs locally during release preparation. Handle CPython, bundled pip, and Python wheels separately, including software bundled inside native wheels. [MCP Docker setup](../clients/mcp/README.md#enable-the-docker-bridge) · [Bridge runtime notices](../clients/mcp/notices/README.md)
