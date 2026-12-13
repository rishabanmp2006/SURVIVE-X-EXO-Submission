#!/usr/bin/env bash
# Enable a password-protected local access point, or return to the saved Wi-Fi.
set -euo pipefail
profile='EXO Mission Control AP'
interface="${EXO_WIFI_INTERFACE:-wlan0}"
prior="${XDG_STATE_HOME:-$HOME/.local/state}/survivex-exo/wifi-previous"

case "${1:-status}" in
  start)
    if [ "$(nmcli -g WIFI-PROPERTIES.AP device show "$interface")" != yes ]; then
      echo "The current driver does not report access point capability." >&2
      exit 1
    fi
    if ! nmcli -g connection.id connection show "$profile" >/dev/null 2>&1; then
      password="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
      nmcli connection add type wifi ifname "$interface" con-name "$profile" ssid SURVIVE-X-EXO \
        connection.autoconnect no 802-11-wireless.mode ap 802-11-wireless.band bg \
        802-11-wireless-security.key-mgmt wpa-psk 802-11-wireless-security.proto rsn \
        802-11-wireless-security.psk "$password" ipv4.method shared ipv6.method disabled >/dev/null
      unset password
    fi
    active="$(nmcli -g GENERAL.CON-UUID device show "$interface")"
    own="$(nmcli -g connection.uuid connection show "$profile")"
    if [ "$active" != "$own" ]; then
      umask 077
      mkdir -p "$(dirname "$prior")"
      printf '%s\n' "$active" >"$prior"
      if ! nmcli --wait 20 connection up uuid "$own" ifname "$interface" >/dev/null; then
        "$0" stop
        exit 1
      fi
    fi
    "$0" status
    ;;
  stop)
    active="$(nmcli -g GENERAL.CONNECTION device show "$interface")"
    if [ "$active" = "$profile" ]; then
      nmcli --wait 10 connection down "$profile" >/dev/null
    fi
    if [ -s "$prior" ]; then
      previous="$(cat "$prior")"
      if [[ "$previous" =~ ^[0-9a-f-]{36}$ ]]; then
        nmcli --wait 25 connection up uuid "$previous" ifname "$interface" >/dev/null
      fi
      rm -f "$prior"
    fi
    "$0" status
    ;;
  status)
    active="$(nmcli -g GENERAL.CONNECTION device show "$interface")"
    address="$(nmcli -g IP4.ADDRESS device show "$interface" | head -n 1)"
    printf 'Wi-Fi profile: %s\n' "$active"
    if [ -n "$address" ]; then printf 'Dashboard: http://%s:8765\n' "${address%/*}"; fi
    ;;
  credentials)
    printf 'SSID: SURVIVE-X-EXO\nPassword: '
    nmcli --show-secrets -g 802-11-wireless-security.psk connection show "$profile"
    ;;
  *)
    echo "Usage: $0 {start|stop|status|credentials}" >&2
    exit 2
    ;;
esac
