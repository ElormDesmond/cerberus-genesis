#!/usr/bin/env bash
# Installs the Cerberus device-activation listener as a systemd --user service so
# it starts on login and auto-launches Genesis whenever you connect a mic/headset.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # .../cerberus
VENV_PY="$PROJECT_DIR/venv/bin/python"
WATCH="$PROJECT_DIR/system/device_watch.py"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT="$UNIT_DIR/cerberus-listener.service"

[ -x "$VENV_PY" ] || { echo "ERROR: venv python missing: $VENV_PY"; exit 1; }
[ -f "$WATCH" ]   || { echo "ERROR: watcher missing: $WATCH"; exit 1; }

mkdir -p "$UNIT_DIR"
cat > "$UNIT" <<EOF
[Unit]
Description=Cerberus Genesis — voice auto-activation on audio-device connect
After=graphical-session.target pipewire.service wireplumber.service
Wants=pipewire.service

[Service]
Type=simple
ExecStart="$VENV_PY" "$WATCH"
Restart=on-failure
RestartSec=5
PassEnvironment=DISPLAY WAYLAND_DISPLAY XAUTHORITY

[Install]
WantedBy=default.target
EOF

# Make the display available to user services launched headlessly.
systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XAUTHORITY 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable --now cerberus-listener.service

echo "✓ Installed and started cerberus-listener.service"
echo "  Logs:    $PROJECT_DIR/cerberus_listener.log"
echo "  Status:  systemctl --user status cerberus-listener.service"
echo "  Stop:    systemctl --user disable --now cerberus-listener.service"
