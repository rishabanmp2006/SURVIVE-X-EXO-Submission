#!/usr/bin/env bash
# Stage a host-only V2 release over USB without modifying the running application.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
serial="${1:-${SURVIVEX_ADB_SERIAL:-1489185379}}"
activate="${2:-}"
if [[ -n "$activate" && "$activate" != --activate ]]; then echo "Expected --activate" >&2; exit 2; fi
app=/home/arduino/survive-x-exo-v2
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
adb -s "$serial" get-state
py="${EXO_PYTHON:-python3}"
board_python="$(adb -s "$serial" shell "$app/.venv/bin/python -c 'import sys; print(f\"{sys.version_info.major}.{sys.version_info.minor}\")'" | tr -d '\r')"
if ! [[ "$board_python" =~ ^3\.[0-9]+$ ]]; then
  echo "Board virtual environment is unavailable." >&2
  exit 1
fi
wheels="${EXO_WHEELHOUSE:-$scratch/wheels}"
if [ -n "${EXO_WHEELHOUSE:-}" ] && [ ! -d "$wheels" ]; then
  echo "Offline wheelhouse is unavailable." >&2
  exit 1
fi
requirement_check="$("$py" - "$root/deploy/unoq/mission_control_requirements.txt" <<'PYVERS'
import json
import sys
from pathlib import Path
pins = dict(row.split("==") for row in Path(sys.argv[1]).read_text().splitlines() if row.strip())
print("from importlib.metadata import version; assert all(version(k)==v for k,v in " + json.dumps(pins) + ".items())")
PYVERS
)"
if [ -z "${EXO_WHEELHOUSE:-}" ] && ! adb -s "$serial" shell "$app/.venv/bin/python -c '$requirement_check'"; then
  "$py" -m pip download --only-binary=:all: --platform manylinux2014_aarch64 --platform manylinux_2_28_aarch64 \
    --python-version "$board_python" -d "$wheels" -r "$root/deploy/unoq/mission_control_requirements.txt"
fi
"$py" - "$root" "$scratch/release.tar.gz" "$wheels" <<'PY'
import sys
import tarfile
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "deploy" / "unoq"))
from bundle_code import bundle_files
root = Path(sys.argv[1])
with tarfile.open(sys.argv[2], "w:gz") as archive:
    for item in bundle_files(root):
        archive.add(root / item, arcname=str(item), recursive=False)
    for wheel in sorted(Path(sys.argv[3]).glob("*.whl")):
        archive.add(wheel, arcname="wheelhouse/" + wheel.name, recursive=False)
    for name in ("places_bengaluru.db",):
        archive.add(root / name, arcname=name, recursive=False)
PY
release="$(adb -s "$serial" shell 'mktemp -d /home/arduino/exo-v2-stage.XXXXXX' | tr -d '\r')"
if ! [[ "$release" =~ ^/home/arduino/exo-v2-stage\.[A-Za-z0-9]+$ ]]; then
  echo "Could not create the staging directory on UNO Q." >&2
  exit 1
fi
adb -s "$serial" push "$scratch/release.tar.gz" "$release/release.tar.gz"
adb -s "$serial" shell "cd '$release' && tar -xzf release.tar.gz && rm release.tar.gz &&
  if [ -d wheelhouse ]; then '$app/.venv/bin/python' -m pip install --no-index --find-links wheelhouse -r deploy/unoq/mission_control_requirements.txt; fi &&
  '$app/.venv/bin/python' -c 'import exo_web, pypdf; assert exo_web.ASSETS.joinpath(\"index.html\").is_file()' &&
  '$app/.venv/bin/python' unoq_app.py --check --web-port 8765 --database places_bengaluru.db \
    --model '$app/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf' \
    --llama-server /home/arduino/llama.cpp/build/bin/llama-server &&
  SURVIVEX_MODEL='$app/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf' '$app/.venv/bin/python' deploy/unoq/check_assets.py"
echo "Host release staged. Activate over USB, with a single sudo prompt:"
echo "adb -s $serial shell -t 'sudo bash $release/deploy/unoq/activate_host_v2.sh'"

if [[ "$activate" == --activate ]]; then
  adb -s "$serial" shell -t "sudo bash '$release/deploy/unoq/activate_host_v2.sh'"
fi
