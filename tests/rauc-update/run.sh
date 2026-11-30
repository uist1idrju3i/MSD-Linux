#!/bin/sh
set -eu
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
python3 "$ROOT/tests/rauc-update/run.py"
exec python3 "$ROOT/tests/rauc-update/transport.py"
