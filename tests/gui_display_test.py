"""Display page: per-monitor dropdowns + keep/revert countdown, driven through the
real widgets with fake `hyprctl monitors` data. Run under Xvfb.
Optional argv[1]: path to save a screenshot of the page (needs ImageMagick `import`)."""
import copy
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
os.environ["HOME"] = tempfile.mkdtemp()
os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
os.environ["NULLVOID_LIB"] = str(ROOT / "share/lib")
os.environ["NULLVOID_REVERT_SECONDS"] = "2"
sys.path.insert(0, str(ROOT / "share/lib"))
import nvcore as nv  # noqa: E402

FAKE = json.loads((ROOT / "tests/fake_monitors.json").read_text())
nv.hyprctl_json = lambda *a: copy.deepcopy(FAKE) if a[:1] == ("monitors",) else None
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


def rows(win):
    return {r.nv_name: r for r in win.mon_rows if hasattr(r, "nv_name")}


def run(app):
    win = app.props.active_window
    if win is None:
        return True
    settle(0.6)
    r = rows(win)
    check(set(r) == {"DP-1", "DP-2"}, "one row per monitor")
    check("240 Hz available" in r["DP-1"].get_subtitle(), "DP-1 at 60 Hz shows '240 Hz available' warning")
    check("available" not in r["DP-2"].get_subtitle() or "360 Hz available" in r["DP-2"].get_subtitle(),
          "DP-2 subtitle sane")
    ctl = r["DP-1"].nv_ctl
    check(ctl["res"][ctl["res_row"].get_selected()] == (3440, 1440), "resolution preselected = live (3440x1440)")
    check(round(ctl["rates"][ctl["rate_row"].get_selected()]) == 60, "refresh preselected = live (60 Hz)")
    check(ctl["rate_row"].get_model().get_string(0) == "240 Hz", "refresh list starts at 240 Hz")

    if len(sys.argv) > 1:
        settle(0.3)
        subprocess.run(["import", "-window", "root", sys.argv[1]], check=False)

    # pick 240 Hz → pinned + countdown; let it time out → reverted
    ctl["rate_row"].set_selected(0)
    settle(1.0)
    out = nv.load()["outputs"].get("DP-1")
    check(out and out["mode"] == "3440x1440@239.99", "choosing 240 Hz pins DP-1 3440x1440@239.99")
    check(win.revert is not None and win.revert["name"] == "DP-1", "keep/revert countdown shown")
    settle(3.2)
    check(win.revert is None and "DP-1" not in nv.load()["outputs"], "no answer → reverted automatically")

    # pick again, press Keep
    r = rows(win)
    ctl = r["DP-1"].nv_ctl
    ctl["rate_row"].set_selected(0)
    settle(1.0)
    win._on_revert_response(None, "keep")
    settle(3.0)
    check(nv.load()["outputs"].get("DP-1", {}).get("mode") == "3440x1440@239.99", "Keep → setting stays")
    check("pinned" in rows(win)["DP-1"].get_subtitle(), "row shows pinned after keep")

    # resolution change refills refresh list with that resolution's rates (highest first)
    ctl = rows(win)["DP-1"].nv_ctl
    ctl["res_row"].set_selected(ctl["res"].index((2560, 1440)))
    settle(1.0)
    check(ctl["rates"] == [239.97, 59.95], "2560x1440 offers 240/60 Hz")
    check(nv.load()["outputs"]["DP-1"]["mode"] == "2560x1440@239.97", "resolution change pins best rate")
    win._on_revert_response(None, "revert")
    settle(1.0)
    check(nv.load()["outputs"]["DP-1"]["mode"] == "3440x1440@239.99", "Revert restores previous pin (not default)")

    # DP-2 keeps its rotation and position when only refresh changes
    ctl2 = rows(win)["DP-2"].nv_ctl
    ctl2["rate_row"].set_selected(0)
    settle(1.0)
    win._on_revert_response(None, "keep")
    o2 = nv.load()["outputs"]["DP-2"]
    check(o2["mode"] == "1920x1080@360.00" and o2["transform"] == 1 and o2["position"] == "3440x-240",
          "DP-2 → 360 Hz keeps portrait rotation and position")
    gen = nv.Paths.from_env().target("hypr").read_text()
    check('mode = "1920x1080@360.00"' in gen and 'mode = "3440x1440@239.99"' in gen, "generated.lua carries both pins")

    # HDR toggle goes through the same keep/revert path; SDR slider only active with HDR on
    ctl = rows(win)["DP-1"].nv_ctl
    check(not ctl["sdr_row"].get_sensitive(), "SDR brightness disabled while HDR is off")
    ctl["hdr_row"].set_active(True)
    settle(1.0)
    check(nv.load()["outputs"]["DP-1"]["hdr"] is True and win.revert is not None, "HDR on → pinned + countdown")
    check(ctl["sdr_row"].get_sensitive(), "SDR brightness enabled with HDR on")
    check(int(ctl["sdr_row"].get_value()) == 203, "SDR white defaults to 203 nits (not Hyprland's dim 80)")
    ctl["sdr_row"].set_value(260)
    settle(1.0)
    win._on_revert_response(None, "keep")
    settle(0.8)
    o = nv.load()["outputs"]["DP-1"]
    check(o["hdr"] is True and o["sdr_white"] == 260, "HDR + SDR white 260 nits kept")
    check('hdr = true' in nv.Paths.from_env().target("hypr").read_text(), "generated.lua has hdr = true")
    if len(sys.argv) > 2:
        rows(win)["DP-1"].set_expanded(True)
        settle(0.5)
        subprocess.run(["import", "-window", "root", sys.argv[2]], check=False)

    # Reset
    win._reset_monitor("DP-1")
    settle(0.8)
    check("DP-1" not in nv.load()["outputs"], "Reset forgets DP-1")
    app.quit()
    return False


app = mod.App("display")
app.connect("activate", lambda a: GLib.timeout_add(300, run, a))
app.run([sys.argv[0]])
print(json.dumps({"failures": failures}))
sys.exit(1 if failures else 0)
