#!/bin/bash
# Run as arduino. Only service management and the local SWD tool require sudo.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
stage=$PWD
app=/home/arduino/survive-x-exo-v2
backup=/home/arduino/exo-rollback-${stage##*/}
loader=/home/arduino/.arduino15/packages/arduino/hardware/zephyr/1.1.0/firmwares/zephyr-arduino_uno_q_stm32u585xx.elf
image=$stage/unoq_sketch.ino.elf-zsk.bin
old=/home/arduino/exo_backup_hw_stabilize/mcu_before_hw_update.bin
[[ $(id -un) == arduino && $stage =~ ^/home/arduino/stable-[0-9a-f]{12}$ ]]
[[ $(sha256sum SHA256SUMS | cut -c1-12) == "${stage##*-}" ]]
sha256sum -c --quiet SHA256SUMS
echo "ab51400731a80083979143dc764f1039c3d37853629108cbb77f958ee1a76960  $loader" | sha256sum -c -
echo "db865a2e2849264409d3c9d7d6cfd03ffa814dce30ca31329f2604b0088fcd16  $old" | sha256sum -c -
[[ $(systemctl show exo-v2 -p WorkingDirectory --value) == "$app" ]]
[[ -x /opt/openocd/bin/openocd && -f /opt/openocd/share/openocd/scripts/target/swj-dp.tcl ]]
(cd "$app"; sha256sum -c --quiet "$stage/ASSETS.sha256")
(cd files; "$app/.venv/bin/python" -B -c 'import unoq_app, handheld, unoq_bridge, exo_aegis, exo_odyssey, exo_web')
sha256sum "$image"
mode=${1:-check}
units=(exo-v2.service arduino-router-serial.path arduino-router-serial.service arduino-router.service)
# Validate script resolution without init, target access or a reset.
/opt/openocd/bin/openocd -s /opt/openocd -s /opt/openocd/share/openocd/scripts \
  -f /opt/openocd/openocd_gpiod.cfg -c shutdown
exec 9>"$stage/.activation.lock"
flock -n 9 || { echo "Another activation is in progress"; exit 1; }
systemctl show "${units[@]}" -p Id -p ActiveState -p Job
[[ $mode != check ]] || exit 0
[[ $mode == activate || $mode == rollback ]]
ocd() {
  sudo -n /opt/openocd/bin/openocd -s /opt/openocd -s /opt/openocd/share/openocd/scripts \
    -c 'gdb_port disabled; tcl_port disabled; telnet_port disabled' -f /opt/openocd/openocd_gpiod.cfg "$@"
}
program() {
  ocd -c "set filename0 $loader" -c "set filename1 $1" -f "$stage/spi16_app_only.cfg"
}
restore() {
  (cd "$backup"; sha256sum -c --quiet rollback.sha256)
  [[ $(stat -c %s "$backup/application.bin") == 786432 ]]
  program "$backup/application.bin"
  cp -a "$backup/files/." "$app/"
  while IFS= read -r f; do
    [[ ! -f "$app/$f" ]] || mv "$app/$f" "$backup/added/${f//\//_}"
  done < "$backup/new"
  (cd "$app"; sha256sum -c --quiet "$backup/host-before.sha256")
}
no_jobs() {
  local jobs
  jobs=$(systemctl list-jobs --no-legend --no-pager)
  if grep -Eq '(exo-v2|arduino-router(-serial)?)\.(service|path)' <<<"$jobs"; then
    echo "Pending EXO/router transaction, aborting"
    return 1
  fi
}
assert_stopped() {
  local unit state
  no_jobs
  for unit in "${units[@]}"; do
    state=$(systemctl show "$unit" -p ActiveState --value)
    [[ $state == inactive || $state == failed ]] || { echo "$unit still $state"; return 1; }
  done
}
start_services() {
  local unit failed=0
  for unit in arduino-router.service arduino-router-serial.service arduino-router-serial.path exo-v2.service; do
    sudo -n systemctl start "$unit" || failed=1
  done
  return "$failed"
}
if [[ $mode == activate ]]; then
  [[ ! -e $backup ]] || { echo "Snapshot path exists, inspect before proceeding"; exit 1; }
  [[ $(df --output=avail -k "$app" | tail -1) -gt 131072 ]]
  # This board normally runs all four units. Avoid changing a custom service state.
  for unit in "${units[@]}"; do systemctl is-active --quiet "$unit"; done
else
  (cd "$backup"; sha256sum -c --quiet rollback.sha256)
fi
sudo -v
no_jobs
trap 'start_services' EXIT
# The PathExists watcher immediately restarts the proxy, which Requires the router.
# Stop it first. Never mask/disable units or change the UART configuration.
for unit in "${units[@]}"; do
  echo "Stopping $unit"
  sudo -n systemctl stop "$unit"
done
assert_stopped
if [[ $mode == rollback ]]; then
  restore
  exit 0
fi
mkdir -m700 "$backup"
mkdir "$backup/files" "$backup/added"
touch "$backup/new" "$backup/host-before.sha256"
systemctl cat "${units[@]}" > "$backup/services.txt"
# Snapshot all changed paths and mutable state separately. Rollback leaves later mission data intact.
(cd "$app"
 tar -czf "$backup/state.tgz" calibration data exo_pin.json waypoints.json ./*.sqlite*
 while read -r hash f; do
   [[ ! -L $f ]]
   if [[ -f $f ]]; then
     cp -a --parents "$f" "$backup/files/"
     sha256sum "$f" >> "$backup/host-before.sha256"
   else
     echo "$f" >> "$backup/new"
   fi
 done < "$stage/files/HOST.sha256")
assert_stopped
ocd -c 'reset_config srst_only srst_nogate srst_push_pull connect_assert_srst' \
    -c "init; reset halt; flash verify_image $loader; dump_image $backup/application.bin 0x08100000 0xc0000; verify_image $backup/application.bin 0x08100000 bin; reset run; shutdown"
sudo -n chown arduino:arduino "$backup/application.bin"
[[ $(stat -c %s "$backup/application.bin") == 786432 ]]
(cd "$backup"; find . -type f ! -name rollback.sha256 -exec sha256sum {} + > rollback.sha256; sha256sum -c --quiet rollback.sha256)
echo "Snapshot verified at $backup"
assert_stopped
# Only write if the flash bytes actually differ. On failure retain the snapshot
# for explicit rollback. A timeout must never trigger a second flash attempt.
if cmp -n "$(stat -c %s "$image")" "$image" "$backup/application.bin"; then
  echo "Application already matches the packaged image"
else
  program "$image"
fi
(cd "$app"
 while read -r hash f; do
   mkdir -p "$(dirname "$f")"
   install -m 0644 "$stage/files/$f" "$f.exo-next"
   mv -f "$f.exo-next" "$f"
 done < "$stage/files/HOST.sha256"
 sha256sum -c --quiet "$stage/files/HOST.sha256")
start_services
trap - EXIT
"$app/.venv/bin/python" -B verify_stable.py 30
(cd "$app"; sha256sum -c --quiet "$stage/files/HOST.sha256")
echo "Host and MCU compatibility checked. Physical acceptance still required."
