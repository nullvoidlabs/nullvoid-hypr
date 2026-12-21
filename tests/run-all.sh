#!/usr/bin/env bash
# Run every check. Needs: lua5.4, python3 + pytest, shellcheck.
# Optional: a Hyprland binary for the end-to-end sandbox test and --verify-config.
#   tests/run-all.sh [HYPRLAND_BIN]
set -Eeuo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
HYPR="${1:-$(command -v Hyprland || true)}"
step() { printf '\n\033[36m== %s\033[0m\n' "$*"; }

step "shellcheck"
shellcheck -x install.sh share/restore.sh tests/*.sh && echo "clean"

step "python static checks"
python3 -m py_compile share/lib/*.py
python3 -c "import ast; [ast.parse(open(f).read(), f) for f in ['bin/nvctl', 'bin/nv-settings', 'bin/nv-panel', 'bin/nv-console-bridge']]" && echo "ok"

step "unit tests"
python3 -m pytest -q tests/test_nvcore.py tests/test_sync.py tests/test_record.py

if python3 -c 'import gi; gi.require_version("Adw", "1")' 2>/dev/null && command -v Xvfb >/dev/null; then
    step "settings app (Xvfb): widget wiring + display page"
    Xvfb :93 -screen 0 1100x900x24 >/dev/null 2>&1 & XVFB=$!
    DISPLAY=:93 GDK_BACKEND=x11 NO_AT_BRIDGE=1 dbus-run-session -- python3 tests/gui_wiring_test.py | grep -E '^(ok|FAIL)'
    DISPLAY=:93 GDK_BACKEND=x11 NO_AT_BRIDGE=1 dbus-run-session -- python3 tests/gui_display_test.py | grep -E '^(ok|FAIL)'
    kill "$XVFB"
fi

if command -v dbus-run-session >/dev/null && command -v gdbus >/dev/null; then
    step "Nautilus 'Open in Console' bridge (D-Bus activation)"
    bash tests/console_bridge_test.sh
fi

step "Lua config × Hyprland registries (0.55.0 / 0.56.0 / 0.57.1)"
python3 tests/check_config.py

if [[ -n "$HYPR" ]]; then
    step "Hyprland --verify-config ($("$HYPR" --version 2>/dev/null | head -n1))"
    T="$(mktemp -d)"; trap 'rm -rf -- "$T"' EXIT
    cp -r config/hypr "$T/hypr"
    NULLVOID_LIB=share/lib python3 -c "
import sys; sys.path.insert(0, 'share/lib'); import nvcore as nv
open('$T/hypr/nullvoid/generated.lua', 'w').write(nv.gen_hypr(nv.DEFAULTS))"
    "$HYPR" --verify-config --config "$T/hypr/hyprland.lua"
    step "sandbox install → reinstall → rejected bad config → restore"
    bash tests/sandbox_install_test.sh "$HYPR"
else
    echo "(no Hyprland binary: skipping --verify-config and sandbox install test)"
fi
printf '\n\033[32mALL CHECKS PASSED\033[0m\n'
