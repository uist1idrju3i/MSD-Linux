#!/bin/sh
set -eu
python3 "$(dirname "$0")/run.py" "$@"
exec python3 "$(dirname "$0")/anchor.py" "$@"
