#!/bin/bash
# Keep the dashboard running in the background: macOS starts it when you log in and restarts it if it stops.
# Then just open http://localhost:8000 (or the iPad link) whenever you want.
#
#   ./autostart.sh install     start it now and at every login
#   ./autostart.sh restart     load new code after server.py or the other .py files change
#   ./autostart.sh status      is it running?
#   ./autostart.sh logs        what it's printing (Ctrl+C to stop watching)
#   ./autostart.sh uninstall   stop it and remove it
set -e
LABEL="com.f1telemetry.dashboard"
DIR="$(cd "$(dirname "$0")" && pwd)"              # .../03_ps5_telemetry/dashboard
PROJECT="$(dirname "$DIR")"                        # .../03_ps5_telemetry (laps/ lives here)
PYTHON="$(dirname "$PROJECT")/.venv/bin/python"    # the project's venv
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/f1-dashboard.log"
TARGET="gui/$(id -u)"

case "$1" in
  install)
    [ -x "$PYTHON" ] || { echo "No Python found at $PYTHON (create the .venv first)."; exit 1; }
    mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PYTHON</string>
    <string>-u</string>
    <string>$DIR/server.py</string>
  </array>
  <key>WorkingDirectory</key><string>$PROJECT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF
    launchctl bootout "$TARGET/$LABEL" 2>/dev/null || true      # replace an older copy
    launchctl bootstrap "$TARGET" "$PLIST"
    echo "Installed: the dashboard runs in the background and starts at every login."
    echo "Open http://localhost:8000   ·   logs: ./autostart.sh logs"
    ;;
  uninstall)
    launchctl bootout "$TARGET/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Removed: the dashboard no longer runs in the background."
    ;;
  restart)
    launchctl kickstart -k "$TARGET/$LABEL" && echo "Restarted with the latest code."
    ;;
  status)
    if launchctl print "$TARGET/$LABEL" >/dev/null 2>&1; then
      launchctl print "$TARGET/$LABEL" | grep -E "^\s*(state|pid|last exit code) =" || true
    else
      echo "Not installed."
    fi
    ;;
  logs)
    tail -n 40 -f "$LOG"
    ;;
  *)
    echo "Usage: ./autostart.sh install | restart | status | logs | uninstall"
    exit 1
    ;;
esac
