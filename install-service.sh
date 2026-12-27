#!/bin/sh
set -eu
cd "$HOME/Projects/the-projectionist"
test -x .venv/bin/python && test -s .env || { echo 'Set up .venv and .env first.'; exit 1; }
unit=the-projectionist.service
dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$dir"
install -m 644 "$unit" "$dir/$unit"
systemctl --user daemon-reload
systemctl --user enable --now "$unit"
systemctl --user is-active "$unit"
