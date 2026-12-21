"""Drive the real nv-settings widgets and assert the backend state changes.
Run under Xvfb:  python3 tests/gui_wiring_test.py   (needs gi + Gtk4 + Adw)"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
home = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(home)
os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
os.environ["NULLVOID_LIB"] = str(ROOT / "share/lib")
sys.path.insert(0, str(ROOT / "share/lib"))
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


def settle(seconds=1.0):
    ctx = GLib.MainContext.default()
    end = time.time() + seconds
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.02)


def run_checks(app):
    win = app.props.active_window
    if win is None:
        return True  # not mapped yet; try again
    settle(0.5)
    w = win.widgets
    win.preset_buttons[80].set_active(True)
    settle(1.0)
    s = nv.load()
    check(s["opacity"]["terminal"] == 0.8 and s["opacity"]["inactive"] == 0.88, "glass 80% preset → terminal 0.8 / inactive 0.88")
    check("background_opacity 0.8" in nv.Paths.from_env().target("kitty").read_text(), "kitty config regenerated")
    check(round(w["opacity.terminal"].get_value()) == 80, "fine-tune spinner reflects preset")

    win.swatches["rose"].set_active(True)
    w["rounding"].set_value(7)
    w["shadow"].set_active(False)
    w["blur.strength"].set_selected(list(nv.BLUR_STRENGTH).index("ultra"))
    w["monitor.vrr"].set_selected(1)
    win.motion_checks["fluid"].set_active(True)
    w["terminal.font"].set_text("Iosevka Term")
    w["terminal.font"].emit("apply")
    w["input.kb_layout"].set_text("us; bad")
    w["input.kb_layout"].emit("apply")          # invalid → must be rejected
    settle(1.5)
    s = nv.load()
    check(s["accent"] == "rose", "accent swatch")
    check(s["rounding"] == 7, "rounding spinner")
    check(s["shadow"] is False, "shadow switch")
    check(s["blur"]["strength"] == "ultra", "blur combo")
    check(s["monitor"]["vrr"] == 1, "vrr combo (int values)")
    check(s["animations"] == "fluid", "motion radio")
    check(s["terminal"]["font"] == "Iosevka Term", "font entry")
    check(s["input"]["kb_layout"] == "us", "invalid kb layout rejected")
    gen = nv.Paths.from_env().target("hypr").read_text()
    check('"f2849a"' in gen and "rounding = 7" in gen and '"fluid"' in gen and "passes = 4" in gen,
          "generated.lua reflects GUI changes")
    win.reload_state()
    check(w["rounding"].get_value() == 7 and win.swatches["rose"].get_active(), "reload_state round-trips")
    win._toggle_focus()
    check(nv.focus_state() is not None and win.focus_btn.get_label() == "Stop", "focus start from GUI")
    win._toggle_focus()
    check(nv.focus_state() is None and win.focus_btn.get_label() == "Start", "focus stop from GUI")
    app.quit()
    return False


app = mod.App("glass")


def on_activate(a):
    GLib.timeout_add(300, run_checks, a)


app.connect("activate", on_activate)
app.run([sys.argv[0]])
print(json.dumps({"failures": failures}))
sys.exit(1 if failures else 0)
