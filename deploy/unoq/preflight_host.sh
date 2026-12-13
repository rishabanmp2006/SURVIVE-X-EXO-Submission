#!/bin/bash
# Run as arduino. Only systemd operations require sudo.
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")"
stage=$PWD
app=/home/arduino/survive-x-exo-v2
service=exo-v2.service
[[ $(id -un) == arduino && $(systemctl show "$service" -p WorkingDirectory --value) == "$app" ]]
[[ ! -L "$app" && -w "$app" && -w "$app/mission_control" ]]
check_health(){
  systemctl is-active --quiet arduino-router.service &&
  systemctl is-active --quiet "$service" &&
  curl --max-time 3 -fsS http://127.0.0.1:8765/ >/dev/null
}
  sha256sum --quiet -c SHA256SUMS
  sha256sum --quiet -c world.asset
  (cd "$app" && sha256sum --quiet -c "$stage/production.sha" && sha256sum --quiet -c "$stage/dependencies.sha")
  while read -r file; do [[ ! -e "$app/$file" && ! -L "$app/$file" ]]; done < added
  [[ $(df --output=avail -B1 "$app" | tail -1) -gt 3400000000 ]]
  tmp=$(mktemp -d "$stage/preflight.XXXXXX")
  echo "Verified files in $tmp"
  tar xf runtime.tar -C "$tmp"
  (cd "$tmp" && sha256sum --quiet -c ../runtime.sha &&
     PYTHONPATH="$app" "$app/.venv/bin/python" -B -c 'import app,exo_training,exo_builder,pypdf,fastapi,json,exo_reference
exo_builder.validate(json.load(open("../LUNA-07.json")))
assert exo_reference.library()
from global_places import Gazetteer
g=Gazetteer("../places_world.db")
assert g.search("Tokyo") and g.nearby(35.68,139.69,5)
g.close()')
  test -x "$HOME/llama.cpp/build/bin/llama-server" || test -x "$HOME/survivex/bin/llama-server"
  check_health
  echo "Preflight passed"
