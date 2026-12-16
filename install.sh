#!/bin/sh
# super-wrapped (all-time-wrapped) installer for macOS (and Linux).
#
#   curl -LsSf https://raw.githubusercontent.com/erikkobler/all-time-wrapped/main/install.sh | sh
#
# Installs uv (https://docs.astral.sh/uv/, brings its own Python), installs all-time-wrapped
# with it, prepares a browser for the Spotify login, puts a start shortcut on the desktop
# and starts the app. Run the same line again to update.
set -e

REF="${ATW_REF:-main}"
SRC="https://github.com/erikkobler/all-time-wrapped/archive/refs/heads/${REF}.zip"

echo "==> super-wrapped: installing (this takes a minute or two the first time)"
if ! command -v uv >/dev/null 2>&1; then
  PATH="$HOME/.local/bin:$PATH"
  if ! command -v uv >/dev/null 2>&1; then
    echo "==> Installing uv"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    PATH="$HOME/.local/bin:$PATH"
  fi
fi

# a copy that is still running would keep showing the old version
pkill -f "all-time-wrapped web" 2>/dev/null || true
pkill -f "all_time_wrapped.cli web" 2>/dev/null || true

uv tool install --python 3.12 --force --reinstall --refresh "all-time-wrapped @ ${SRC}"
BIN="$(uv tool dir --bin)"
uv tool update-shell >/dev/null 2>&1 || true

echo "==> Preparing the browser for the Spotify login"
"$BIN/all-time-wrapped" setup-browser
"$BIN/all-time-wrapped" shortcut

echo "==> Done. Next time, double-click 'super-wrapped' on your desktop."
echo "==> Starting super-wrapped now (keep this window open; close it to stop the app)"
"$BIN/all-time-wrapped" web
