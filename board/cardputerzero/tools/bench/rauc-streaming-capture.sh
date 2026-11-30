#!/bin/sh
set -eu
exec 9>&-
original=${MSD_STREAMING_ORIGINAL_PROGRESS:-/usr/libexec/msd/streaming-original-progress}
if [ "${MSD_STREAMING_ADAPTIVE:-0}" != 1 ] || [ "$5" != 1 ]; then
	exec sh "$original" "$@"
fi
code=0
sh "$original" "$@" || code=$?
cat "$1" "${1%/*}/stage.err" >> "${MSD_STREAMING_CAPTURE_DIR:-/run/streaming-meter}/adaptive.log"
exit "$code"
