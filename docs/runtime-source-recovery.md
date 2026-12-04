# Shared and app runtime source verification

Stage upstream files in a separate directory beside the prebuilt release. Use the paired arm64 and amd64 app and MCP archives from the same package. Run this from a checkout containing the verification tool. It needs Python 3.12 or later and GnuPG. It reads the archives without starting Docker.

```bash
python3 -B tools/verify_runtime_sources.py ./fitness-log-release-REVISION ./runtime-sources > verified-runtime-sources.json
```

The report ties each archived image's checksum, configuration digest, platform, and revision back to the release package. The tool checks the matching CPython and IANA release signatures in a temporary keyring, then compares installed files with the upstream archives. The version and SHA-256 pins in the tool must be reviewed again when the release changes a pinned input. Keep the release checksum manifest from a trusted copy of the package.

## Stage upstream inputs

- **CPython 3.13.18.** Save `Python-3.13.18.tar.xz` and its `.asc` signature, `python-release-key.asc` from the official image recipe's fingerprint, and that recipe as `docker-python-3.13.18.Dockerfile`. The recipe records the same source hash as the image configuration. The source archive includes the CPython native code, standard library, and exact pip wheel shipped by `ensurepip`. [CPython release files](https://www.python.org/downloads/release/python-31318/) · [Docker Official Image recipe](https://raw.githubusercontent.com/docker-library/python/152874b138f0b1c4699fbdcb52b174608cfbfff5/3.13/slim-bookworm/Dockerfile) · [Release key](https://keys.openpgp.org/vks/v1/by-fingerprint/7169605F62C751356D054A26A821E680E5FA6305)
- **Python packages.** Save the source distribution and universal wheel from each pinned PyPI release. The pip source includes its vendored Certifi code and certificate bundle. The verifier compares package source and wheel contents, then compares the shipped wheel files against each image. The official image recipe removes the two vendored Certifi test files from the installed pip package. [pip 26.2.2](https://pypi.org/project/pip/26.2.2/#files) · [Gunicorn 27.0.1](https://pypi.org/project/gunicorn/27.0.1/#files) · [tzdata 2026.6](https://pypi.org/project/tzdata/2026.6/#files)
- **IANA time-zone sources.** Save `tzdata2026f.tar.gz` and `tzcode2026f.tar.gz` with both `.asc` signatures, and save the public key as `iana-release-key.asc`. Keep the Python package's generation recipe as `tzdata-2026.6-update.py`. The wheel identifies `2026f` as its source data release. [IANA release directory](https://data.iana.org/time-zones/releases/) · [Release key](https://keys.openpgp.org/vks/v1/by-fingerprint/7E3792A9D8ACF7D633BC1588ED97E90E62AA7E34) · [Python tzdata generator](https://raw.githubusercontent.com/python/tzdata/2026.6/update.py)
- **Three.js.** Save `three-0.187.0.tgz` from the npm URL in `tools/motion/package-lock.json`. The verifier checks the archive against the lock's SHA-512 digest, matches the upstream license to the public source archive, and checks the exact bundle and notice bytes in both app images. On a clean copy of the release source, `npm --prefix tools/motion ci` and `npm --prefix tools/motion run build -- --check` independently verify that the viewer can be rebuilt with the pinned tools. To run that step offline, stage the matching esbuild wrapper and platform binary from the same npm lock. [Three.js source package](https://registry.npmjs.org/three/-/three-0.187.0.tgz)

## Evidence from the staged package

For `cd8f6ed`, `2027fcf`, and `efb4b68`, all four archives matched 675 files from the CPython source, including the license and pip wheel embedded in `ensurepip`. Each app image matched 1,182 installed Python wheel files and two viewer files. The shared runtime in each bridge image matched 475 installed pip files. The viewer and notice rebuilt byte for byte from `cd8f6ed` and `2027fcf`, and the npm archives verified against the lock. A separate local build from the signed IANA source matched 603 wheel data files byte for byte. Compiling the wheel's differently ordered `tzdata.zi` with the same `zic` also reproduced all 598 compiled zone files.

The `2027fcf` and `efb4b68` image checks ran with networking disabled. The `efb4b68` reports bind the archived images, source packets, and inventories to public revision `221ef69973e3a979adc2f533f9be6c10790996cc`. The same offline check verified the signed Debian source indexes for all four inventories and matched the original bridge wheels and their sources. Keep the verified source packets and release evidence together when preparing a separate binary distribution. [Debian source recovery](debian-source-recovery.md) · [MCP bridge source verification](mcp-bridge-source-recovery.md) · [Release audit](release-content-audit.md)

## Independently reproduce application image layers

For `9c9d680`, an offline USTAR serializer read the archived public source and Dockerfile before opening either app image. It reconstructed the application, Python requirements, and license `COPY` layers. All three raw tar streams matched both architectures byte for byte, including the 32,717,312-byte application stream and its OCI diff ID. The catalog notices stream inherited a directory timestamp from a lower image layer. Independent gzip compression reproduced the tar streams on decompression with different compressed hashes.

## Rebuild the app's pure-Python wheels

Two independent builds of Gunicorn 27.0.1 and tzdata 2026.6 from the retained source distributions used CPython 3.11.18 and setuptools 84.2.1, with wheel 0.48.0 for tzdata’s build dependency. Use a Python environment that already has these build tools for a network-denied run. Set `FITNESSLOG_SDIST_ARCHIVE` to the verified source distribution, `FITNESSLOG_EXTRACTED_SDIST` to its freshly extracted project directory, and `FITNESSLOG_WHEEL_OUT` to an empty output directory. Repeat from a fresh extraction and output directory for each build.

```sh
FITNESSLOG_SDIST_EPOCH=$(python3.11 -B -I -c \
  'import sys, tarfile; print(int(max(member.mtime for member in tarfile.open(sys.argv[1]))))' \
  "$FITNESSLOG_SDIST_ARCHIVE")
(cd "$FITNESSLOG_EXTRACTED_SDIST" && \
  SOURCE_DATE_EPOCH="$FITNESSLOG_SDIST_EPOCH" TZ=UTC python3.11 -B -I -c \
    'import sys; from setuptools.build_meta import build_wheel; print(build_wheel(sys.argv[1]))' \
    "$FITNESSLOG_WHEEL_OUT")
```

The two builds of each wheel were byte-identical. Against the published wheels, every member and the complete `RECORD` bytes matched. The ZIP file hashes matched after zeroing only the DOS time and date fields in each local file header and central directory file header. The original archive hashes differ because those timestamps differ. Keep the original hashed wheel when building the release image. [ZIP file format, sections 4.3.7 and 4.3.12](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT) · [Wheel installation records](https://packaging.python.org/en/latest/specifications/recording-installed-packages/)

The runtime checks cover source provenance and installed package bytes. Native CPython release binaries and its generated build files still require a separate native rebuild for byte-for-byte reproduction. The bridge’s native-wheel source verification has a separate scope. [MCP bridge source verification](mcp-bridge-source-recovery.md)
