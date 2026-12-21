"""Bluetooth page driven through its real widgets against tests/fake_bluetoothctl.py.
Run under Xvfb. Optional argv[1]: screenshot path."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
tmp = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(tmp)
os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
os.environ["NULLVOID_LIB"] = str(ROOT / "share/lib")
bindir = tmp / "bin"
bindir.mkdir()
for name in ("bluetoothctl", "rfkill"):
    (bindir / name).symlink_to(ROOT / "tests/fake_bluetoothctl.py")
os.environ["PATH"] = f"{bindir}:{os.environ['PATH']}"
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "share/lib"))
from test_nvcore import BT_STATE  # noqa: E402
state = tmp / "bt.json"
state.write_text(json.dumps(BT_STATE))
os.environ["FAKE_BT_STATE"] = str(state)
import nvcore as nv  # noqa: E402
nv.apply(dict(nv.DEFAULTS), live=False)

loader = importlib.machinery.SourceFileLoader("nvsettings", str(ROOT / "bin/nv-settings"))
spec = importlib.util.spec_from_loader("nvsettings", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
from gi.repository import GLib  # noqa: E402

failures = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def settle(seconds):
    ctx = GLib.MainContext.default()
    end = time.time() + seconds
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.02)


def wait_idle(win, limit=25):
    end = time.time() + limit
    while time.time() < end and (win.bt_busy or win.bt_scanning):
        settle(0.2)
    settle(1.2)  # refresh thread + idle fill


def titles(rows):
    return [r.get_title() for r in rows]


def run(app):
    win = app.props.active_window
    if win is None:
        return True
    settle(1.5)
    check(win.bt_power_row.get_active() and win.bt_power_row.get_subtitle() == "test-desktop", "power on, controller name shown")
    check(titles(win.bt_paired_rows) == ["WH-1000XM5", "MX Master 3S"], "paired devices listed, connected first")
    check("70% battery" in win.bt_paired_rows[0].get_subtitle(), "battery shown for connected headset")

    mouse = next(d for d in nv.bt_devices() if d["name"] == "MX Master 3S")
    win._bt_run(nv.bt_connect, mouse["mac"])
    wait_idle(win)
    check(win.bt_paired_rows[1].get_subtitle().startswith("Connected") or
          win.bt_paired_rows[0].get_subtitle().startswith("Connected"), "connect mouse")
    check(all(d["connected"] for d in nv.bt_devices() if d["paired"]), "both paired devices connected")

    win._bt_scan()
    wait_idle(win)
    nearby = titles(win.bt_nearby_rows)
    check(nearby == ["Keychron K8"], f"scan finds named device only (got {nearby})")
    if len(sys.argv) > 1:
        subprocess.run(["import", "-window", "root", sys.argv[1]], check=False)

    win._bt_run(nv.bt_pair, "F4:4E:FC:77:88:99")
    wait_idle(win, 40)
    kb = next(d for d in nv.bt_devices() if d["name"] == "Keychron K8")
    check(kb["paired"] and kb["connected"], "pair keyboard (needs agent) via session")
    check("Keychron K8" in titles(win.bt_paired_rows), "keyboard moved to My devices")

    win._bt_run(nv.bt_forget, kb["mac"])
    wait_idle(win)
    check("Keychron K8" not in titles(win.bt_paired_rows), "forget removes it")

    win.bt_power_row.set_active(False)
    wait_idle(win)
    check(not nv.bt_status()["powered"] and titles(win.bt_paired_rows) == ["Bluetooth is off"], "power off")
    check(not win.bt_scan_btn.get_sensitive(), "scan disabled while off")
    win.bt_power_row.set_active(True)
    wait_idle(win)
    check(nv.bt_status()["powered"], "power back on")
    app.quit()
    return False


app = mod.App("bluetooth")
app.connect("activate", lambda a: GLib.timeout_add(300, run, a))
app.run([sys.argv[0]])
print(json.dumps({"failures": failures}))
sys.exit(1 if failures else 0)
