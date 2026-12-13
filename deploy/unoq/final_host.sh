#!/bin/bash
# Run as arduino. Only systemd operations require sudo.
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")"
stage=$PWD
app=/home/arduino/survive-x-exo-v2
service=exo-v2.service
mode=${1:-none}
exec 9> "$stage/install.lock"
flock -n 9 || exit 1
[[ $(id -un) == arduino && $(systemctl show "$service" -p WorkingDirectory --value) == "$app" ]]
[[ ! -L "$app" && -w "$app" && -w "$app/mission_control" ]]
check_health(){
  systemctl is-active --quiet arduino-router.service &&
  systemctl is-active --quiet "$service" &&
  curl --max-time 3 -fsS http://127.0.0.1:8765/ >/dev/null
}
wait_health(){
  local i pid
  for i in {1..30}; do
    if check_health 2>/dev/null; then
      pid=$(systemctl show "$service" -p MainPID --value)
      sleep 5
      check_health && [[ $pid != 0 && $pid == "$(systemctl show "$service" -p MainPID --value)" ]] && return 0
    fi
    sleep 1
  done
  return 1
}
stopped(){
  [[ $(systemctl show "$service" -p ActiveState --value) == inactive &&
     $(systemctl show "$service" -p MainPID --value) == 0 ]]
}
stop_app(){
  sudo -n systemctl stop "$service" && stopped
}
restore(){
  stopped || return 1
  (cd "$backup" && sha256sum --quiet -c backup.sha) || return 1
  while read -r file; do
    cp -p "$backup/original/$file" "$app/$file" || return 1
  done < "$backup/old"
  while read -r file; do
    if [[ -e "$app/$file" ]]; then
      mkdir -p "$backup/removed/$(dirname "$file")" || return 1
      mv "$app/$file" "$backup/removed/$file" || return 1
    fi
  done < "$backup/new"
  (cd "$app" && sha256sum --quiet -c "$stage/production.sha")
}
case "$mode" in
 activate)
  bash "$stage/preflight_host.sh"
  tmp=$(mktemp -d "$stage/candidate.XXXXXX")
  tar xf runtime.tar -C "$tmp"
  (cd "$tmp" && sha256sum --quiet -c ../runtime.sha)
  backup=$(mktemp -d "$stage/recovery.XXXXXXXX")
  echo "Recovery: $backup"
  mkdir "$backup/original"
  cp added "$backup/new"
  awk '{print $2}' runtime.sha | grep -vxFf added > "$backup/old"
  while read -r file; do
    [[ -f "$app/$file" && ! -L "$app/$file" && -w "$app/$file" ]]
    mkdir -p "$backup/original/$(dirname "$file")"
    cp -p "$app/$file" "$backup/original/$file"
  done < "$backup/old"
  cp runtime.sha world.asset "$backup/"
  (cd "$backup"; sha256sum old new runtime.sha world.asset >backup.sha; find original -type f -exec sha256sum {} + >>backup.sha)
  ;;
 rollback)
  [[ ${2:-} =~ ^recovery\.[A-Za-z0-9]{8}$ ]]
  backup="$stage/$2"
  (cd "$backup"; sha256sum --quiet -c backup.sha)
  [[ ! -e "$backup/restored" && -f "$backup/installing" ]]
  if [[ -e "$backup/installed" ]]; then
    (cd "$app"; sha256sum --quiet -c "$backup/runtime.sha"; sha256sum --quiet -c "$backup/world.asset")
  fi
  ;;
 *) exit 2 ;;
esac
[[ -z $(systemctl list-jobs --no-legend --no-pager | grep -E 'exo-v2|arduino-router' || :) ]]
sudo -v
dirty=0
recover(){
  trap - EXIT
  echo "Deployment failed. Recovery directory $backup" >&2
  if (( dirty )); then
    if ! stopped; then stop_app || exit 1; fi
    restore || exit 1
    touch "$backup/restored"
  fi
  sudo -n systemctl start "$service" && wait_health
  exit 1
}
trap recover EXIT
stop_app
if [[ $mode == activate ]]; then
  (cd "$app" && sha256sum --quiet -c "$stage/production.sha")
  touch "$backup/installing"
  dirty=1
  while read -r hash file; do cp "$tmp/$file" "$app/$file"; done <runtime.sha
  for file in places_world.db places_world.grid; do
    cp --reflink=auto "$stage/$file" "$app/$file"
    chmod 444 "$app/$file"
  done
  (cd "$app"; sha256sum --quiet -c "$stage/runtime.sha"; sha256sum --quiet -c "$stage/world.asset")
else
  trap - EXIT
  restore
  touch "$backup/restored"
fi
sudo -n systemctl start "$service"
wait_health
if [[ $mode == activate ]]; then touch "$backup/installed"; fi
trap - EXIT
echo "$mode complete. Router and application active. Recovery $backup"
