#!/usr/bin/env bash
# Kokpit for Linux: asks the server address once, then opens it in an app window.
#   kokpit.sh                     open
#   kokpit.sh --change [--owner]  choose another server (--owner opens the control room instead of the member page)
#   kokpit.sh --install           add "Kokpit" to the applications menu
set -euo pipefail
saved="${XDG_CONFIG_HOME:-$HOME/.config}/kokpit-hub/address"

if [[ "${1:-}" == "--install" ]]; then
    apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    mkdir -p "$apps"
    printf '[Desktop Entry]\nType=Application\nName=Kokpit\nExec="%s"\nTerminal=false\nCategories=Utility;\n' \
        "$(realpath "$0")" > "$apps/kokpit-hub.desktop"
    echo "$apps/kokpit-hub.desktop"
    exit 0
fi

address=""
[[ -f "$saved" ]] && address="$(< "$saved")"
if [[ -z "$address" || "${1:-}" == "--change" ]]; then
    if [[ -t 0 ]]; then
        read -rp "Address of your Kokpit Hub server: " address
    else
        address="$(zenity --entry --title=Kokpit --text="Address of your Kokpit Hub server")"
    fi
    [[ "$address" == *://* ]] || address="https://$address"
    refuse() { echo "Enter an https address (plain http only on your local network)." >&2; exit 1; }
    [[ "$address" =~ ^(https?)://([^/?#@[:space:]]+)(/[^[:space:]]*)?$ ]] || refuse
    scheme="${BASH_REMATCH[1]}" authority="${BASH_REMATCH[2]}"
    if [[ "$scheme" == http && "$authority" != "[::1]"* ]]; then
        host="${authority%%:*}"
        private='^((10|127)(\.[0-9]{1,3}){3}|192\.168(\.[0-9]{1,3}){2}|172\.(1[6-9]|2[0-9]|3[01])(\.[0-9]{1,3}){2}|100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])(\.[0-9]{1,3}){2})$'
        [[ "$host" =~ $private || "$host" != *.* || "$host" == *.local || "$host" == *.ts.net ]] || refuse
    fi
    path="/kokpit/"
    [[ "${2:-}" == "--owner" ]] && path="/"
    address="$scheme://$authority$path"
    mkdir -p "$(dirname "$saved")"
    printf '%s\n' "$address" > "$saved"
fi

for browser in chromium chromium-browser google-chrome microsoft-edge brave-browser; do
    if command -v "$browser" > /dev/null; then
        exec "$browser" "--app=$address"
    fi
done
exec xdg-open "$address"
