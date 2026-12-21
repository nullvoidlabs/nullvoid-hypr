#!/usr/bin/env bash
# NullVoid backup / restore.
#
#   restore.sh                 restore the most recent backup
#   restore.sh BACKUP_DIR      restore a specific backup
#   restore.sh --list          list backups
#   restore.sh ... --yes       don't ask
#
# Works from a TTY with no graphical session: if the desktop ever fails to
# start, switch to a console (Ctrl+Alt+F3), log in and run
#   ~/.local/share/nullvoid/restore.sh
#
# Before restoring, the current state is itself snapshotted, so a restore can
# be undone with another restore.
#
# This file is also sourced by install.sh for the shared backup functions.

nv_config_home() { printf '%s\n' "${XDG_CONFIG_HOME:-$HOME/.config}"; }
nv_share() { printf '%s\n' "$HOME/.local/share/nullvoid"; }

# Every path the installer may create or replace. Single source of truth.
nv_managed_paths() {
    local c
    c="$(nv_config_home)"
    printf '%s\n' \
        "$c/hypr" "$c/waybar" "$c/kitty" "$c/fuzzel" "$c/mako" "$c/nullvoid" "$c/swaylock" \
        "$c/gtk-4.0/gtk.css" "$c/gtk-3.0/gtk.css" \
        "$HOME/.local/bin/nv-panel" "$HOME/.local/bin/nvctl" "$HOME/.local/bin/nv-settings" "$HOME/.local/bin/nv-console-bridge" \
        "${XDG_DATA_HOME:-$HOME/.local/share}/dbus-1/services/org.gnome.Console.service" \
        "$HOME/.local/share/applications/io.nullvoid.Settings.desktop"
}

nv_log() { printf '\033[36m::\033[0m %s\n' "$*"; }
nv_warn() { printf '\033[33m!!\033[0m %s\n' "$*" >&2; }
nv_err() { printf '\033[31mxx\033[0m %s\n' "$*" >&2; }

# nv_snapshot LABEL → prints the backup directory. Verifies every copy.
nv_snapshot() {
    local label="$1" ts dir n=0 path kind
    ts="$(date +%Y%m%d-%H%M%S)"
    dir="$(nv_share)/backups/${ts}${label:+-$label}"
    while [[ -e "$dir" ]]; do dir="${dir}x"; done
    mkdir -p "$dir/data" || return 1
    : > "$dir/MANIFEST.tmp"
    while IFS= read -r path; do
        n=$((n + 1))
        if [[ -L "$path" ]]; then
            kind="link"
        elif [[ -d "$path" ]]; then
            kind="dir"
        elif [[ -e "$path" ]]; then
            kind="file"
        else
            kind="absent"
        fi
        if [[ "$kind" != absent ]]; then
            cp -a -- "$path" "$dir/data/$n" || { nv_err "backup copy failed: $path"; return 1; }
            if [[ "$kind" == link ]]; then
                # Also keep the content the link points to (e.g. a stow/chezmoi repo).
                cp -aL -- "$path" "$dir/data/$n.deref" 2>/dev/null || true
                [[ "$(readlink -- "$path")" == "$(readlink -- "$dir/data/$n")" ]] \
                    || { nv_err "backup verify failed (link): $path"; return 1; }
            elif ! diff -r --no-dereference -- "$path" "$dir/data/$n" >/dev/null 2>&1; then
                nv_err "backup verify failed: $path"
                return 1
            fi
        fi
        printf '%s\t%s\t%s\n' "$kind" "$n" "$path" >> "$dir/MANIFEST.tmp"
        # Remember parent dirs that don't exist yet, so restore can remove them if empty.
        local p
        p="$(dirname -- "$path")"
        while [[ "$p" == "$HOME"/* && ! -e "$p" ]]; do
            grep -qxF "absentdir	-	$p" "$dir/MANIFEST.tmp" || printf 'absentdir\t-\t%s\n' "$p" >> "$dir/MANIFEST.tmp"
            p="$(dirname -- "$p")"
        done
    done < <(nv_managed_paths)
    if command -v gsettings >/dev/null 2>&1; then
        gsettings get org.gnome.desktop.interface color-scheme > "$dir/gsettings-color-scheme" 2>/dev/null || true
        gsettings get org.gnome.desktop.interface icon-theme > "$dir/gsettings-icon-theme" 2>/dev/null || true
        gsettings get org.gnome.desktop.interface gtk-theme > "$dir/gsettings-gtk-theme" 2>/dev/null || true
    fi
    mv "$dir/MANIFEST.tmp" "$dir/MANIFEST"
    printf '%s\n' "$dir"
}

nv_latest_backup() {
    local d
    d="$(nv_share)/backups"
    [[ -d "$d" ]] || return 1
    # Newest first; skip pre-restore snapshots so "restore" means "undo the install".
    find "$d" -mindepth 2 -maxdepth 2 -name MANIFEST -printf '%h\n' 2>/dev/null \
        | grep -v -- '-pre-restore' | sort -r | head -n 1
}

# nv_restore_dir BACKUP_DIR → puts every managed path back exactly as recorded.
nv_restore_dir() {
    local b="$1" kind n path parent
    [[ -f "$b/MANIFEST" ]] || { nv_err "not a backup: $b"; return 1; }
    while IFS=$'\t' read -r kind n path; do
        [[ -n "$path" && "$kind" != absentdir ]] || continue
        case "$path" in "$HOME"/*) ;; *) nv_err "refusing path outside \$HOME: $path"; return 1 ;; esac
        if [[ -L "$path" || -e "$path" ]]; then
            rm -rf -- "$path"
        fi
        case "$kind" in
            absent) ;;
            dir | file | link)
                parent="$(dirname -- "$path")"
                mkdir -p -- "$parent"
                cp -a -- "$b/data/$n" "$path"
                ;;
            *) nv_err "unknown kind '$kind' for $path"; return 1 ;;
        esac
    done < "$b/MANIFEST"
    # Parent dirs the install created: remove deepest-first, only if now empty.
    awk -F'\t' '$1 == "absentdir" { print length($3) "\t" $3 }' "$b/MANIFEST" | sort -rn | cut -f2- \
        | while IFS= read -r path; do
            if [[ "$path" == "$HOME"/* && -d "$path" && ! -L "$path" ]]; then
                rmdir -- "$path" 2>/dev/null || true
            fi
        done
    if [[ -f "$b/gsettings-color-scheme" ]] && command -v gsettings >/dev/null 2>&1; then
        gsettings set org.gnome.desktop.interface color-scheme "$(tr -d "'" < "$b/gsettings-color-scheme")" 2>/dev/null || true
    fi
    if [[ -s "$b/gsettings-icon-theme" ]] && command -v gsettings >/dev/null 2>&1; then
        gsettings set org.gnome.desktop.interface icon-theme "$(tr -d "'" < "$b/gsettings-icon-theme")" 2>/dev/null || true
    fi
    if [[ -s "$b/gsettings-gtk-theme" ]] && command -v gsettings >/dev/null 2>&1; then
        gsettings set org.gnome.desktop.interface gtk-theme "$(tr -d "'" < "$b/gsettings-gtk-theme")" 2>/dev/null || true
    fi
}

nv_restore_main() {
    set -Eeuo pipefail
    local target="" yes=0 arg
    for arg in "$@"; do
        case "$arg" in
            -y | --yes) yes=1 ;;
            -l | --list)
                find "$(nv_share)/backups" -mindepth 2 -maxdepth 2 -name MANIFEST -printf '%h\n' 2>/dev/null | sort -r
                return 0 ;;
            -h | --help) sed -n '2,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; return 0 ;;
            *) target="$arg" ;;
        esac
    done
    if [[ -z "$target" ]]; then
        target="$(nv_latest_backup || true)"
        [[ -n "$target" ]] || { nv_err "no backups found in $(nv_share)/backups"; return 1; }
    fi
    target="$(cd -- "$target" && pwd)"
    nv_log "Restoring from: $target"
    while IFS=$'\t' read -r kind _ path; do printf '     %-6s %s\n' "$kind" "$path"; done < "$target/MANIFEST"
    if [[ $yes -eq 0 ]]; then
        read -r -p "Replace these paths with the backup? [y/N] " ans
        [[ "$ans" == [yY]* ]] || { nv_log "Cancelled."; return 0; }
    fi
    local snap
    snap="$(nv_snapshot pre-restore)" || { nv_err "could not snapshot current state; nothing changed"; return 1; }
    nv_log "Current state saved to: $snap"
    nv_restore_dir "$target"
    nv_log "Restored. Log out and back in to start the restored session."
    if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; then
        nv_warn "Hyprland is still running with the old config in memory — log out now."
    fi
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    nv_restore_main "$@"
fi
