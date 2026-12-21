#!/usr/bin/env bash
# shellcheck disable=SC2016  # printf templates: $* / $(pwd) / $PATH expand later, in the generated scripts
# Starts nv-console-bridge the way Nautilus does: D-Bus activation of org.gnome.Console,
# then org.freedesktop.Application.Open/Activate. A fake kitty records what it was asked to do.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
PY="$(for p in python3 python3.12 python3.13; do command -v $p >/dev/null && $p -c 'import gi' 2>/dev/null && command -v $p && break; done)"
mkdir -p "$T/bin" "$T/data/dbus-1/services" "$T/dir with space"
printf '#!/bin/sh\necho "kitty $* | cwd=$(pwd)" >> "%s/log"\n' "$T" > "$T/bin/kitty"; chmod +x "$T/bin/kitty"
printf '#!/bin/sh\nexport PATH="%s/bin:$PATH" HOME="%s"\nexec "%s" "%s/bin/nv-console-bridge"\n' "$T" "$T" "$PY" "$REPO" > "$T/wrap"; chmod +x "$T/wrap"
HOME="$T" XDG_DATA_HOME="$T/data" python3 -c "
import sys; sys.path.insert(0, '$REPO/share/lib'); import nvcore as nv
p = nv.Paths.from_env(); t = nv.gen_console_service(nv.DEFAULTS, p).replace(str(p.bin / 'nv-console-bridge'), '$T/wrap')
open(p.target('console_service'), 'w').write(t)"
XDG_DATA_DIRS="$T/data:/usr/share" dbus-run-session -- bash -c "
  call() { gdbus call --session --dest org.gnome.Console --object-path /org/gnome/Console --method org.freedesktop.Application.\$1 \"\${@:2}\" >/dev/null; }
  gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.ListActivatableNames | grep -q \"'org.gnome.Console'\"
  call Open \"['file://$T/dir%20with%20space']\" '{}'
  call Open \"['sftp://host/x']\" '{}'
  call Activate '{}'
  sleep 1" 2>/dev/null
fail=0
check() { if grep -qF -- "$1" "$T/log"; then echo "ok   $2"; else echo "FAIL $2"; fail=1; fi; }
check "kitty --directory $T/dir with space | cwd=$T/dir with space" "Open(folder with spaces) → kitty in that folder"
if [[ $(grep -c "kitty --directory $T |" "$T/log") -eq 2 ]]; then echo "ok   non-local URI and Activate → kitty in ~"
else echo "FAIL home fallbacks"; cat "$T/log"; fail=1; fi
exit $fail
