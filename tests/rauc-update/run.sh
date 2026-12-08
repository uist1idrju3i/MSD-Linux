#!/bin/sh
set -eu
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
python3 "$ROOT/tests/rauc-update/time-state.py"
python3 "$ROOT/tests/rauc-update/lifecycle.py"
python3 "$ROOT/tests/rauc-update/run.py"
python3 "$ROOT/tests/rauc-update/size.py"
python3 "$ROOT/tests/rauc-update/streaming-qemu.py"
python3 "$ROOT/tests/rauc-update/streaming-matrix.py"
exec python3 "$ROOT/tests/rauc-update/transport.py"
