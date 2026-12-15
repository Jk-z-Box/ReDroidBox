#!/bin/sh
set -eu
export ANDROID_SERIAL=redroid:5555
adb start-server
(
  while :; do
    if ! adb -s "$ANDROID_SERIAL" get-state 2>/dev/null | grep -qx device; then
      timeout 8 adb connect "$ANDROID_SERIAL" || true
    fi
    sleep 10
  done
) &
exec /farm -no-gui -listen 0.0.0.0:8080 -data-dir /state
