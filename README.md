# NullVoid for Hyprland

A Lua desktop configuration with a violet GTK theme, Waybar, Kitty, Fuzzel, Mako and Swaylock. Use **Super+I** for settings, including displays and NetworkManager, or **Super+A** for audio, Bluetooth, focus and quick actions. The GTK panels run on demand.

| Notification history | Quick Capture |
| --- | --- |
| ![Search Mako history](docs/history.png) | ![Edit Markdown in a sample vault](docs/capture.png) |

## Install

Start from a working Hyprland 0.55+ session on Fedora or Arch. Read the installer and run the preview first. A full install replaces managed configuration directories, including Swaylock, and changes desktop settings. Keep your existing setup backed up and verify that you can unlock before relying on automatic sleep.

~~~bash
git clone https://github.com/nullvoidlabs/nullvoid-hypr.git
cd nullvoid-hypr
./install.sh --dry-run
./install.sh
~~~

The installer offers to install packages and fonts. Use `--no-packages` to manage those yourself. The panels use Python 3, PyGObject, GTK 4 and libadwaita. Network settings use NetworkManager, its GI bindings and nm-connection-editor. Quick Capture uses Pillow for images and Pandoc for HTML paste.

Fresh installs start from [the desktop preset](share/desktop.json). Existing NullVoid settings take precedence. The installer migrates supported display and keyboard settings, verifies the staged Lua configuration with Hyprland and saves a backup under `~/.local/share/nullvoid/backups`.

Managed directories include `hypr`, `waybar`, `kitty`, `fuzzel`, `mako`, `swaylock` and `nullvoid` under the config directory. Reinstalling updates the marked quick tools block in `hypr/user.lua`. Keep custom overrides outside that block. The installer also writes GTK styles, local utilities, a settings launcher, a console bridge and four wallpapers.


### Undo

```bash
~/.local/share/nullvoid/restore.sh          # restore the pre-install backup
~/.local/share/nullvoid/restore.sh --list   # list backups
```

This works from a TTY (Ctrl+Alt+F3) if the desktop ever won't start. A restore snapshots the current state first, so it can be undone as well.

## Daily use

| Keys | Action |
|---|---|
| `Super+A` | Control Center |
| `Super+Ctrl+N` | Search notification history |
| `Super+Shift+N` | Quick Capture |
| `Super+Shift+D` | Append to today's note |
| `Super+I` | **NullVoid Settings** |
| `Super+/` | Keybind cheat sheet (generated live from `hyprctl binds`) |
| `Super+Return` or `Super+T` / `Super+Space` | Terminal / launcher |
| `Super+Q` · `F` · `M` · `V` | Close · fullscreen · maximize · float |
| `Super+arrows` or `H/K/L` | Focus (with `Shift`: move window; `Ctrl+arrows`: resize) |
| `Super+1…0` | Workspaces (`Shift`: move window; `Alt`: send without following) |
| `Super+Alt+O` | Cycle glass level 100 → 95 → 90 → 85 → 80 → 75 % |
| `Super+O` | Make the focused window fully opaque (toggle) |
| `Super+W` · `Shift+W` · `Alt+W` | Pick · next · random wallpaper |
| `Super+N` | Night light |
| `Super+Z` | Focus mode: pauses notifications and shows a countdown in the bar |
| `Super+Escape` · `Super+X` | Lock · power menu |
| `Print` (`Shift`/`Alt`) | Screenshot region (screen / window) → clipboard + `~/Pictures/Screenshots` |

### Sync between computers

Install from a fresh clone on each machine. Open **Super+I → GitHub** to compare the installed desktop with the public `nullvoidlabs/nullvoid-hypr` repository on `main`. Pulls and pushes run only when requested.

On login, NullVoid checks the public branch over HTTPS in the background. It waits eight seconds, then retries after 20 and 60 seconds if GitHub is unreachable. A notification appears when a managed file has incoming changes, including edits made on both computers. Click it to open GitHub settings, then choose **Pull from GitHub** to review. The check never applies changes. Turn it off for just this computer with **Check for updates at login**. No service keeps running after the check.

1. On the source computer, choose **Check changes**. Review the selected files and commit message, then choose **Push to GitHub** and confirm. Publishing requires GitHub write access and a working SSH key on that computer.
2. On the other computer, choose **Pull from GitHub**. The preview uses HTTPS and works without a GitHub login. Click a filename to see the lines that will change. Review scripts and Lua carefully because the desktop can execute them.
3. Choose **Apply selected** and confirm. Reopen Settings after updating the app. Restart any other updated apps to load their new code.

Only files changed on the source side are selected automatically. **Both edited** means the same file changed on both computers. **Unverified** means this computer lacks a common version. Leave either unchecked to preserve it or explicitly select it to replace the entire destination file. The panel does not merge individual lines. If the branch changes during review, refresh the preview.

Sync covers 24 managed files, including the portable desktop preset, the marked quick tools block in `user.lua`, the NullVoid apps and desktop configuration. Monitor pins, keyboard layout, wallpaper paths, lock artwork, other personal Lua overrides and Obsidian data remain local. Local deletions, new unmanaged files, installer updates and packages require separate attention.

Each pull stores private originals under `~/.local/share/nullvoid/github/backups/`. Use **Open pull backups** to find them. Each folder contains a manifest mapping saved files to their original paths. The panel attempts to restore completed writes if a later write fails.


### OBS recording

Use native OBS Studio with Lua scripting, PipeWire screen capture and the Hyprland desktop portal. Open OBS once, set your recording destination and encoder, and check the audio device mute states. Choose a dedicated recording encoder in Advanced mode or High Quality / Indistinguishable in Simple mode.

| Shortcut | Action |
| --- | --- |
| Super+R while idle | Open the system picker. Recording starts after you share a source. |
| Super+R while recording | Pause or resume the same file. |
| Super+Ctrl+R | Stop and finalize the recording, or cancel a pending selection. |

Waybar shows a red **● REC** timer beside the clock during a NullVoid recording. Left-click to pause or resume, and right-click to stop and save. The amber **Ⅱ PAUSED** timer excludes time spent paused. It survives Waybar reloads and disappears when recording ends. If you pulled the update while the shortcut OBS instance was running, stop recording and exit that tray instance once so the new bridge loads on the next launch.

When OBS finishes saving, click the notification to open the recording folder. It shows the filename and duration. NullVoid uses ffprobe when available and falls back to the active recording timer. The **Open folder** button in notification history uses a local reference kept for up to 64 recordings in the current login session.

The picker offers the targets supported by the installed portal. Choose a workspace, window, monitor or region. A monitor captures everything visible on that display, potentially including notifications. Press Super+R again to retry a cancelled selection. Pending selections time out after two minutes.

The first shortcut launches a separate OBS tray instance using a temporary collection. It copies your current profile’s recording settings and global audio devices, including their mute states. Audio is independent of the visual selection. Existing scene overlays and per-scene sources are excluded. The shortcut controls only this instance. Quit it from the tray when finished or to pick up new OBS preferences. Your next shortcut will recreate it.

Run `nvctl record status` to check its state. For startup errors, inspect `$XDG_RUNTIME_DIR/nullvoid-obs/obs.log`. This directory is local to your login session. The integration does not require the OBS WebSocket server.

### Notifications

Click the Waybar bell, press **Super+Ctrl+N** or select the bell in Control Center. Click anywhere on a card to take the action shown at the top right. Saved recordings open their folder. For expired app notifications, the card opens the installed app when available, which may take you to its main window. **Show details** reveals selectable text for entries without a launch target. Type to search applications, titles and messages. Press **Ctrl+R** to refresh. Press **Esc** or repeat the shortcut to close. The list reads the current Mako history buffer and filters out NullVoid volume and brightness overlays. History is never saved by the panel.

**Open conversation** uses an exact, unique ChatGPT notification title match against local Codex thread names. The panel reads only IDs, names and archive status from the local state_5.sqlite database in read-only mode. No chat content is sent anywhere. Missing or ambiguous matches, renamed threads and unsupported database versions fall back to opening the app.

Click a new Quick Capture popup or its **Open note** history card to open the saved file in Obsidian. This also works for appends and daily notes. The last 64 file references stay in the private login runtime directory. Older entries without a reference open Obsidian.

### Power

Open **Super+I → Power** to adjust the inactivity timers. The desktop preset locks after 30 minutes, turns displays off after 45 minutes and suspends after 60 minutes. All three count from the last input. Set any timer to **0** to disable that step. The session also locks before sleep. Applications that inhibit idle can delay these actions.

### Obsidian Quick Capture

The default vault is `~/notes/knowledge-vault`. To use another vault, set `NULLVOID_VAULT` in the environment that launches Hyprland. To try it from a terminal, close any existing capture window and run the following command with the path to your vault.

~~~bash
NULLVOID_VAULT="$HOME/Documents/My Vault" ~/.local/bin/nv-panel capture
~~~

- Choose a destination with **Ctrl+1** for a new note, **Ctrl+2** for an existing note or **Ctrl+3** for today. **Ctrl+L** opens the folder or note picker.
- In Append or Today, open **Add to** with **Ctrl+H**. Search existing Markdown headings (# through ######) or leave **End of note** selected. Parent headings and line numbers help distinguish duplicates. The preview shows the selected section up to the next heading, including when the next heading is nested.
- Choose **Edit section** before typing an append draft. Click checkboxes to toggle tasks, edit the text, use **Ctrl+Z** to undo and **Ctrl+Enter** to save. The heading and other sections stay in place. **Cancel edit** returns to Append. Quick Capture blocks empty replacements and keeps your draft open if the note changes on disk. Copy your changes before canceling and reopening a conflicting section.
- **Continue list** appears when the section ends in a bullet, numbered item or checkbox. Leave it on for one item per plain line, or uncheck it to add regular Markdown. If the note changes while you write, review the refreshed section before saving again. Section previews support UTF-8 notes up to 8 MiB.
- Type `[[` to search by note name or folder. Use the arrow keys and Enter or Tab to link the selected note. Escape dismisses suggestions.
- Paste images with **Ctrl+V**. Click a thumbnail to enlarge it. Use **Ctrl+Shift+V** for plain text, **Ctrl+B** and **Ctrl+I** for emphasis, and **Ctrl+E** to inspect Markdown.
- **Ctrl+Enter** saves the note and referenced images. Discarding a draft drops pending attachments. Choose an existing vault-relative attachment directory or the vault root in Obsidian.
- Daily notes use `progress/1-daily/YYYY-MM-DD.md` with a fallback to an existing dated note at the root. Quick Capture writes Markdown directly. It does not run Obsidian plugins or templates.


### Desktop settings

**Opacity.** A glass level sets the terminal background and unfocused windows together. The window you're typing in stays 100 %, and terminal transparency is background-only (kitty), so text is never see-through. Every value can be fine-tuned in Settings › Opacity & Blur.

**Monitors.** Settings › Display & Input lists every connected monitor with dropdowns
filled from the modes it actually reports: resolution, refresh rate, scale, rotation. Changing
one asks "Keep these display settings?" and reverts by itself after 15 s if you can't see
the screen. Choices load after `user.lua`, so they always take effect. From a terminal:

```bash
nvctl monitor list --modes      # current vs. every available mode
nvctl monitor set DP-1 best     # highest refresh at the current resolution
nvctl monitor set DP-1 3440x1440@240
nvctl monitor reset DP-1        # back to automatic
```

`nvctl doctor` warns when any monitor runs below its best available refresh rate.

**HDR.** Each monitor row has an HDR switch (10-bit, `cm = "hdr"`) and an "SDR white level" in nits
(`sdr_max_luminance`, default 203 = BT.2408 reference white). Hyprland's own default is 80 nits,
which is why normal apps look much darker in HDR than in SDR mode; raise it to ~250–300 to match. Toggling HDR uses the same keep/revert countdown.
"Auto HDR for fullscreen games & video" (`render:cm_auto_hdr`) switches to HDR only while HDR
content is fullscreen. CLI: `nvctl monitor set DP-1 best --hdr on --sdr 250`.

**Bluetooth.** Settings › Bluetooth: power, your devices (connect/disconnect/forget, battery),
Scan + Pair for new ones. The bar icon opens that page (right-click toggles power).
Pairing registers a NoInputNoOutput agent in one bluetoothctl session (non-interactive
bluetoothctl never registers one), which covers headphones, mice, keyboards without PIN
entry and controllers. Devices that need a typed PIN: Advanced › Full Bluetooth manager.
CLI: `nvctl bt status|on|off|toggle|devices|scan|pair MAC|connect MAC|disconnect MAC|forget MAC`.

**GTK apps (Files/Nautilus, file pickers…).** nvctl writes `~/.config/gtk-4.0/gtk.css` and
`gtk-3.0/gtk.css` from the NullVoid palette and your accent (darker sidebar, graphite content,
soft accent selection, rounded menus). Settings › Appearance › GTK apps: on/off and icon theme
(Papirus-Dark recommended). Only those two files are managed; bookmarks etc. are untouched.
Restart an open app to see changes.

GTK 3 apps (the "Save as…" dialog in browsers, pavucontrol…) use the **adw-gtk3-dark** theme
(installed as `adw-gtk3-theme` on Fedora, `adw-gtk-theme` on Arch) so they read the same colors;
nvctl sets it via gsettings and the backup restores your previous GTK theme.

**Files › Open in Console → kitty.** Nautilus doesn't run a terminal command; it calls GNOME Console
over D-Bus (`org.gnome.Console` → `org.freedesktop.Application.Open`). NullVoid installs a user
D-Bus service file (`~/.local/share/dbus-1/services/org.gnome.Console.service`) that starts
`nv-console-bridge`, which opens kitty in that folder and exits when idle. Toggle in
Settings › Appearance › GTK apps. Side effect: anything else that launches GNOME Console gets kitty too.

**Music.** Any MPRIS player (Spotify, browsers, mpv…) shows in the bar. Click to play/pause, right-click for next, middle-click for previous, scroll for volume.

**Everything is scriptable** through `nvctl`:

```bash
nvctl set accent violet gaps.outer 16   # any setting, applied live
nvctl keys                              # every setting with its valid range
nvctl opacity set 85
nvctl wallpaper random
nvctl doctor                            # health check
```

## Files

```
~/.config/hypr/hyprland.lua          entry point (requires nullvoid/*)
~/.config/hypr/nullvoid/*.lua        look, animations, binds, rules, env (NVIDIA auto-detected)
~/.config/hypr/nullvoid/generated.lua  written by nvctl from settings.json
~/.config/hypr/user.lua              personal overrides and managed quick tools block
~/.config/hypr/nullvoid/outputs.lua  monitors picked in Settings (loaded after user.lua)
~/.config/nullvoid/settings.json     single source of truth for the settings app
```

## Verification (run before release)

```bash
python3 tests/check_config.py                    # Lua config × Hyprland 0.55/0.56/0.57 registries (60 runs)
python3 -B tests/notification_links.py
python3 -B tests/sections.py
python3 -m pytest tests/test_nvcore.py tests/test_sync.py tests/test_record.py                         # backend unit tests
bash tests/sandbox_install_test.sh "$(command -v Hyprland)"   # install → reinstall → bad-config → restore
```

The registries in `tests/registry/` are extracted from Hyprland's own source
(option names, types and ranges; dispatchers; rule effects; animation leaves).
`tests/hl_harness.lua` runs the real config against them.
