#!/usr/bin/env bash
set -euo pipefail

project_root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
python_version=${1:-3.13}
wheel_output=$(mktemp -d)
trap 'rm -rf -- "$wheel_output"' EXIT

uv --directory "$project_root/clients/mcp" build --python "$python_version" --out-dir "$wheel_output/dist"
UV_PROJECT_ENVIRONMENT="$wheel_output/runtime" uv --directory "$project_root/clients/mcp" sync \
  --python "$python_version" --locked --no-dev --no-install-project
agent_python="$wheel_output/runtime/bin/python"
uv pip install --no-deps --python "$agent_python" "$wheel_output"/dist/*.whl

cd -- "$wheel_output"
"$agent_python" -I -B - "$project_root" <<'PY'
from importlib.metadata import distribution
import json
from pathlib import Path
import sys
import tarfile


license_data = (Path(sys.argv[1]) / "LICENSE").read_bytes()
package = distribution("fitness-log-mcp")
assert package.metadata["License-Expression"] == "MIT"
assert "archive_info" in json.loads(package.read_text("direct_url.json")), "Expected an installed wheel"
wheel_license, = (file for file in package.files if file.parent.name == "licenses" and file.name == "LICENSE")
assert package.locate_file(wheel_license).read_bytes() == license_data
source_archive, = Path("dist").glob("*.tar.gz")
with tarfile.open(source_archive) as source:
    source_license, = (member for member in source.getmembers()
                       if member.isfile() and member.name.count("/") == 1 and member.name.endswith("/LICENSE"))
    with source.extractfile(source_license) as contents:
        assert contents.read() == license_data
print("The installed wheel and standalone source distribution carry the same MIT license.", flush=True)
PY
"$agent_python" -I -B -m unittest discover -s "$project_root/tests/agent"
