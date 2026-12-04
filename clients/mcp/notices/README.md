# Notices for the prebuilt MCP bridge

These files supply notices for the Linux ARM64 and AMD64 bridge built with CPython 3.13.18 and `clients/mcp/uv.lock`. Installed Python distributions retain their own license files and upstream software bills of materials in their `.dist-info` directories. The build-stage copy of uv stays outside the runtime image. [Python wheel layout](https://packaging.python.org/en/latest/specifications/binary-distribution-format/)

| Runtime component | Source and provenance |
| --- | --- |
| CPython 3.13.18 | The pinned Python base supplies the interpreter. [License from the CPython release commit](https://github.com/python/cpython/blob/0d4bd512fc429e3d4eacdd113c975e161f21644d/LICENSE) |
| OpenSSL 4.0.3 | The locked `cryptography` 50.0.2 Linux wheels for both architectures contain this separate statically linked copy. Their embedded SBOM identifies the release. [Static wheels](https://cryptography.io/en/50.0.2/installation/#static-wheels) · [License](https://github.com/openssl/openssl/blob/af1775b60dfa141a4ad762585052cabeb9f37e9e/LICENSE.txt) · [Copyright attribution](https://github.com/openssl/openssl/blob/af1775b60dfa141a4ad762585052cabeb9f37e9e/AUTHORS.md) |
| libffi 3.4.6 | The `cffi` 2.1.1 release workflow builds and statically links this revision in its Linux wheels. [Linux wheel workflow](https://github.com/python-cffi/cffi/blob/fd33e7700f0ebafe6f30bd5053f13327221b77a2/.github/workflows/ci.yaml#L165-L185) · [License from the libffi release commit](https://github.com/libffi/libffi/blob/3d0ce1e6fcf19f853894862abcbac0ae78a7be60/LICENSE) |

[Rust-wheel-NOTICES.txt](Rust-wheel-NOTICES.txt) retains the source license and attribution texts for 146 registry components named by the embedded native wheel reports for `cryptography`, `pydantic-core`, and `rpds-py`. The archive and notice hashes in its index identify the upstream inputs. The lists include build dependencies and components for other targets as supplied by the wheel publishers.

[native-wheel-sboms.json](native-wheel-sboms.json) records the version and embedded `.dist-info/sboms/` hashes from each Linux wheel after verifying the wheel against `uv.lock`. The bridge audit compares them by architecture. When one of these wheels changes, review the new component lists and corresponding notice texts before updating the manifest.

The runtime image also retains Debian’s installed package copyright files in `/usr/share/doc` and common licenses in `/usr/share/common-licenses`. The architecture-specific package inventory records each Debian binary and its corresponding source version. Keep those source versions available through the release's source distribution channel when redistributing a prebuilt image. [Debian copyright and corresponding source](https://www.debian.org/releases/bookworm/amd64/ch01s08.en.html)
