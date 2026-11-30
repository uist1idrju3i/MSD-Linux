#!/bin/sh
set -eu
python3 "$(dirname "$0")/process-scope.py"
exec python3 "$(dirname "$0")/run.py"
