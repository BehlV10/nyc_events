#!/bin/sh
# Install the twice-weekly Posh snapshot job: a dedicated clone + a launchd agent. Safe to re-run.
set -e
DIR="$HOME/Library/Application Support/nycfunevents"
REPO="$DIR/posh-repo"
PLIST="$HOME/Library/LaunchAgents/com.nycfunevents.posh-snapshot.plist"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$DIR" "$HOME/Library/LaunchAgents"
if [ ! -d "$REPO/.git" ]; then
  git clone -q --filter=blob:none --single-branch -b main git@github.com:BehlV10/nyc_events.git "$REPO"
fi
cp "$HERE/com.nycfunevents.posh-snapshot.plist" "$PLIST"
launchctl bootout "gui/$(id -u)/com.nycfunevents.posh-snapshot" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed. Runs Mondays and Thursdays at 12:30. Run now: launchctl kickstart gui/$(id -u)/com.nycfunevents.posh-snapshot"
