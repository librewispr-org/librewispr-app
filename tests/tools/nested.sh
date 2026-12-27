#!/usr/bin/env bash
# Runs a command on a hidden, throwaway X display, so synthetic keys never reach the real desktop.
# SOTTO_TEST_WM: another window manager than Metacity, such as "muffin --x11 --sm-disable", Cinnamon's.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
size=${SOTTO_TEST_SCREEN:-1280x860}
exec 3< <(exec "$here/../../.venv/bin/python" "$here/hidden_parent.py" "$size")
parent=$! wm= x= home=
trap 'set +e; [ -z "$wm" ] || kill -- -$wm 2>/dev/null; kill $x $parent 2>/dev/null; [ -z "$home" ] || rm -rf "$home"; true' EXIT  # the window manager's whole group: its message bus would stay behind
read -r id <&3
# A display that nobody has, because several of these may run at the same time. Two on the same one would get each other's keys.
for n in ${SOTTO_TEST_DISPLAY:-$(shuf -i 100-699 -n 20)}; do
  Xephyr ":$n" -parent "$id" +extension GLX -ac -br -noreset >/dev/null 2>&1 &
  x=$!
  for _ in $(seq 80); do
    [ "$(cat "/tmp/.X$n-lock" 2>/dev/null | tr -d ' ')" = "$x" ] && [ -S "/tmp/.X11-unix/X$n" ] && break 2
    kill -0 $x 2>/dev/null || break
    sleep 0.1
  done
  kill $x 2>/dev/null || true; x=
done
[ -n "$x" ] || { echo "nested.sh: no hidden display could be started" >&2; exit 1; }
sleep 0.3
if [ -n "${SOTTO_TEST_WM:-}" ]; then
  home=$(mktemp -d "${TMPDIR:-/tmp}/sotto-wm-XXXX")
  HOME=$home XDG_CONFIG_HOME=$home/config DISPLAY=:$n setsid dbus-run-session $SOTTO_TEST_WM >/dev/null 2>&1 &
  wm=$!
  sleep 4
else
  DISPLAY=:$n setsid dbus-run-session metacity --sm-disable >/dev/null 2>&1 &
  wm=$!
  sleep 0.7
fi
DISPLAY=:$n "$@"
