#!/bin/sh
set -eu
python3 "$(dirname "$0")/process-scope.py"
python3 "$(dirname "$0")/health-stress.py"
exec python3 "$(dirname "$0")/run.py"
