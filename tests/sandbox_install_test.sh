#!/usr/bin/env bash
# End-to-end installer test in a throwaway $HOME:
#   1. install over a realistic existing setup (legacy conf, stow symlink, exec bits,
#      spaces, dangling link), verify results
#   2. reinstall (must keep settings + user.lua)
#   3. a failing verify must leave $HOME untouched
#   4. restore → $HOME byte-identical to the original (modes, links, mtimes)
# Usage: sandbox_install_test.sh HYPRLAND_BIN
set -Eeuo pipefail
REPO="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HYPR_BIN="${1:?usage: $0 HYPRLAND_BIN}"
T="$(mktemp -d)"
trap 'rm -rf -- "$T"' EXIT
export HOME="$T/home"
unset XDG_CONFIG_HOME XDG_STATE_HOME XDG_CACHE_HOME HYPRLAND_INSTANCE_SIGNATURE
export NULLVOID_ALLOW_ROOT=1 NULLVOID_HYPRLAND_BIN="$HYPR_BIN"
fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "ok   $*"; }

# ── realistic existing setup ────────────────────────────────────────────────
mkdir -p "$HOME/.config/hypr/conf.d" "$HOME/.config/hypr/scripts" "$HOME/dotrepo/waybar" "$HOME/.config/kitty"
cat > "$HOME/.config/hypr/hyprland.conf" <<'EOF'
source = ~/.config/hypr/conf.d/*.conf
input {
    kb_layout = us
}
exec-once = qs -c 43pr
EOF
printf 'monitor = DP-1, 3440x1440@240, 0x0, 1, vrr, 2\nmonitor = DP-2, 1920x1080@144, 3440x-240, 1, transform, 1\n' > "$HOME/.config/hypr/conf.d/monitors.conf"
printf '#!/bin/sh\necho hi\n' > "$HOME/.config/hypr/scripts/run me.sh"
chmod 750 "$HOME/.config/hypr/scripts/run me.sh"
ln -s /nonexistent/target "$HOME/.config/hypr/dangling"
printf '{"layer":"top"}\n' > "$HOME/dotrepo/waybar/config"
ln -s "$HOME/dotrepo/waybar" "$HOME/.config/waybar"
printf 'font_size 11\n' > "$HOME/.config/kitty/kitty.conf"
chmod 600 "$HOME/.config/kitty/kitty.conf"
mkdir -p "$HOME/.config/gtk-4.0" "$HOME/.config/gtk-3.0"
printf '@import "colors.css";\n' > "$HOME/.config/gtk-4.0/gtk.css"          # e.g. a previous rice's theme
printf 'file:///home/example/projects projects\n' > "$HOME/.config/gtk-3.0/bookmarks"  # Nautilus bookmarks: must survive
touch -d '2024-01-02 03:04:05' "$HOME/.config/kitty/kitty.conf" "$HOME/.config/hypr/hyprland.conf"

fingerprint() { # every path under $HOME except NullVoid's own data and caches
    (cd "$HOME" && find . \( -path ./.local/share/nullvoid -o -path ./Pictures/Wallpapers/nullvoid \
        -o -path ./.cache -o -path ./.local/state -o -path ./Pictures \) -prune -o \( -type d -printf '%p %y %m\n' \) -o -printf '%p %y %m %s %TY%Tm%Td%TH%TM%TS %l\n' \
        | grep -vxE '\./\.local d 755|\./\.local/share d 755' | sort  # parents of the backup store itself
     cd "$HOME" && find . -type f -not -path './.local/share/nullvoid/*' -not -path './Pictures/*' \
        -not -path './.cache/*' -not -path './.local/state/*' -print0 | sort -z | xargs -0 -r sha256sum)
}
fingerprint > "$T/before.txt"
repo_waybar_before="$(cat "$HOME/dotrepo/waybar/config")"

# ── 1. install ──────────────────────────────────────────────────────────────
"$REPO/install.sh" --yes --no-packages > "$T/install1.log" 2>&1 || { cat "$T/install1.log"; fail "install exited non-zero"; }
C="$HOME/.config"
[[ -f "$C/hypr/hyprland.lua" ]] || fail "hyprland.lua not installed"
[[ -f "$C/hypr/nullvoid/generated.lua" ]] || fail "generated.lua missing"
[[ ! -L "$C/waybar" && -f "$C/waybar/config.jsonc" && -f "$C/waybar/colors.css" ]] || fail "waybar not installed as a real dir"
[[ "$(cat "$HOME/dotrepo/waybar/config")" == "$repo_waybar_before" ]] || fail "stow repo behind the symlink was modified"
[[ -f "$C/fuzzel/fuzzel.ini" && -f "$C/mako/config" && -f "$C/hypr/hypridle.conf" ]] || fail "generated configs missing"
grep -q -- "--window-bg-color" "$C/gtk-4.0/gtk.css" || fail "gtk4 theme not installed"
grep -q "theme_bg_color" "$C/gtk-3.0/gtk.css" || fail "gtk3 theme not installed"
SVC="$HOME/.local/share/dbus-1/services/org.gnome.Console.service"
grep -qx "Exec=$HOME/.local/bin/nv-console-bridge" "$SVC" || fail "Open-in-Console service not installed"
[[ -x "$HOME/.local/bin/nv-console-bridge" ]] || fail "nv-console-bridge not installed"
[[ "$(cat "$C/gtk-3.0/bookmarks")" == "file:///home/example/projects projects" ]] || fail "gtk-3.0/bookmarks was touched"
[[ -x "$HOME/.local/bin/nvctl" && -x "$HOME/.local/bin/nv-settings" ]] || fail "binaries missing"
[[ -f "$HOME/.local/share/applications/io.nullvoid.Settings.desktop" ]] || fail "desktop entry missing"
grep -q "$HOME/.local/bin/nv-settings" "$HOME/.local/share/applications/io.nullvoid.Settings.desktop" || fail "desktop entry Exec not substituted"
grep -q 'output = "DP-1", mode = "3440x1440@240"' "$C/hypr/user.lua" || fail "monitor DP-1 not migrated"
grep -q 'transform = 1' "$C/hypr/user.lua" || fail "DP-2 rotation not migrated"
[[ "$(find "$HOME/Pictures/Wallpapers/nullvoid" -name '*.jpg' | wc -l)" -eq 4 ]] || fail "wallpapers not installed"
B1="$(find "$HOME/.local/share/nullvoid/backups" -mindepth 1 -maxdepth 1 -type d | sort | head -n1)"
[[ -f "$B1/MANIFEST" ]] || fail "no backup manifest"
grep -q $'^link\t' "$B1/MANIFEST" || fail "symlink not recorded as link"
grep -q $'^absent\t.*fuzzel$' "$B1/MANIFEST" || fail "absent fuzzel not recorded"
grep -q $'^file\t.*gtk-4.0/gtk.css$' "$B1/MANIFEST" || fail "existing gtk-4.0/gtk.css not backed up"
grep -q $'^absent\t.*gtk-3.0/gtk.css$' "$B1/MANIFEST" || fail "absent gtk-3.0/gtk.css not recorded"
pass "install over existing setup (backup at ${B1##*/})"

# nvctl works against the installed tree
"$HOME/.local/bin/nvctl" set accent violet gaps.inner 8 >/dev/null || fail "nvctl set"
grep -q 'a99cf5' "$C/hypr/nullvoid/generated.lua" || fail "accent not regenerated"
"$HOME/.local/bin/nvctl" opacity set 85 >/dev/null 2>&1 || fail "nvctl opacity"
grep -q 'background_opacity 0.85' "$C/kitty/nullvoid-generated.conf" || fail "terminal opacity not applied"
[[ "$("$HOME/.local/bin/nvctl" opacity get)" == 85 ]] || fail "opacity get"
"$HOME/.local/bin/nvctl" set gaps.inner 999 >/dev/null 2>&1 && fail "nvctl accepted invalid value"
[[ "$("$HOME/.local/bin/nvctl" wallpaper list | wc -l)" -eq 4 ]] || fail "wallpaper list"
"$HOME/.local/bin/nvctl" keys > "$T/keys.txt" || fail "nvctl keys"
grep -q "^opacity.terminal" "$T/keys.txt" || fail "nvctl keys output"
pass "nvctl set/get/opacity/wallpaper list"

# ── 2. reinstall keeps settings + user.lua ──────────────────────────────────
echo '-- my tweak' >> "$C/hypr/user.lua"
"$REPO/install.sh" --yes --no-packages > "$T/install2.log" 2>&1 || { cat "$T/install2.log"; fail "reinstall failed"; }
grep -q -- '-- my tweak' "$C/hypr/user.lua" || fail "user.lua not preserved on reinstall"
[[ "$("$HOME/.local/bin/nvctl" get accent)" == violet ]] || fail "settings not preserved on reinstall"
[[ -x "$HOME/.local/bin/nv-panel" && -f "$HOME/.local/share/nullvoid/lib/nvnetwork.py" ]] || fail "quick tools missing"
[[ "$(grep -c 'Notification history' "$C/hypr/user.lua")" == 1 ]] || fail "history binding missing or duplicated"
grep -Fxq "image=$C/swaylock/nullvoid.png" "$C/swaylock/config" || fail "lock image path"
grep -q 'pidof swaylock' "$C/hypr/hypridle.conf" || fail "wrong locker"
[[ -s "$HOME/.local/share/nullvoid/github/common.json" ]] || fail "missing sync baseline"
pass "reinstall preserves settings.json and user.lua"

# ── 3. a failing verify changes nothing ─────────────────────────────────────
fingerprint > "$T/pre-bad.txt"
nb_before="$(find "$HOME/.local/share/nullvoid/backups" -mindepth 1 -maxdepth 1 | wc -l)"
cp -a "$REPO" "$T/badrepo"
printf '\nhl.config({ decoration = { not_an_option = 1 } })\n' >> "$T/badrepo/config/hypr/nullvoid/look.lua"
if "$T/badrepo/install.sh" --yes --no-packages > "$T/bad.log" 2>&1; then fail "install succeeded with a broken config"; fi
fingerprint > "$T/post-bad.txt"
diff -q "$T/pre-bad.txt" "$T/post-bad.txt" >/dev/null || fail "failed verify modified \$HOME"
[[ "$(find "$HOME/.local/share/nullvoid/backups" -mindepth 1 -maxdepth 1 | wc -l)" -eq "$nb_before" ]] || fail "failed verify created a backup"
pass "broken config is rejected before anything is touched"

# ── 4. restore the original install backup → byte-identical ─────────────────
"$HOME/.local/share/nullvoid/restore.sh" "$B1" --yes > "$T/restore.log" 2>&1 || { cat "$T/restore.log"; fail "restore failed"; }
fingerprint > "$T/after.txt"
if ! diff -u "$T/before.txt" "$T/after.txt" > "$T/diff.txt"; then cat "$T/diff.txt"; fail "restore is not byte-identical"; fi
[[ -L "$HOME/.config/waybar" ]] || fail "waybar symlink not restored"
[[ ! -e "$SVC" && ! -e "$HOME/.local/share/dbus-1" ]] || fail "restore left the console service behind"
pass "restore is byte-identical (contents, modes, symlinks, file mtimes; $(wc -l < "$T/before.txt") entries)"
# the restore itself was snapshotted, so it can be undone
compgen -G "$HOME/.local/share/nullvoid/backups/*-pre-restore" >/dev/null || fail "no pre-restore snapshot"
pass "pre-restore snapshot exists (restore is reversible)"
echo "ALL SANDBOX TESTS PASSED"
