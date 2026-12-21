#!/usr/bin/env bash
# NullVoid · Hyprland dotfiles installer
#
#   ./install.sh               interactive install
#   ./install.sh --yes         no prompts
#   ./install.sh --no-packages skip package/font installation
#   ./install.sh --dry-run     stage + verify only; change nothing
#
# Order of operations (nothing in your home is touched until step 4):
#   1. preflight     Hyprland >= 0.55 (Lua config), python3, not root
#   2. packages      distro packages + Nerd Fonts (asks first)
#   3. stage+verify  build the full config in a temp dir, carry over your
#                    monitor/keyboard layout, run `Hyprland --verify-config`
#   4. backup        snapshot every path we will replace, verified byte-for-byte
#   5. install       swap configs in
#   6. live check    reload + `hyprctl configerrors`; auto-rollback on errors
set -Eeuo pipefail

REPO="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=share/restore.sh
source "$REPO/share/restore.sh"

YES=0 PACKAGES=1 DRY=0
for arg in "$@"; do
    case "$arg" in
        -y | --yes) YES=1 ;;
        --no-packages) PACKAGES=0 ;;
        --dry-run) DRY=1 ;;
        -h | --help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) nv_err "unknown option: $arg"; exit 2 ;;
    esac
done

CONFIG="$(nv_config_home)"
SHARE="$(nv_share)"
BIN="$HOME/.local/bin"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
HYPRLAND="${NULLVOID_HYPRLAND_BIN:-$(command -v Hyprland || true)}"
NV_VERSION="$(cat "$REPO/VERSION")"
STAGE=""
cleanup() { [[ -n "$STAGE" && -d "$STAGE" ]] && rm -rf -- "$STAGE"; }
trap cleanup EXIT

ask() { # ask "question" → 0 if yes
    [[ $YES -eq 1 ]] && return 0
    local a
    read -r -p "$1 [Y/n] " a
    [[ -z "$a" || "$a" == [yY]* ]]
}

version_ge() { # version_ge 0.57.1 0.55.0
    [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n1)" == "$2" ]]
}

# ── 1. preflight ─────────────────────────────────────────────────────────────
preflight() {
    if [[ $EUID -eq 0 && -z "${NULLVOID_ALLOW_ROOT:-}" ]]; then
        nv_err "Run as your normal user, not root (sudo is used only for packages)."; exit 1
    fi
    command -v python3 >/dev/null || { nv_err "python3 is required."; exit 1; }
    if [[ -z "$HYPRLAND" ]]; then
        nv_err "Hyprland is not installed. Install Hyprland 0.55 or newer first."; exit 1
    fi
    local raw ver
    raw="$("$HYPRLAND" --version 2>/dev/null || true)"
    ver="$(grep -oE '[0-9]+\.[0-9]+\.[0-9]+' <<<"$raw" | head -n1 || true)"
    if [[ -z "$ver" ]]; then
        nv_err "Could not read the Hyprland version from: $HYPRLAND --version"; exit 1
    fi
    if ! version_ge "$ver" 0.55.0; then
        nv_err "Hyprland $ver found. NullVoid uses the Lua config format, which needs Hyprland 0.55+."
        nv_err "Update Hyprland from your package source (Fedora: your Hyprland COPR · Arch: pacman -Syu) and re-run."
        exit 1
    fi
    HYPR_VER="$ver"
    nv_log "Hyprland $ver · NullVoid $NV_VERSION"
}

# ── 2. packages ──────────────────────────────────────────────────────────────
DISTRO=""
detect_distro() {
    local id="" like=""
    if [[ -r /etc/os-release ]]; then
        # shellcheck disable=SC1091
        id="$(. /etc/os-release; printf '%s' "${ID:-}")"
        # shellcheck disable=SC1091
        like="$(. /etc/os-release; printf '%s' "${ID_LIKE:-}")"
    fi
    case " $id $like " in
        *" fedora "*) DISTRO=fedora ;;
        *" arch "*) DISTRO=arch ;;
        *) DISTRO=other ;;
    esac
}

# command:fedora-pkg:arch-pkg
PKG_MAP=(
    git:git:git
    waybar:waybar:waybar kitty:kitty:kitty fuzzel:fuzzel:fuzzel mako:mako:mako
    swaylock:swaylock:swaylock pandoc:pandoc:pandoc
    nmcli:NetworkManager:networkmanager nm-connection-editor:nm-connection-editor:nm-connection-editor hypridle:hypridle:hypridle hyprsunset:hyprsunset:hyprsunset
    playerctl:playerctl:playerctl wpctl:wireplumber:wireplumber grim:grim:grim slurp:slurp:slurp
    wl-copy:wl-clipboard:wl-clipboard notify-send:libnotify:libnotify cliphist:cliphist:cliphist
    brightnessctl:brightnessctl:brightnessctl pavucontrol:pavucontrol:pavucontrol
    nautilus:nautilus:nautilus
    fc-list:fontconfig:fontconfig bluetoothctl:bluez:bluez-utils
)

missing_packages() {
    local entry cmd fed arch col
    col=$([[ $DISTRO == fedora ]] && echo 2 || echo 3)
    for entry in "${PKG_MAP[@]}"; do
        IFS=: read -r cmd fed arch <<<"$entry"
        command -v "$cmd" >/dev/null 2>&1 && continue
        if [[ $col -eq 2 ]]; then echo "$fed"; else echo "$arch"; fi
    done
    if ! command -v awww >/dev/null && ! command -v swww >/dev/null && ! command -v swaybg >/dev/null; then
        echo awww; echo swww; echo swaybg
    fi
    if ! python3 -c 'from PIL import Image' 2>/dev/null; then
        if [[ $DISTRO == fedora ]]; then echo python3-pillow; else echo python-pillow; fi
    fi
    if ! python3 -c 'import gi; gi.require_version("NM","1.0")' 2>/dev/null; then
        if [[ $DISTRO == fedora ]]; then echo NetworkManager-libnm; else echo libnm; fi
    fi
    if ! python3 -c 'import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1")' 2>/dev/null; then
        if [[ $DISTRO == fedora ]]; then echo python3-gobject; echo gtk4; echo libadwaita
        else echo python-gobject; echo gtk4; echo libadwaita; fi
    fi
    if [[ ! -d /usr/share/themes/adw-gtk3-dark && ! -d "$HOME/.local/share/themes/adw-gtk3-dark" ]]; then
        if [[ $DISTRO == fedora ]]; then echo adw-gtk3-theme; else echo adw-gtk-theme; fi
    fi
    if [[ ! -d /usr/share/icons/Papirus-Dark && ! -d "$HOME/.local/share/icons/Papirus-Dark" ]]; then
        echo papirus-icon-theme
    fi
    if [[ $DISTRO == arch ]] && ! fc-list 2>/dev/null | grep -qi "JetBrainsMono Nerd Font"; then
        echo ttf-jetbrains-mono-nerd; echo ttf-nerd-fonts-symbols-mono
    fi
}

install_packages() {
    detect_distro
    local -a pkgs avail=()
    mapfile -t pkgs < <(missing_packages | awk '!seen[$0]++')
    if [[ ${#pkgs[@]} -eq 0 ]]; then
        nv_log "All packages present."
    elif [[ $DISTRO == other ]]; then
        nv_warn "Unknown distro — install these yourself: ${pkgs[*]}"
    else
        nv_log "Packages to install ($DISTRO): ${pkgs[*]}"
        if ask "Install them with sudo now?"; then
            if [[ $DISTRO == fedora ]]; then
                sudo dnf install -y --skip-unavailable "${pkgs[@]}" \
                    || sudo dnf install -y --setopt=strict=0 "${pkgs[@]}" \
                    || nv_warn "Some packages failed to install; continuing."
            else
                local p
                for p in "${pkgs[@]}"; do
                    if pacman -Si "$p" >/dev/null 2>&1; then avail+=("$p"); else nv_warn "not in repos (try AUR): $p"; fi
                done
                if [[ ${#avail[@]} -gt 0 ]]; then
                    sudo pacman -S --needed --noconfirm "${avail[@]}" || nv_warn "pacman reported errors; continuing."
                fi
            fi
        fi
    fi
    install_fonts
    enable_bluetooth
}

enable_bluetooth() {
    command -v bluetoothctl >/dev/null 2>&1 || return 0
    command -v systemctl >/dev/null 2>&1 || return 0
    systemctl is-active --quiet bluetooth 2>/dev/null && return 0
    ls /sys/class/bluetooth/hci* >/dev/null 2>&1 || return 0   # no adapter: nothing to enable
    if ask "The Bluetooth service is off. Enable it now (sudo systemctl enable --now bluetooth)?"; then
        sudo systemctl enable --now bluetooth || nv_warn "Could not start bluetooth.service"
    fi
}

install_fonts() {
    command -v fc-list >/dev/null 2>&1 || return 0
    local dir="$HOME/.local/share/fonts/NerdFonts" need=()
    fc-list : family | grep -qi "JetBrainsMono Nerd Font" || need+=(JetBrainsMono)
    fc-list : family | grep -qi "Symbols Nerd Font" || need+=(NerdFontsSymbolsOnly)
    [[ ${#need[@]} -eq 0 ]] && return 0
    if ! command -v curl >/dev/null || ! command -v tar >/dev/null; then nv_warn "curl/tar missing; skipping fonts"; return 0; fi
    ask "Download Nerd Fonts (${need[*]}) from github.com/ryanoasis/nerd-fonts?" || return 0
    local f tmp
    for f in "${need[@]}"; do
        tmp="$(mktemp)"
        if curl -fsSL --retry 2 -o "$tmp" "https://github.com/ryanoasis/nerd-fonts/releases/latest/download/$f.tar.xz"; then
            mkdir -p "$dir/$f" && tar -xJf "$tmp" -C "$dir/$f" && nv_log "Installed font: $f"
        else
            nv_warn "Could not download $f"
        fi
        rm -f -- "$tmp"
    done
    fc-cache -f "$dir" >/dev/null 2>&1 || true
}

# ── 3. stage + verify ────────────────────────────────────────────────────────
stage() {
    STAGE="$(mktemp -d -t nullvoid-stage.XXXXXX)"
    mkdir -p "$STAGE/config"
    cp -a "$REPO/config/." "$STAGE/config/"
    mkdir -p "$STAGE/config/nullvoid"
    # Keep existing NullVoid settings across reinstalls.
    if [[ -f "$CONFIG/nullvoid/settings.json" ]]; then
        cp -a "$CONFIG/nullvoid/settings.json" "$STAGE/config/nullvoid/settings.json"
    fi
    printf '%s\n' "$NV_VERSION" > "$STAGE/config/hypr/nullvoid/.nullvoid-version"
    cp "$REPO/share/luarc.json" "$STAGE/config/hypr/.luarc.json"

    mkdir -p "$STAGE/data"
    NULLVOID_LIB="$REPO/share/lib" XDG_CONFIG_HOME="$STAGE/config" XDG_DATA_HOME="$STAGE/data" \
    OLD_HYPR="$CONFIG/hypr" python3 - <<'PY'
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.environ["NULLVOID_LIB"])
import nvcore as nv, nvmigrate as mig

paths = nv.Paths.from_env()           # config → staging dir (XDG_CONFIG_HOME)
old = Path(os.environ["OLD_HYPR"])
fresh = not paths.settings.exists()
s = nv.load(paths)
share = Path(os.environ["NULLVOID_LIB"]).parent
if fresh:
    s = nv.normalize(json.loads((share / "desktop.json").read_text()))[0]
lock = paths.config / "swaylock/config"
image = old.parent / "swaylock/nullvoid.png"
lock.write_text(lock.read_text().replace("@IMAGE@", str(image)))

prev_user = None
if (old / "nullvoid/.nullvoid-version").exists() and (old / "user.lua").is_file():
    prev_user = (old / "user.lua").read_text()
migrated = mig.extract(old) if prev_user is None and old.is_dir() else {"monitors": [], "kb_layout": None}
if fresh and any(Path(r, "Papirus-Dark").is_dir() for r in ("/usr/share/icons", str(Path.home() / ".local/share/icons"))):
    s["gtk"]["icon_theme"] = "Papirus-Dark"
if fresh and migrated.get("kb_layout"):
    try:
        s["input"]["kb_layout"] = nv.coerce("input.kb_layout", migrated["kb_layout"])
    except nv.SettingError:
        pass
user = mig.user_lua(migrated, prev_user)
block = (share / "quick-tools.lua").read_text()
start, end = block.splitlines()[0], block.splitlines()[-1]
if start in user or end in user:
    if user.count(start)!=1 or user.count(end)!=1 or user.index(start)>user.index(end):
        sys.exit("Check the NullVoid quick tools markers in user.lua.")
    user = user[:user.index(start)] + block.rstrip() + user[user.index(end)+len(end):]
else:
    user += "\n" + block
(paths.config / "hypr/user.lua").write_text(user)
nv.save(s, paths)
nv.write_targets(s, paths)
print(f"   monitors carried over: {len(migrated.get('monitors', []))}"
      + (" (kept your previous user.lua)" if prev_user is not None else ""))
PY
}

verify() {
    nv_log "Verifying the staged config with Hyprland's own parser…"
    local out rc=0
    out="$("$HYPRLAND" --verify-config --config "$STAGE/config/hypr/hyprland.lua" 2>&1)" || rc=$?
    if [[ $rc -ne 0 ]]; then
        nv_err "Hyprland rejected the staged config (exit $rc). Nothing was changed."
        grep -iE 'error|fail|warn' <<<"$out" | tail -n 25 >&2 || printf '%s\n' "$out" | tail -n 25 >&2
        exit 3
    fi
    nv_log "Config verified by Hyprland $HYPR_VER."
}

# ── 4–5. backup + install ────────────────────────────────────────────────────
install_files() {
    local name
    for name in hypr waybar kitty fuzzel mako nullvoid swaylock; do
        if [[ -L "$CONFIG/$name" || -e "$CONFIG/$name" ]]; then
            rm -rf -- "${CONFIG:?}/$name"   # a symlinked dir: removes the link, never its target
        fi
        mkdir -p "$CONFIG"
        cp -a "$STAGE/config/$name" "$CONFIG/$name"
    done
    # GTK: only the two gtk.css files are ours; the folders also hold bookmarks etc.
    local g
    for g in gtk-4.0 gtk-3.0; do
        mkdir -p "$CONFIG/$g"
        if [[ -L "$CONFIG/$g/gtk.css" || -e "$CONFIG/$g/gtk.css" ]]; then rm -f -- "$CONFIG/$g/gtk.css"; fi
        cp -a "$STAGE/config/$g/gtk.css" "$CONFIG/$g/gtk.css"
    done
    mkdir -p "$BIN" "$SHARE" "$HOME/.local/share/applications"
    install -m 0755 "$REPO/bin/nvctl" "$BIN/nvctl"
    install -m 0755 "$REPO/bin/nv-panel" "$BIN/nv-panel"
    install -m 0755 "$REPO/bin/nv-settings" "$BIN/nv-settings"
    install -m 0755 "$REPO/bin/nv-console-bridge" "$BIN/nv-console-bridge"
    # Nautilus "Open in Console" → kitty (generated only while the setting is on).
    local svc="dbus-1/services/org.gnome.Console.service"
    rm -f -- "$DATA_HOME/$svc"
    if [[ -f "$STAGE/data/$svc" ]]; then
        mkdir -p "$DATA_HOME/dbus-1/services"
        sed "s|^Exec=.*|Exec=$BIN/nv-console-bridge|" "$STAGE/data/$svc" > "$DATA_HOME/$svc"
        gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
            --method org.freedesktop.DBus.ReloadConfig >/dev/null 2>&1 || true
    fi
    rm -rf -- "${SHARE:?}/lib"
    cp -a "$REPO/share/lib" "$SHARE/lib"
    find "$SHARE/lib" -name '__pycache__' -prune -exec rm -rf {} +
    install -m 0755 "$REPO/share/restore.sh" "$SHARE/restore.sh"
    sed "s|@BIN@|$BIN|g" "$REPO/share/io.nullvoid.Settings.desktop" > "$HOME/.local/share/applications/io.nullvoid.Settings.desktop"

    local walls="$HOME/Pictures/Wallpapers/nullvoid"
    mkdir -p "$walls"
    local w
    for w in "$REPO/share/wallpapers/"*; do
        [[ -f "$w" && ! -e "$walls/$(basename -- "$w")" ]] && cp -- "$w" "$walls/"
    done

    if command -v gsettings >/dev/null 2>&1; then
        gsettings set org.gnome.desktop.interface color-scheme prefer-dark 2>/dev/null || true
    fi
}

live_check() {
    local backup="$1"
    if [[ -z "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]] || ! command -v hyprctl >/dev/null; then
        nv_log "Not inside Hyprland. Log in to Hyprland to start NullVoid."
        return 0
    fi
    if ! hyprctl systeminfo 2>/dev/null | grep -qiE 'configProvider:?\s*lua'; then
        nv_log "This session started with your previous config format. Log out and back in to start NullVoid."
        return 0
    fi
    nv_log "Reloading Hyprland and checking for config errors…"
    hyprctl reload >/dev/null 2>&1 || true
    sleep 1
    local errs
    errs="$(hyprctl configerrors 2>/dev/null || true)"
    if [[ -n "$errs" ]] && ! grep -qiE '^\s*(no errors)?\s*$' <<<"$errs"; then
        nv_err "Live reload reported errors — rolling back automatically:"
        printf '%s\n' "$errs" | head -n 20 >&2
        nv_restore_dir "$backup"
        hyprctl reload >/dev/null 2>&1 || true
        nv_err "Rolled back to $backup. Please report the errors above."
        exit 4
    fi
    "$BIN/nvctl" reload >/dev/null 2>&1 || true
    nv_log "Live session reloaded cleanly."
}

main() {
    preflight
    if [[ $PACKAGES -eq 1 && $DRY -eq 0 ]]; then install_packages; fi
    nv_log "Staging config…"
    stage
    verify
    if [[ $DRY -eq 1 ]]; then
        nv_log "Dry run complete: staged config at $STAGE passed verification. Nothing changed."
        trap - EXIT
        return 0
    fi
    nv_log "Backing up current configs…"
    local backup
    backup="$(nv_snapshot install)" || { nv_err "Backup failed; nothing was changed."; exit 5; }
    nv_log "Backup verified: $backup"
    nv_log "Installing…"
    if ! install_files; then
        nv_err "Install step failed — restoring backup."
        nv_restore_dir "$backup"
        exit 6
    fi
    live_check "$backup"
    PYTHONPATH="$SHARE/lib" python3 -B -c 'from pathlib import Path; import sys, nvsync; nvsync.installed(Path(sys.argv[1]))' "$REPO" \
        || nv_warn "Sync history unavailable. Review unverified files in Settings before syncing."
    cat <<EOF

  NullVoid $NV_VERSION installed.
    Settings ............ Super+I   (or: nvctl settings)
    Keybinds ............ Super+/
    Undo this install ... $SHARE/restore.sh   (works from a TTY too)
    Backup .............. $backup

EOF
    if [[ -x "$BIN/nvctl" ]]; then
        "$BIN/nvctl" doctor || true
    fi
}

main
