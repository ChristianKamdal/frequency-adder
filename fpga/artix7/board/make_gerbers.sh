#!/bin/bash
# Replaced by make_fab.sh (2026-12-13): fab package (Gerber X2, drills, IPC-D-356A, notes) + assembly package.
exec "$(dirname "$0")/make_fab.sh" "$@"
