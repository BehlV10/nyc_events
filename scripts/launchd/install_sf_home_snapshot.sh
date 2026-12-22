#!/bin/sh
# Install the twice-weekly SF home snapshot job: a dedicated clone + a launchd agent. Safe to re-run.
set -e
DIR="$HOME/Library/Application Support/nycfunevents"
REPO="$DIR/sf-home-repo"
PLIST="$HOME/Library/LaunchAgents/com.nycfunevents.sf-home-snapshot.plist"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$DIR" "$HOME/Library/LaunchAgents"
if [ ! -d "$REPO/.git" ]; then
  git clone -q --filter=blob:none --single-branch -b main git@github.com:BehlV10/nyc_events.git "$REPO"
fi
# The job commits from this clone. Without a set identity git guesses one from the hostname, and the
# guess fails once the hostname has no domain ("MacBookPro"): the snapshot is fetched but never pushed.
git -C "$REPO" config user.name >/dev/null || git -C "$REPO" config user.name "$(git config user.name || id -F 2>/dev/null || whoami)"
git -C "$REPO" config user.email >/dev/null || git -C "$REPO" config user.email "$(git config user.email || echo "$(whoami)@users.noreply.github.com")"
cp "$HERE/com.nycfunevents.sf-home-snapshot.plist" "$PLIST"
launchctl bootout "gui/$(id -u)/com.nycfunevents.sf-home-snapshot" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed. Runs Mondays and Thursdays at 12:45. Run now: launchctl kickstart gui/$(id -u)/com.nycfunevents.sf-home-snapshot"
