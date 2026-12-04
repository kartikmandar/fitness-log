# Verify sources for the prebuilt MCP bridge

Use the audited release package for the bridge images you intend to distribute. The verifier runs locally with Python 3.11 or newer and reads the release archives and staged source files. It prints a JSON report. Set `FITNESSLOG_RELEASE_DIR` to the release directory that contains `SHA256SUMS`, `fitness-log-source.tar.gz`, and the matching `fitness-log-mcp-image-<architecture>.tar.gz` and `mcp-packages.<architecture>.json` for each included bridge image. Set `FITNESSLOG_BRIDGE_SOURCE_PACKET` to the source packet directory. [Release content audit](release-content-audit.md) · [Bridge runtime notices](../clients/mcp/notices/README.md)

```sh
python3 tools/verify_bridge_sources.py \
  --release "$FITNESSLOG_RELEASE_DIR" \
  --packet "$FITNESSLOG_BRIDGE_SOURCE_PACKET"
```

The verifier checks the release files against `SHA256SUMS` and audits each bridge image against the exported project source and its recorded inventory. It reads installed `WHEEL` compatibility tags for each architecture and requires exactly one matching artifact from the archived `clients/mcp/uv.lock`. The report records the selected wheel’s original filename, URL, size, and SHA-256. ARM64 and AMD64 can select different native wheels for the same distribution version. [Wheel filename and compatibility tags](https://packaging.python.org/en/latest/specifications/binary-distribution-format/)

## Stage the source packet

```text
python/<original sdist filename>.tar.gz
native/openssl-4.0.3.tar.gz
native/libffi-v3.4.6-tag.tar.gz
native/libffi-3.4.6.tar.gz
rust/crates/<crate>-<version>.crate
rust/evidence/wheels/{amd64,arm64}/<project>/<original SBOM filename>
```

- **Python distributions.** Save the original PyPI source archives from the `sdist` URLs in the release’s `clients/mcp/uv.lock`. Stage the distributions installed in the bridge images. Keep the names from the locked URLs. The verifier checks each archive’s size and SHA-256 and confirms the distribution name and version in its top-level `PKG-INFO`. The Fitness Log adapter itself comes from `clients/mcp/` in the verified project source archive. [Source distribution format](https://packaging.python.org/en/latest/specifications/source-distribution-format/)
- **Native libraries.** Use the exact URLs, filenames, sizes, and hashes in the [native source pins](../tools/bridge-native-source-artifacts.json). The `cryptography` 50.0.2 wheels identify statically linked OpenSSL 4.0.3. The `cffi` 2.1.1 release workflow builds libffi 3.4.6 from the Git-tag archive. Save that archive and the separately published upstream release archive using the two distinct filenames shown above. The verifier checks the installed Python distribution versions against the native pins and checks the staged archives. It also checks the OpenSSL download URL and SHA-256, Linux architecture, and recorded build inputs against the installed wheel SBOM. [OpenSSL release](https://github.com/openssl/openssl/releases/tag/openssl-4.0.3) · [CFFI Linux wheel build](https://github.com/python-cffi/cffi/blob/fd33e7700f0ebafe6f30bd5053f13327221b77a2/.github/workflows/ci.yaml#L165-L185) · [libffi release](https://github.com/libffi/libffi/releases/tag/v3.4.6)
- **Rust components.** Copy the original `.dist-info/sboms/` members from each selected native wheel into the architecture and Python project directory, keeping the SBOM filenames. For example, use `rust/evidence/wheels/arm64/pydantic-core/pydantic-core.cyclonedx.json`. The verifier matches each SBOM’s SHA-256 to the audited image inventory. It takes the Cargo component names and versions from each SBOM, checks them against the owning wheel project’s `Cargo.lock` inside the verified PyPI source archive, and verifies the original registry `.crate` archives against those lock checksums. Download each required original from `https://static.crates.io/crates/<crate>/<crate>-<version>.crate` or reuse the same archive from a local Cargo cache. Keep one copy per exact crate version. Workspace components are present in the owning project’s source archive. [Cargo lock format and purpose](https://doc.rust-lang.org/cargo/guide/cargo-toml-vs-cargo-lock.html) · [Cargo registry index format](https://doc.rust-lang.org/cargo/reference/registry-index.html)

## Compare original wheel bytes with the installed images

For an additional provenance check, place the original `.whl` files from the locked URLs in a single directory and set `FITNESSLOG_BRIDGE_WHEELS` to that directory. Use one copy of each filename across the architectures. This directory holds binary evidence separately from the source packet.

```sh
python3 tools/verify_bridge_sources.py \
  --release "$FITNESSLOG_RELEASE_DIR" \
  --packet "$FITNESSLOG_BRIDGE_SOURCE_PACKET" \
  --wheel-evidence "$FITNESSLOG_BRIDGE_WHEELS"
```

This mode verifies each wheel archive’s whole-file SHA-256 and size, then compares the SHA-256 of each original wheel file with its installed copy in the matching image. The comparison skips `.dist-info/RECORD` because installation regenerates it for the target environment. The verifier checks that the remaining installed paths belong to the archived Fitness Log adapter or the installer’s metadata. The JSON report records the number of matching payload files for each wheel. [Installed distribution records](https://packaging.python.org/en/latest/specifications/recording-installed-packages/)

## Related source packets and verification status

Keep the bridge source packet alongside the separate [Debian source packet](debian-source-recovery.md) for all selected app and bridge images. The [app and shared-runtime source packet](runtime-source-recovery.md) covers CPython, bundled pip, and app dependencies. This verifier covers the bridge-specific sources and their relationship to the audited release images.

The exact `cd8f6ed` bridge images and staged sources passed `tools/verify_bridge_sources.py` with networking disabled. Both images came from public source revision `54c9aec9e0bf7bc6f064767dc05150e697bcd545`. The verifier matched all 28 upstream Python source archives and 146 original Rust registry archives, and matched 933 original wheel payload files per architecture against 32 distinct PyPI wheels. An independent Rust staging run reproduced its checksum manifest byte for byte. OpenSSL’s source archive also passed upstream signature verification. The libffi tag archive was compared against the exact upstream Git tree used by the CFFI recipe.

The exact checker from `2027fcf` passed both source-only and installed-wheel modes with networking disabled. Both images came from public source revision `24cb95d1f7c0373b72a25df016a36dc78f0ae28f`. The selected archives and wheels were identical, and each new bridge image matched the same 933 wheel payload files. Historical upstream CI container digests and toolchains remain unverified for a byte-for-byte rebuild of the original compiled wheels.
