"""Review a portable desktop snapshot and publish selected text files to GitHub."""
from dataclasses import dataclass
import difflib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import nvcore as nv

PROJECT = "nullvoidlabs/nullvoid-hypr"
REMOTE = f"git@github.com:{PROJECT}.git"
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


@dataclass
class Review:
    base: str
    changes: dict
    diffs: dict
    bootstrap: bool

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

    def latest(self):
        self.repo.mkdir(exist_ok=True, parents=True, mode=0o700)
        if not (self.repo / "HEAD").exists():
            self.git("init", "--bare", "-q")
        self.git("fetch", "--no-tags", "--quiet", REMOTE, BRANCH)
        return self.git("rev-parse", "FETCH_HEAD").decode().strip()

    def review(self):
        files = snapshot(self.paths)
        base = self.latest()
        tracked = set(self.git("ls-tree", "-r", "--name-only", base).decode().splitlines())
        changes, diffs = {}, {}
        for name, text in files.items():
            old = self.git("show", f"{base}:{name}").decode() if name in tracked else ""
            if old == text:
                continue
            patch = list(difflib.unified_diff(old.splitlines(True), text.splitlines(True),
                                              "a/"+name, "b/"+name, n=3))
            if sensitive("".join(line[1:] for line in patch if line.startswith("+"))):
                raise ValueError(f"Private path or possible credential in {name}. Remove it before publishing.")
            changes[name] = text
            diffs[name] = "".join(line if line.endswith("\n") else line+"\n\\ No final newline\n" for line in patch)
        return Review(base, changes, diffs, "share/lib/nvsync.py" not in tracked)

    def publish(self, review, selected, message, dry_run=False):
        message = message.strip()
        if not message or sensitive(message) or len(message)>160:
            raise ValueError("Enter a short, public commit message without private details.")
        if not selected or not set(selected) <= review.changes.keys():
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
        return commit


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
        push.set_sensitive(bool(names and not missing and not busy and message.get_text().strip()))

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
        check.set_sensitive(True)
        check.set_label("Refresh")
        for row, _ in rows.values():
            files.remove(row)
        rows.clear()
        review = None
        if error:
            status.set_subtitle(GLib.markup_escape_text(str(error)))
        elif publishing:
            status.set_subtitle("Published to main · "+result[:8])
            message.set_text("Update NullVoid desktop settings")
            window.toast("Pushed to GitHub · "+result[:8])
        else:
            review = result
            status.set_subtitle("main · "+result.base[:8]+(" · Review changes below" if result.changes else " · Up to date"))
            for name, patch in result.diffs.items():
                plus = sum(line.startswith("+") for line in patch.splitlines())-1
                minus = sum(line.startswith("-") for line in patch.splitlines())-1
                row = Adw.ActionRow(title=name, activatable=True)
                box = Gtk.CheckButton(active=True, valign=Gtk.Align.CENTER)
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

    def start(publishing=False):
        nonlocal busy
        if busy:
            return
        busy = True
        check.set_sensitive(False)
        spin.start()
        files.set_visible(False)
        submit.set_visible(False)
        status.set_subtitle("Publishing reviewed files…" if publishing else "Comparing with main…")
        names, title = selected(), message.get_text()
        application.hold()

        def work():
            try:
                result = backend.publish(review, names, title) if publishing else backend.review()
            except Exception as e:
                GLib.idle_add(finish, None, str(e), publishing)
            else:
                GLib.idle_add(finish, result, None, publishing)

        # Wait for outstanding preference writes without blocking the GTK thread.
        window.applier.submit(lambda:threading.Thread(target=work, daemon=True).start())

    def confirm(*_):
        window._confirm("Publish to GitHub?",
                        f"Push {len(selected())} selected files to the public main branch of {PROJECT}?\n\n"
                        +message.get_text().strip(), "Push", lambda:start(True))

    message.connect("changed", update)
    check.connect("clicked", lambda *_:start())
    push.connect("clicked", confirm)
    return page
