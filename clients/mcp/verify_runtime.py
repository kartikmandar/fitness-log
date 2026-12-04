"""Check the native runtime against the bridge notices during the Docker build."""

from importlib.metadata import distribution
from importlib.util import find_spec
import os
from pathlib import Path
import sys

from cryptography.hazmat.backends.openssl.backend import backend


def discard_adapter_build_cache():
    adapter = distribution("fitness-log-mcp")
    metadata = next(path for path in adapter.files or () if path.name == "METADATA")
    cache_entry = metadata.with_name("uv_cache.json")
    cache = adapter.locate_file(cache_entry)
    if not cache.is_file():
        return

    # uv is absent from the final image. Its local-build cache embeds wall-clock
    # timestamps and is not needed by the installed adapter.
    record = cache.with_name("RECORD")
    lines = record.read_bytes().splitlines(keepends=True)
    prefix = f"{cache_entry.as_posix()},".encode()
    kept = [line for line in lines if not line.startswith(prefix)]
    if len(kept) != len(lines) - 1:
        raise SystemExit("Expected one uv cache entry in the adapter's installed RECORD.")
    record.write_bytes(b"".join(kept))
    cache.unlink()


def main():
    if sys.version_info[:3] != (3, 13, 18):
        raise SystemExit("Review the CPython notice for the selected runtime.")
    if not backend.openssl_version_text().startswith("OpenSSL 4.0.3 "):
        raise SystemExit("Review the bundled OpenSSL notice for the selected cryptography wheel.")
    cffi = find_spec("_cffi_backend")
    if not cffi or not cffi.origin or b"cffistatic_ffi_call\x00" not in Path(cffi.origin).read_bytes():
        raise SystemExit("Review the bundled libffi notice for the selected CFFI wheel.")
    if os.environ.get("SOURCE_DATE_EPOCH"):
        discard_adapter_build_cache()


if __name__ == "__main__":
    main()
