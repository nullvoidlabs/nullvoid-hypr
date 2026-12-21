"""Review and sync selected portable desktop files with GitHub."""
from dataclasses import dataclass
import difflib
import hashlib
import time
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import nvcore as nv

PROJECT = "nullvoidlabs/nullvoid-hypr"
REMOTE = f"git@github.com:{PROJECT}.git"
FETCH = f"https://github.com/{PROJECT}.git"
BRANCH = "refs/heads/main"
TARGETS = (
    "bin/nv-settings", "bin/nv-panel", "bin/nvctl", "bin/nv-console-bridge",
    "share/lib/nvcore.py", "share/lib/nvnetwork.py", "share/lib/nvsync.py",
    "config/hypr/hyprland.lua", "config/hypr/hyprlock.conf",
    "config/kitty/kitty.conf", "config/kitty/nullvoid-theme.conf",
    "config/waybar/style.css", "config/swaylock/config",
) + tuple(f"config/hypr/nullvoid/{name}.lua" for name in
          "animations autostart binds env lib look monitors outputs rules".split())


def read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError(f"Expected a regular text file under 1 MiB: {path.name}")
    data = path.read_bytes().decode("utf-8")
    if "\0" in data:
        raise ValueError(f"Binary file skipped: {path.name}")
    return data


def snapshot(paths):
    files = {}
    for name in TARGETS:
        root, rel = name.split("/", 1)
        folder = getattr(paths, root)
        path = folder / rel
        if not path.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f"Outside the managed directory: {name}")
        files[name] = read(path)
    lock = "config/swaylock/config"
    files[lock] = re.sub(r"^image=.*$", "image=@IMAGE@", files[lock], flags=re.M)
    user = read(paths.config / "hypr/user.lua")
    start, end = "-- BEGIN NullVoid quick tools", "-- END NullVoid quick tools"
    if user.count(start) != 1 or user.count(end) != 1 or user.index(start) >= user.index(end):
        raise ValueError("Check the quick tools markers in hypr/user.lua.")
    files["share/quick-tools.lua"] = user[user.index(start):user.index(end)+len(end)] + "\n"
    raw = json.loads(read(paths.settings))
    if not isinstance(raw, dict) or not raw:
        raise ValueError("Missing desktop settings.")
    settings, warnings = nv.normalize(raw)
    if warnings:
        raise ValueError("Resolve invalid NullVoid settings before publishing.")
    settings["outputs"] = {}
    settings["input"]["kb_layout"] = "us"
    settings["wallpaper"].update(current="", dir="~/Pictures/Wallpapers")
    files["share/desktop.json"] = json.dumps(settings, indent=2, sort_keys=True) + "\n"
    return files


def sensitive(text):
    return (str(Path.home()) + "/" in text or
            re.search(r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY|github_pat_\w{20,}|gh[pousr]_\w{24,}|"
                      r"AKIA[A-Z0-9]{16}|(?:password|api[_-]?key|access[_-]?token|secret)\s*[:=]\s*['\"][^'\"]{4,}", text))


DESKTOP = "share/desktop.json"
TOOLS = "share/quick-tools.lua"
LOCK = "config/swaylock/config"
START, END = "-- BEGIN NullVoid quick tools", "-- END NullVoid quick tools"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def common(paths):
    path = paths.share / "github/common.json"
    return json.loads(read(path)) if path.exists() else {}


def remember(paths, files):
    state = common(paths)
    state.update({name: digest(text) for name, text in files.items()})
    nv.atomic_write(paths.share / "github/common.json", json.dumps(state, sort_keys=True))


def installed(root):
    """Seed per-file history from the installer, including preserved local preferences."""
    seed = {name: read(root/name) for name in (*TARGETS, TOOLS, DESKTOP)}
    remember(nv.Paths.from_env(), seed)


def destination(paths, name):
    if name == TOOLS:
        return paths.config / "hypr/user.lua"
    if name == DESKTOP:
        return paths.settings
    if name not in TARGETS:
        raise ValueError("Unmanaged file.")
    key, rel = name.split("/", 1)
    return getattr(paths, key) / rel


def localize(paths, name, text):
    path = destination(paths, name)
    if name.startswith("bin/") or name.endswith(".py"):
        compile(text, name, "exec")
    if name == TOOLS:
        if (not text.startswith(START+"\n") or not text.endswith(END+"\n")
                or text.count(START)!=1 or text.count(END)!=1):
            raise ValueError("Invalid quick tools block.")
        old = read(path)
        return old[:old.index(START)] + text[:-1] + old[old.index(END)+len(END):]
    if name == LOCK:
        local = [s for s in read(path).splitlines() if s.startswith("image=")]
        if len(local)!=1 or [s for s in text.splitlines() if s.startswith("image=")]!=["image=@IMAGE@"]:
            raise ValueError("Expected one portable Swaylock image setting.")
        return text.replace("image=@IMAGE@",local[0])
    if name == DESKTOP:
        raw = json.loads(text)
        settings, warnings = nv.normalize(raw)
        if warnings or raw != settings:
            raise ValueError("Incompatible desktop preset. Check your NullVoid version.")
        local = nv.load(paths)
        settings["outputs"] = local["outputs"]
        settings["input"]["kb_layout"] = local["input"]["kb_layout"]
        for key in ("current","dir"):
            settings["wallpaper"][key] = local["wallpaper"][key]
        return json.dumps(settings, indent=2, sort_keys=True)+"\n"
    return text


def verify_lua(paths, updates):
    folder = paths.config / "hypr"
    if not any(p.is_relative_to(folder) and p.suffix==".lua" for p in updates):
        return
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp)/"hypr"
        for path in [folder/"hyprland.lua", folder/"user.lua", *(folder/"nullvoid").glob("*.lua")]:
            target = staged/path.relative_to(folder)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(updates[path] if path in updates else read(path))
        result = nv.run(["Hyprland","--verify-config","--config",str(staged/"hyprland.lua")],timeout=15)
        if result.returncode or "config error" in result.stdout.lower():
            raise ValueError("Hyprland verification failed. No files were replaced.")


def replace(path, text, mode):
    if text is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(text.encode())
            tmp.flush()
            os.fchmod(tmp.fileno(), mode)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def apply_files(paths, updates):
    """Save originals in a private directory and roll back completed writes on failure."""
    originals = {}
    for path in updates:
        if path.is_symlink() or path.resolve()!=path.absolute():
            raise ValueError(f"Refusing a symlink in {path}.")
        originals[path] = (read(path),path.stat().st_mode & 0o777) if path.exists() else (None,0o644)
    updates = {p:t for p,t in updates.items() if t!=originals[p][0]}
    if not updates:
        raise ValueError("No portable changes to apply.")
    root = paths.share / "github/backups"
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    backup = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"),dir=root))
    manifest = {}
    for i,path in enumerate(updates):
        old,mode = originals[path]
        key = f"{i:02}-{path.name}"
        if old is not None:
            (backup/key).write_text(old)
        manifest[key] = dict(path=str(path), existed=old is not None, mode=oct(mode))
    (backup/"manifest.json").write_text(json.dumps(manifest,indent=2))
    done = []
    try:
        for path,text in updates.items():
            old,mode = originals[path]
            if (read(path) if path.exists() else None)!=old:
                raise ValueError(f"{path.name} changed during the pull.")
            replace(path,text,mode)
            done.append(path)
    except Exception as exc:
        failed = []
        for path in reversed(done):
            try:
                replace(path,*originals[path])
            except OSError:
                failed.append(path.name)
        if failed:
            raise RuntimeError(f"Restore {', '.join(failed)} from {backup}") from exc
        raise
    return backup


@dataclass
class Review:
    base: str
    changes: dict
    diffs: dict
    bootstrap: bool
    pulling: bool
    local: dict
    kinds: dict

    def incomplete(self, names):
        return (self.bootstrap and "bin/nv-settings" in names and "share/lib/nvsync.py" not in names)


class Publisher:
    """Use an isolated object store. No checkout, user index, remote config or force pushes."""
    def __init__(self, paths=None):
        self.paths = paths or nv.Paths.from_env()
        self.repo = self.paths.share / "github" / "objects.git"

    def git(self, *args, data=None, index=None):
        env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C",
                   GIT_SSH_COMMAND="ssh -F /dev/null -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10")
        if index:
            env["GIT_INDEX_FILE"] = str(index)
        for role in ("AUTHOR", "COMMITTER"):
            env[f"GIT_{role}_NAME"] = "nullvoidlabs"
            env[f"GIT_{role}_EMAIL"] = "78411974+nullvoidlabs@users.noreply.github.com"
        cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false",
               "--git-dir", str(self.repo), *args]
        try:
            result = subprocess.run(cmd, input=data, capture_output=True, env=env, timeout=45)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Git timed out. Check your connection, then refresh.") from None
        if result.returncode:
            reason = result.stderr.decode(errors="replace")
            if "publickey" in reason or "Host key verification" in reason:
                raise RuntimeError("Check your GitHub SSH key and github.com known hosts.")
            raise RuntimeError((reason.strip().splitlines() or ["Git failed. Refresh and retry."])[-1][:250])
        return result.stdout

    def latest(self, background=False):
        self.repo.mkdir(exist_ok=True, parents=True, mode=0o700)
        if not (self.repo / "HEAD").exists():
            self.git("init", "--bare", "-q")
        if background:
            # A concurrent manual preview or push must keep its own FETCH_HEAD.
            ref = "refs/nullvoid/login"
            self.git("fetch", "--no-tags", "--quiet", "--no-write-fetch-head",
                     FETCH, f"{BRANCH}:{ref}")
            return self.git("rev-parse", ref).decode().strip()
        self.git("fetch", "--no-tags", "--quiet", FETCH, BRANCH)
        return self.git("rev-parse", "FETCH_HEAD").decode().strip()

    def review(self, pulling=False, *, background=False):
        files = snapshot(self.paths)
        base = self.latest(background=background)
        tracked = set(self.git("ls-tree", "-r", "--name-only", base).decode().splitlines())
        changes, diffs, kinds, equal = {}, {}, {}, {}
        previous = common(self.paths)
        for name, text in files.items():
            old = self.git("show", f"{base}:{name}").decode() if name in tracked else ""
            if old == text:
                equal[name] = text
                continue
            if pulling and name not in tracked:
                raise ValueError(f"GitHub is missing {name}. Deletions are not synced.")
            if (not old and name in tracked) or "\0" in old or len(old.encode())>1024*1024:
                raise ValueError(f"Missing or unsupported GitHub file: {name}")
            prior = previous.get(name)
            kinds[name] = ("Unverified" if prior is None else "Incoming" if digest(text)==prior
                           else "Local edits" if digest(old)==prior else "Both edited")
            if background:
                continue
            if pulling:
                text,old = old,text
            patch = list(difflib.unified_diff(old.splitlines(True), text.splitlines(True),
                                              "a/"+name, "b/"+name, n=3))
            if not pulling and sensitive("".join(line[1:] for line in patch if line.startswith("+"))):
                raise ValueError(f"Private path or possible credential in {name}. Remove it before publishing.")
            changes[name] = text
            diffs[name] = "".join(line if line.endswith("\n") else line+"\n\\ No final newline\n" for line in patch)
        if not background:
            remember(self.paths,equal)
        return Review(base, changes, diffs, "share/lib/nvsync.py" not in tracked, pulling, files, kinds)

    def pull(self, review, selected, live=True):
        if not review.pulling or not selected or not set(selected)<=review.changes.keys():
            raise ValueError("Review incoming files first.")
        if self.latest()!=review.base:
            raise ValueError("GitHub changed. Refresh the pull preview.")
        paths = self.paths
        current = snapshot(paths)
        updates, reloads = {}, set()
        for name in selected:
            if current[name]!=review.local[name]:
                raise ValueError("Local files changed. Refresh the pull preview.")
            path = destination(paths, name)
            updates[path] = localize(paths,name,review.changes[name])
            if name==DESKTOP:
                settings = json.loads(updates[path])
                targets = nv.render_all(settings,paths)
                targets["console_service"] = nv.gen_console_service(settings,paths)
                for key,text in targets.items():
                    target = paths.target(key)
                    if (read(target) if target.exists() else None)!=text:
                        updates[target] = text
                        reloads.add(key)
            elif name.startswith("config/hypr/") or name==TOOLS:
                reloads.add("hypr")
            elif name.startswith("config/kitty/"):
                reloads.add("kitty")
            elif name.startswith("config/waybar/"):
                reloads.add("waybar_colors")
        verify_lua(paths,updates)
        if snapshot(paths)!=current:
            raise ValueError("The desktop changed during verification. Refresh and retry.")
        state = common(paths)
        state.update({k:digest(review.changes[k]) for k in selected})
        updates[paths.share/"github/common.json"] = json.dumps(state,sort_keys=True)
        backup = apply_files(paths,updates)
        if live:
            for fn in {nv.RELOADERS[k] for k in reloads if k in nv.RELOADERS}:
                fn()
            if DESKTOP in selected:
                nv.nl_sync(settings)
                nv.sync_icon_theme(settings)
        return backup



    def publish(self, review, selected, message, dry_run=False):
        message = message.strip()
        if not message or sensitive(message) or len(message)>160:
            raise ValueError("Enter a short, public commit message without private details.")
        if review.pulling or not selected or not set(selected) <= review.changes.keys():
            raise ValueError("Select reviewed files first.")
        if review.incomplete(selected):
            raise ValueError("Include nvsync.py with the first Settings update.")
        if self.latest() != review.base:
            raise ValueError("GitHub changed. Refresh and review the new diff.")
        files = snapshot(self.paths)
        if any(files[name] != review.changes[name] for name in selected):
            raise ValueError("Selected files changed locally. Refresh before pushing.")
        with tempfile.TemporaryDirectory(dir=self.repo.parent) as tmp:
            index = Path(tmp) / "index"
            self.git("read-tree", review.base, index=index)
            for name in selected:
                oid = self.git("hash-object", "-w", "--stdin", data=review.changes[name].encode()).decode().strip()
                mode = "100755" if name.startswith("bin/") else "100644"
                self.git("update-index", "--add", "--cacheinfo", mode, oid, name, index=index)
            tree = self.git("write-tree", index=index).decode().strip()
        commit = self.git("commit-tree", tree, "-p", review.base, "-m", message).decode().strip()
        flags = ["--dry-run"] if dry_run else []
        self.git("push", "--no-follow-tags", *flags, REMOTE, f"{commit}:{BRANCH}")
        if not dry_run:
            remember(self.paths,{name:review.changes[name] for name in selected})
        return commit


def login_enabled(paths):
    return not (paths.share / "github/login-check.disabled").exists()


def set_login_enabled(paths, enabled):
    flag = paths.share / "github/login-check.disabled"
    if enabled:
        flag.unlink(missing_ok=True)
    else:
        flag.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        flag.touch(mode=0o600)


def notify_updates(paths, kinds):
    incoming = sum(kind == "Incoming" for kind in kinds.values())
    conflicts = sum(kind == "Both edited" for kind in kinds.values())
    total = incoming + conflicts
    if not total:
        return
    title = "NullVoid updates available"
    body = f"GitHub has changes to {total} managed file{'s' if total != 1 else ''}."
    if conflicts:
        body += f" {conflicts} edited on both machines."
    body += "\nSuper+I → GitHub → Pull from GitHub"
    result = nv.run(["notify-send", "-a", "NullVoid", "-i", "software-update-available",
                     "-t", "12000", "--action=default=Review changes", "--", title, body],
                    timeout=20)
    if result.returncode == 0 and result.stdout.strip() == "default":
        nv.spawn([str(paths.bin / "nv-settings"), "--page", "github"])
    elif result.returncode not in (0, 127):
        # Older libnotify versions may not support actions.
        nv.notify(title, body, timeout_ms=12000)


def login_check(publisher):
    """One detached check. Give the session and network time to start."""
    paths = publisher.paths
    for delay in (8, 20, 60):
        if not login_enabled(paths):
            return
        time.sleep(delay)
        if not login_enabled(paths):
            return
        try:
            review = publisher.review(pulling=True, background=True)
        except RuntimeError:  # Git could not reach the remote yet.
            continue
        except (OSError, ValueError):
            # Missing local tools or unreviewable files do not imply an update.
            return
        if login_enabled(paths):
            notify_updates(paths, review.kinds)
        return


def github_page(window):
    import threading
    from gi.repository import Adw, GLib, Gtk, Gdk

    application = window.get_application()
    page = Adw.PreferencesPage()
    repo = window.group("Public repository")
    page.add(repo)
    status = Adw.ActionRow(title=PROJECT, subtitle="Compare this desktop with main on GitHub.")
    repo.add(status)
    spin = Gtk.Spinner()
    check = Gtk.Button(label="Check changes", valign=Gtk.Align.CENTER)
    status.add_suffix(spin)
    status.add_suffix(check)
    pull = Gtk.Button(label="Pull from GitHub", valign=Gtk.Align.CENTER)
    pull.set_tooltip_text("Preview incoming changes before applying")
    status.add_suffix(pull)
    files = window.group("Changes", "Open a file to review its diff. Uncheck files to leave them out.")
    page.add(files)
    submit = window.group("Publish to main")
    page.add(submit)
    message = Adw.EntryRow(title="Commit message")
    message.set_text("Update NullVoid desktop settings")
    submit.add(message)
    action = Adw.ActionRow(title="Ready for review")
    push = Gtk.Button(label="Push to GitHub", valign=Gtk.Align.CENTER)
    push.add_css_class("suggested-action")
    action.add_suffix(push)
    submit.add(action)
    info = window.group("What gets shared",
        "Managed Hyprland, Kitty, Waybar and Swaylock source files, NullVoid apps, the quick tools block "
        "and portable settings. Other user.lua overrides, display pins, wallpaper paths, images, "
        "notifications and vault contents stay local. Check the diff for private text before publishing.")
    page.add(info)
    link = Gtk.LinkButton.new_with_label("https://github.com/"+PROJECT, "Open repository")
    info.add(link)
    backend = Publisher()
    login = Adw.SwitchRow(title="Check for updates at login",
                          subtitle="Notify me about GitHub changes on this computer. Apply updates manually.")
    login.set_active(login_enabled(backend.paths))

    def toggle_login(row, *_):
        try:
            set_login_enabled(backend.paths, row.get_active())
        except OSError as exc:
            with row.handler_block(toggle_id):
                row.set_active(login_enabled(backend.paths))
            window.toast(str(exc))

    toggle_id = login.connect("notify::active", toggle_login)
    repo.add(login)
    backup_root = backend.paths.share / "github/backups"
    backups = Gtk.LinkButton.new_with_label(backup_root.as_uri(), "Open pull backups")
    backups.set_visible(backup_root.is_dir())
    info.add(backups)
    rows = {}
    review = None
    busy = False
    files.set_visible(False)
    submit.set_visible(False)

    def selected():
        return [name for name, (_, box) in rows.items() if box.get_active()]

    def update(*_):
        names = selected()
        action.set_title(f"{len(names)} of {len(rows)} files selected")
        missing = review and review.incomplete(names)
        action.set_subtitle("Include nvsync.py with the first Settings update." if missing else "")
        push.set_sensitive(bool(names and not missing and not busy and (review.pulling or message.get_text().strip())))

    def preview(name):
        dialog = Gtk.Window(title=name, transient_for=window, modal=True, default_width=850, default_height=600)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.append(Gtk.HeaderBar())
        scroll = Gtk.ScrolledWindow(vexpand=True)
        text = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, left_margin=14,
                            right_margin=14, top_margin=12, bottom_margin=12)
        buf = text.get_buffer()
        tags = {k:buf.create_tag(None, foreground=v) for k,v in
                [("+","#91dcad"),("-","#ff999f"),("@","#b5a7ff")]}
        for line in review.diffs[name].splitlines(True):
            if line[0] in tags:
                buf.insert_with_tags(buf.get_end_iter(), line, tags[line[0]])
            else:
                buf.insert(buf.get_end_iter(), line)
        scroll.set_child(text)
        root.append(scroll)
        dialog.set_child(root)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _,k,*a: (dialog.close() or True) if k==Gdk.KEY_Escape else False)
        dialog.add_controller(keys)
        dialog.present()

    def finish(result, error, publishing):
        # Keep the worker alive if Settings was closed while publishing.
        try:
            if window.get_application():
                show_result(result, error, publishing)
        finally:
            application.release()
        return False

    def show_result(result, error, publishing):
        nonlocal busy, review
        busy = False
        spin.stop()
        window.set_sensitive(True)
        check.set_sensitive(True)
        pull.set_sensitive(True)
        check.set_label("Check changes")
        for row, _ in rows.values():
            files.remove(row)
        rows.clear()
        review = None
        if error:
            status.set_subtitle(GLib.markup_escape_text(str(error)))
        elif publishing=="pull":
            status.set_subtitle("Pulled selected files. Reopen Settings to use updated code.")
            backups.set_visible(True)
            status.set_tooltip_text("Backup: "+str(result))
            window.reload_state()
            window._apply_css()
            window.toast("Pull complete · Backup saved")
        elif publishing:
            status.set_subtitle("Published to main · "+result[:8])
            message.set_text("Update NullVoid desktop settings")
            window.toast("Pushed to GitHub · "+result[:8])
        else:
            review = result
            incoming = result.pulling
            files.set_title("GitHub → This computer" if incoming else "This computer → GitHub")
            files.set_description("Open a file to review. Only " + ("incoming changes" if incoming else "local edits")
                                  + " are preselected. Selecting other files overwrites the destination.")
            submit.set_title("Apply to this computer" if incoming else "Publish to main")
            message.set_visible(not incoming)
            push.set_label("Apply selected" if incoming else "Push to GitHub")
            status.set_subtitle("main · "+result.base[:8]+(" · Review changes below" if result.changes else " · Up to date"))
            for name, patch in result.diffs.items():
                plus = sum(line.startswith("+") for line in patch.splitlines())-1
                minus = sum(line.startswith("-") for line in patch.splitlines())-1
                kind = result.kinds[name]
                row = Adw.ActionRow(title=name, subtitle=kind, activatable=True)
                box = Gtk.CheckButton(active=kind==("Incoming" if incoming else "Local edits"), valign=Gtk.Align.CENTER)
                box.set_tooltip_text("Include "+name)
                box.connect("toggled", update)
                row.add_prefix(box)
                count = Gtk.Label(label=f"+{plus}   −{minus}")
                count.add_css_class("dim-label")
                row.add_suffix(count)
                row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
                row.connect("activated", lambda _,n=name:preview(n))
                rows[name] = (row, box)
                files.add(row)
            if review.bootstrap and "share/lib/nvsync.py" in rows:
                message.set_text("Add GitHub review and push to NullVoid Settings")
        submit.set_visible(bool(rows))
        files.set_visible(bool(rows))
        update()

    def start(publishing=False, incoming=False):
        nonlocal busy
        if busy:
            return
        busy = True
        check.set_sensitive(False)
        pull.set_sensitive(False)
        status.set_tooltip_text(None)
        if publishing=="pull":
            window.set_sensitive(False)
        spin.start()
        files.set_visible(False)
        submit.set_visible(False)
        status.set_subtitle("Backing up and applying…" if publishing=="pull" else
                            "Publishing reviewed files…" if publishing else "Comparing with main…")
        names, title = selected(), message.get_text()
        application.hold()

        def work():
            try:
                if publishing=="pull":
                    result = backend.pull(review,names)
                elif publishing:
                    result = backend.publish(review,names,title)
                else:
                    result = backend.review(pulling=incoming)
            except Exception as e:
                GLib.idle_add(finish, None, str(e), publishing)
            else:
                GLib.idle_add(finish, result, None, publishing)

        # Wait for outstanding preference writes without blocking the GTK thread.
        if publishing=="pull":
            window.applier.submit(work)
        else:
            window.applier.submit(lambda:threading.Thread(target=work, daemon=True).start())

    def confirm(*_):
        if review.pulling:
            conflicts = [n for n in selected() if review.kinds[n]!="Incoming"]
            warning = ("\n\nThis replaces local or unverified edits in " + ", ".join(conflicts)) if conflicts else ""
            window._confirm("Apply GitHub changes?",
                            f"Replace {len(selected())} local files from {PROJECT} at {review.base[:8]}? "
                            "A private backup will be saved in ~/.local/share/nullvoid/github/backups. "
                            "Selected scripts and configuration can run code. Review each diff first."+warning,
                            "Apply", lambda:start("pull"))
            return
        conflicts = [n for n in selected() if review.kinds[n]!="Local edits"]
        warning = ("\n\nThis overwrites incoming or unverified changes in " + ", ".join(conflicts)) if conflicts else ""
        window._confirm("Publish to GitHub?",
                        f"Push {len(selected())} selected files to the public main branch of {PROJECT}?\n\n"
                        +message.get_text().strip()+warning, "Push", lambda:start(True))

    message.connect("changed", update)
    check.connect("clicked", lambda *_:start())
    pull.connect("clicked", lambda *_:start(incoming=True))
    push.connect("clicked", confirm)
    return page


if __name__ == "__main__" and sys.argv[1:] == ["--login-check"]:
    login_check(Publisher())
