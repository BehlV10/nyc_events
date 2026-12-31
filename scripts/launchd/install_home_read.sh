#!/bin/sh
# Install the one Mac job for both sites: two clones + a launchd agent. Safe to re-run. Deletes nothing.
#   install_home_read.sh                 install it next to the three older snapshot jobs
#   install_home_read.sh --replace-old   also switch those three off (undo: launchctl enable, then bootstrap)
set -e
DIR="$HOME/Library/Application Support/home-read"
AGENTS="$HOME/Library/LaunchAgents"
LABEL=com.nycfunevents.home-read
ME="gui/$(id -u)"
HERE="$(cd "$(dirname "$0")" && pwd)"
if [ ! -x "$HOME/sites-ops/.venv/bin/python" ]; then
  echo "Missing ~/sites-ops/.venv/bin/python, which reads the calendars. Nothing installed." >&2
  exit 1
fi
mkdir -p "$DIR" "$AGENTS"
for name in nyc_events boston_events; do
  repo="$DIR/$name"
  if [ ! -d "$repo/.git" ]; then
    git clone -q --filter=blob:none --single-branch -b main "git@github.com:BehlV10/$name.git" "$repo"
  fi
  # Without a set identity git guesses one from the hostname, and can fail: read but never pushed.
  git -C "$repo" config user.name >/dev/null || git -C "$repo" config user.name "$(git config user.name || id -F 2>/dev/null || whoami)"
  git -C "$repo" config user.email >/dev/null || git -C "$repo" config user.email "$(git config user.email || echo "$(whoami)@users.noreply.github.com")"
done
if [ "$1" = "--replace-old" ]; then
  for old in com.nycfunevents.posh-snapshot com.nycfunevents.sf-home-snapshot com.wickedbostonevents.posh-snapshot; do
    launchctl bootout "$ME/$old" 2>/dev/null || true
    launchctl disable "$ME/$old"
    echo "Switched off $old"
  done
fi
cp "$HERE/$LABEL.plist" "$AGENTS/$LABEL.plist"
launchctl bootout "$ME/$LABEL" 2>/dev/null || true
launchctl enable "$ME/$LABEL"
launchctl bootstrap "$ME" "$AGENTS/$LABEL.plist"
echo "Installed and started. Runs daily at 13:15 and at login. Log: /tmp/nycfunevents-home-read.out"
