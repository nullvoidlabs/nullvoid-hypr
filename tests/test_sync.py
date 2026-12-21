"""Two disposable desktops and a local Git remote. No external credentials needed."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "share/lib"))
import nvsync as sync
import nvcore as nv


def desktop(home):
    paths = nv.Paths(home)
    for name in sync.TARGETS:
        target = sync.destination(paths,name)
        target.parent.mkdir(exist_ok=True,parents=True)
        shutil.copy(ROOT/name, target)
    (paths.config/"hypr/user.lua").write_text("-- personal\n"+sync.read(ROOT/sync.TOOLS)+"-- keep me\n")
    lock = sync.destination(paths,sync.LOCK)
    lock.write_text(lock.read_text().replace("@IMAGE@",str(home/"my-lock.png")))
    settings = json.loads(sync.read(ROOT/sync.DESKTOP))
    settings["input"]["kb_layout"] = "fr"
    settings["wallpaper"]["current"] = str(home/"personal.png")
    settings["outputs"] = {"DP-1":{"mode":"preferred","scale":1.0}}
    nv.apply(settings, paths, live=False)
    sync.remember(paths,{name:sync.read(ROOT/name) for name in (*sync.TARGETS,sync.DESKTOP,sync.TOOLS)})
    return sync.Publisher(paths)


@pytest.fixture
def pair(tmp_path,monkeypatch):
    for name in ("XDG_CONFIG_HOME","XDG_DATA_HOME","HYPRLAND_INSTANCE_SIGNATURE"):
        monkeypatch.delenv(name,raising=False)
    monkeypatch.setenv("HOME",str(tmp_path))
    repo = tmp_path/"repo"
    repo.mkdir()
    for name in (*sync.TARGETS,sync.DESKTOP,sync.TOOLS):
        (repo/name).parent.mkdir(parents=True,exist_ok=True)
        shutil.copy(ROOT/name,repo/name)
    def git(*args):
        subprocess.run(["git","-C",str(repo),*args],check=True,capture_output=True)
    git("init","-b","main")
    git("add",".")
    git("-c","user.name=Test","-c","user.email=test@example.org","commit","-m","Desktop")
    remote = tmp_path/"remote.git"
    git("clone","--bare",".",str(remote))
    for key in ("REMOTE","FETCH"):
        monkeypatch.setattr(sync,key,str(remote))
    return desktop(tmp_path/"first"),desktop(tmp_path/"second")


def edit(pub,name,suffix):
    path = sync.destination(pub.paths,name)
    path.write_text(path.read_text()+suffix)


def send(pub):
    review = pub.review()
    return pub.publish(review,list(review.changes),"Update desktop")


def test_pull_portable(pair):
    first, second = pair
    before = nv.load(second.paths)
    assert not second.review(True).changes
    prefs = nv.load(first.paths)
    prefs["accent"] = "cyan"
    nv.save(prefs,first.paths)
    edit(first,"bin/nv-panel","\n# extra action\n")
    edit(first,sync.LOCK,"# new colour\n")
    user = first.paths.config/"hypr/user.lua"
    user.write_text(user.read_text().replace(sync.END,"-- added\n"+sync.END))
    send(first)
    review = second.review(True)
    assert set(review.changes)=={sync.DESKTOP,sync.LOCK,sync.TOOLS,"bin/nv-panel"}
    assert set(review.kinds.values())=={"Incoming"}
    assert "+-- added" in review.diffs[sync.TOOLS]
    backup = second.pull(review,list(review.changes),live=False)
    assert (backup/"manifest.json").is_file() and backup.stat().st_mode & 0o077==0
    assert os.access(second.paths.bin/"nv-panel",os.X_OK)
    assert str(second.paths.home/"my-lock.png") in sync.destination(second.paths,sync.LOCK).read_text()
    assert sync.destination(second.paths,sync.TOOLS).read_text().endswith("-- keep me\n")
    assert nv.load(second.paths)==dict(before,accent="cyan")
    assert not second.review().changes


def test_conflicts_and_stale_reviews(pair):
    a,b = pair
    edit(b,"bin/nv-panel","# local\n")
    edit(b,"bin/nvctl","# local\n")
    edit(a,"bin/nv-panel","# remote\n")
    edit(a,"bin/nv-settings","# remote\n")
    send(a)
    r=b.review(True)
    assert r.kinds=={"bin/nv-panel":"Both edited","bin/nvctl":"Local edits","bin/nv-settings":"Incoming"}
    b.pull(r,["bin/nv-settings"],live=False)
    assert sync.read(b.paths.bin/"nv-panel").endswith("# local\n")
    edit(b,"bin/nvctl","# later\n")
    with pytest.raises(ValueError,match="Local files"):
        b.pull(r,["bin/nvctl"],live=False)
    edit(a,"bin/nv-panel","# later\n")
    send(a)
    with pytest.raises(ValueError,match="GitHub changed"):
        b.pull(r,["bin/nv-panel"],live=False)


def test_rollback(tmp_path,monkeypatch):
    a,b = tmp_path/"one",tmp_path/"two"
    a.write_text("first")
    b.write_text("second")
    original = sync.replace
    def fail(path,text,mode):
        if path==b:
            raise OSError("disk full")
        original(path,text,mode)
    monkeypatch.setattr(sync,"replace",fail)
    with pytest.raises(OSError,match="disk full"):
        sync.apply_files(nv.Paths(tmp_path),{a:"new",b:"new"})
    assert (a.read_text(),b.read_text())==("first","second")


def test_login_notifications(pair, monkeypatch):
    a,b = pair
    calls, launches = [], []
    monkeypatch.setattr(sync.time,"sleep",lambda _:None)
    def invoke(args,timeout):
        calls.append(args)
        return subprocess.CompletedProcess(args,0,"default\n","")
    monkeypatch.setattr(nv,"run",invoke)
    monkeypatch.setattr(nv,"spawn",launches.append)
    previous = sync.common(b.paths)
    sync.login_check(b)
    edit(b,"bin/nv-panel","# local\n")
    sync.login_check(b)
    assert not calls
    edit(a,"bin/nv-panel","# elsewhere\n")
    edit(a,"bin/nvctl","# incoming\n")
    send(a)
    before = sync.snapshot(b.paths)
    sync.login_check(b)
    assert len(calls)==1 and calls[0][0]=="notify-send"
    assert "2 managed files" in calls[0][-1] and "1 edited on both" in calls[0][-1]
    assert launches==[[str(b.paths.bin/"nv-settings"),"--page","github"]]
    assert sync.snapshot(b.paths)==before and sync.common(b.paths)==previous
    sync.set_login_enabled(b.paths,False)
    assert sync.login_enabled(a.paths) and not sync.login_enabled(b.paths)
    sync.login_check(b)
    assert len(calls)==1
    sync.set_login_enabled(b.paths,True)
    r=b.review(True)
    b.pull(r,list(r.changes),live=False)
    sync.login_check(b)
    assert len(calls)==1


def test_login_network_retry(pair,monkeypatch):
    publisher,_=pair
    delays=[]
    monkeypatch.setattr(sync.time,"sleep",delays.append)
    def offline(**kwargs):
        raise RuntimeError("offline")
    monkeypatch.setattr(publisher,"review",offline)
    monkeypatch.setattr(sync,"notify_updates",lambda *_:pytest.fail("unexpected notification"))
    sync.login_check(publisher)
    assert delays==[8,20,60]


def test_session_starts_checker(pair,monkeypatch):
    a,_=pair
    calls=[]
    monkeypatch.setattr(nv,"spawn",calls.append)
    monkeypatch.setattr(nv,"in_hyprland",lambda:True)
    monkeypatch.setattr(nv,"have",lambda _:False)
    monkeypatch.setattr(nv,"nl_sync",lambda _:None)
    monkeypatch.setattr(nv,"POLKIT_AGENTS",[])
    nv.session_start(a.paths)
    assert calls==[[sys.executable,"-B",str(a.paths.share/"lib/nvsync.py"),"--login-check"]]
    sync.set_login_enabled(a.paths,False)
    nv.session_start(a.paths)
    assert len(calls)==1
