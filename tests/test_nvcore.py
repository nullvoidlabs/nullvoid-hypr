import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "share/lib"))
import nvcore as nv  # noqa: E402
import nvmigrate as mig  # noqa: E402

import shutil
LUA = shutil.which("lua5.4") or "lua"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for v in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "HYPRLAND_INSTANCE_SIGNATURE"):
        monkeypatch.delenv(v, raising=False)
    # Never touch real processes from tests.
    monkeypatch.setattr(nv, "run", lambda argv, timeout=5, input=None: subprocess.CompletedProcess(argv, 1, "", ""))
    monkeypatch.setattr(nv, "spawn", lambda argv, env=None: 4242)
    return nv.Paths.from_env()


def lua_eval_json(code: str):
    """Run Lua that returns a table; return it as Python via a tiny JSON encoder."""
    enc = r'''
local function enc(v)
  local t = type(v)
  if t == "table" then
    local keys = {}
    for k in pairs(v) do keys[#keys+1] = k end
    table.sort(keys)
    local parts = {}
    for _, k in ipairs(keys) do parts[#parts+1] = enc(tostring(k)) .. ":" .. enc(v[k]) end
    return "{" .. table.concat(parts, ",") .. "}"
  elseif t == "string" then return '"' .. v:gsub('[%c"\\]', function(c) return string.format("\\u%04x", c:byte()) end) .. '"'
  elseif t == "boolean" then return tostring(v)
  else return string.format("%.10g", v) end
end
'''
    r = subprocess.run([LUA, "-e", enc + "io.write(enc((function() " + code + " end)()))"],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


# ── settings model ──────────────────────────────────────────────────────────
def test_defaults_are_valid():
    s, warns = nv.normalize(copy.deepcopy(nv.DEFAULTS))
    assert warns == []
    assert s == nv.DEFAULTS


def test_every_spec_key_has_a_default():
    for key in nv.SPEC:
        nv._get(nv.DEFAULTS, key)
        nv.coerce(key, nv._get(nv.DEFAULTS, key))


def test_lua_fallback_defaults_match_python():
    """lib.lua's built-in defaults must equal what nvctl generates from DEFAULTS,
    otherwise a missing generated.lua would silently change the look."""
    lib = (ROOT / "config/hypr/nullvoid/lib.lua").read_text()
    code = "hl = nil\nlocal M = (function()\n" + lib.replace("local ok, gen = pcall(require, \"nullvoid/generated\")",
                                                            "local ok, gen = false, nil") + "\nend)()\nreturn M.defaults"
    lua_defaults = lua_eval_json(code)
    py = json.loads(json.dumps(nv.hypr_data(nv.DEFAULTS)))
    assert lua_defaults == py


@pytest.mark.parametrize("key,raw,expected", [
    ("opacity.terminal", "90", 0.9), ("opacity.terminal", "90%", 0.9), ("opacity.terminal", 0.85, 0.85),
    ("gaps.inner", "7", 7), ("blur.enabled", "off", False), ("blur.enabled", "yes", True),
    ("accent", "VIOLET", "violet"), ("monitor.scale", "auto", "auto"), ("monitor.scale", "1.25", 1.25),
    ("input.kb_layout", "us,de", "us,de"), ("terminal.size", "13.5", 13.5),
])
def test_coerce_ok(key, raw, expected):
    assert nv.coerce(key, raw) == expected


@pytest.mark.parametrize("key,raw", [
    ("opacity.terminal", "0.2"), ("gaps.inner", "-1"), ("gaps.inner", "abc"), ("blur.enabled", "maybe"),
    ("accent", "neon"), ("nope", "1"), ("monitor.scale", "9"), ("input.kb_layout", "us; rm -rf"),
    ("terminal.font", 'Mono"\ninclude /etc/passwd'), ("rounding", "21"), ("gaps.inner", True),
    ("opacity.active", "nan"), ("wallpaper.dir", "a\nb"),
])
def test_coerce_rejects(key, raw):
    with pytest.raises(nv.SettingError):
        nv.coerce(key, raw)


def test_normalize_drops_bad_values_keeps_good():
    s, warns = nv.normalize({"rounding": 999, "gaps": {"inner": 3}, "junk": 1, "accent": "rose"})
    assert s["rounding"] == nv.DEFAULTS["rounding"]
    assert s["gaps"]["inner"] == 3 and s["accent"] == "rose"
    assert len(warns) == 1 and "rounding" in warns[0]
    assert "junk" not in s


def test_corrupt_settings_file_falls_back(home):
    home.settings.parent.mkdir(parents=True)
    home.settings.write_text("{not json")
    assert nv.load(home) == nv.DEFAULTS


# ── glass presets ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("level", nv.GLASS_LEVELS)
def test_glass_levels_roundtrip(level):
    s = nv.apply_glass(nv.DEFAULTS, level)
    assert nv.glass_level(s) == level
    assert s["opacity"]["active"] == 1.0
    assert s["opacity"]["terminal"] == level / 100
    assert s["opacity"]["terminal"] <= s["opacity"]["inactive"] <= 1.0
    assert nv.normalize(s)[1] == []


def test_glass_rejects_unknown_level():
    with pytest.raises(nv.SettingError):
        nv.apply_glass(nv.DEFAULTS, 42)


# ── generators ──────────────────────────────────────────────────────────────
def all_variants():
    yield nv.DEFAULTS
    for a in nv.ACCENTS:
        s = copy.deepcopy(nv.DEFAULTS); s["accent"] = a; yield s
    s = copy.deepcopy(nv.DEFAULTS); s["monitor"]["scale"] = 1.5; s["input"]["sensitivity"] = -0.35; yield s


@pytest.mark.parametrize("s", list(all_variants()))
def test_generated_lua_roundtrips(s, tmp_path):
    f = tmp_path / "g.lua"
    f.write_text(nv.gen_hypr(s))
    got = lua_eval_json(f"return dofile({json.dumps(str(f))})")
    assert got == json.loads(json.dumps(nv.hypr_data(s)))


def test_lua_literal_escapes_strings(tmp_path):
    f = tmp_path / "x.lua"
    f.write_text("return " + nv.lua_literal({"a": 'q"uo\\te\nnl'}))
    assert lua_eval_json(f"return dofile({json.dumps(str(f))})") == {"a": 'q"uo\\te\nnl'}


def test_waybar_config_is_valid_json(home):
    text = nv.gen_waybar_config_text(nv.DEFAULTS, home)
    body = "\n".join(line for line in text.splitlines() if not line.startswith("//"))
    cfg = json.loads(body)
    builtin = {"hyprland/workspaces", "hyprland/window", "clock", "cpu", "memory", "battery",
               "pulseaudio", "network", "bluetooth", "tray"}
    for mod in cfg["modules-left"] + cfg["modules-center"] + cfg["modules-right"]:
        assert mod in cfg, f"module {mod} has no config"
        assert mod in builtin or mod.startswith("custom/")
    assert str(home.nvctl) in cfg["custom/music"]["exec"]


def test_waybar_toggles(home):
    s = copy.deepcopy(nv.DEFAULTS)
    s["bar"].update(music=False, gpu=False, system=False, position="bottom")
    cfg = nv.gen_waybar_config(s, home)
    assert "custom/music" not in cfg["modules-right"] and "custom/gpu" not in cfg["modules-right"]
    assert "cpu" not in cfg["modules-right"] and cfg["position"] == "bottom"


def test_waybar_colors_define_everything_style_uses():
    css = (ROOT / "config/waybar/style.css").read_text()
    import re
    used = set(re.findall(r"@([a-z_0-9]+)", css)) - {"import"}
    defined = set(re.findall(r"@define-color ([a-z_0-9]+)", nv.gen_waybar_colors(nv.DEFAULTS)))
    assert used <= defined, used - defined


def test_hypridle_respects_zero(home):
    s = copy.deepcopy(nv.DEFAULTS)
    s["idle"].update(lock_minutes=0, screen_off_minutes=5, suspend_minutes=0)
    out = nv.gen_hypridle(s, home)
    assert out.count("listener {") == 1 and "timeout = 300" in out
    assert "{" not in out.split("lock_cmd")[1].split("\n")[0]  # no braces inside hyprlang values


def test_hyprlock_colors_defines_used_vars():
    import re
    used = set(re.findall(r"\$([a-z0-9]+)", (ROOT / "config/hypr/hyprlock.conf").read_text())) - {"FAIL", "ATTEMPTS", "USER"}
    defined = set(re.findall(r"^\$([a-z0-9]+) =", nv.gen_hyprlock_colors(nv.DEFAULTS), re.M))
    assert used <= defined, used - defined


# ── apply / files ───────────────────────────────────────────────────────────
def test_apply_writes_all_targets_idempotently(home):
    changed = nv.apply(dict(nv.DEFAULTS), home, live=False)
    assert sorted(changed) == sorted([*nv.render_all(nv.DEFAULTS, home), "console_service"])
    for name in changed:
        assert home.target(name).is_file()
    assert nv.apply(None, home, live=False) == []
    s = nv.set_values([("accent", "amber")], home, live=False)
    assert s["accent"] == "amber"
    assert "e8bf73" in home.target("hypr").read_text()
    assert json.loads(home.settings.read_text())["accent"] == "amber"


def test_set_values_rejects_and_leaves_file_untouched(home):
    nv.apply(dict(nv.DEFAULTS), home, live=False)
    before = home.settings.read_text()
    with pytest.raises(nv.SettingError):
        nv.set_values([("gaps.inner", "500")], home, live=False)
    assert home.settings.read_text() == before


def test_reset_keeps_wallpaper(home):
    s = copy.deepcopy(nv.DEFAULTS); s["wallpaper"]["current"] = "/x/y.png"; s["accent"] = "rose"
    nv.save(s, home)
    r = nv.reset_settings(home)
    assert r["wallpaper"]["current"] == "/x/y.png" and r["accent"] == "cyan"


# ── bar modules ─────────────────────────────────────────────────────────────
def test_music_line_escapes_and_truncates():
    out = nv.music_line("Playing", "spotify", "Simon & Garfunkel", "<Sound> of Silence", "Album", width=20)
    assert "&amp;" in out["text"] and "<Sound>" not in out["text"] and "…" in out["text"]
    assert out["class"] == "playing"
    assert "<b>&lt;Sound&gt; of Silence</b>" in out["tooltip"]


@pytest.mark.parametrize("status", ["Stopped", "", "garbage"])
def test_music_line_hidden_when_not_playing(status):
    assert nv.music_line(status, "p", "a", "t", "", 40)["text"] == ""


def test_music_line_paused_and_title_only():
    out = nv.music_line("Paused", "mpv", "", "lecture-04.mkv", "", 40)
    assert out["class"] == "paused" and "lecture-04.mkv" in out["text"] and "—" not in out["text"]


def test_gpu_line():
    out = nv.gpu_line("37, 61, 4096, 16376, 120.55, NVIDIA GeForce RTX 4080 SUPER")
    assert out["text"].endswith("37% 61°")
    assert out["class"] == "normal"
    assert "Power 121 W" in out["tooltip"] and "VRAM 4.0 / 16.0 GiB" in out["tooltip"]
    assert nv.gpu_line("90, 85, 1, 2, [N/A], X")["class"] == "critical"
    assert nv.gpu_line("garbage") is None
    assert nv.gpu_line("a, b, c, d") is None


def test_describe_binds():
    binds = [
        {"modmask": 64, "key": "Return", "has_description": True, "description": "Terminal"},
        {"modmask": 65, "key": "W", "has_description": True, "description": "Next wallpaper"},
        {"modmask": 0, "key": "Print", "has_description": True, "description": "Shot"},
        {"modmask": 64, "key": "X", "has_description": False, "description": ""},
    ]
    rows = nv.describe_binds(binds)
    assert len(rows) == 3
    assert rows[0].startswith("SUPER + Enter") and "SUPER + SHIFT + W" in rows[1] and rows[2].startswith("PrtSc")


def test_fmt_remaining():
    assert nv.fmt_remaining(61) == "01:01"
    assert nv.fmt_remaining(3600 * 2 + 5) == "2:00:05"
    assert nv.fmt_remaining(-5) == "00:00"
    assert nv.fmt_remaining(0.2) == "00:01"


# ── focus mode ──────────────────────────────────────────────────────────────
def test_focus_lifecycle_and_race(home):
    st = nv.focus_start(home, minutes=25)
    assert nv.focus_state(home)["minutes"] == 25
    assert st["until"] - time.time() == pytest.approx(25 * 60, abs=2)
    nv.focus_extend(10, home)
    assert nv.focus_state(home)["minutes"] == 35
    assert nv.focus_stop(home) is True
    assert nv.focus_stop(home) is False      # second waybar instance: no-op
    assert nv.focus_state(home) is None
    assert nv.focus_extend(5, home) is None


# ── wallpapers ──────────────────────────────────────────────────────────────
def test_wallpaper_listing_and_stepping(home, monkeypatch):
    d = home.home / "Pictures/Wallpapers"
    (d / "sub").mkdir(parents=True)
    (d / ".hidden").mkdir()
    for p in ["b.jpg", "A.png", "sub/c.webp", ".hidden/x.png", "notes.txt", "D.JPEG"]:
        (d / p).write_bytes(b"x")
    walls = nv.list_wallpapers(nv.DEFAULTS, home)
    assert [str(w.relative_to(d)) for w in walls] == ["A.png", "b.jpg", "D.JPEG", "sub/c.webp"]

    monkeypatch.setattr(nv, "wallpaper_backend", lambda: "swaybg")
    nv.save(dict(nv.DEFAULTS), home)
    seen = [nv.step_wallpaper("next", home).name for _ in range(5)]
    assert seen == ["A.png", "b.jpg", "D.JPEG", "c.webp", "A.png"]
    assert nv.step_wallpaper("prev", home).name == "c.webp"
    cur = nv.load(home)["wallpaper"]["current"]
    for _ in range(10):
        assert str(nv.step_wallpaper("random", home)) != cur
        cur = nv.load(home)["wallpaper"]["current"]


def test_set_wallpaper_errors(home, monkeypatch):
    monkeypatch.setattr(nv, "wallpaper_backend", lambda: None)
    f = home.home / "w.png"
    f.write_bytes(b"x")
    with pytest.raises(nv.SettingError):
        nv.set_wallpaper(f, home)
    with pytest.raises(nv.SettingError):
        nv.set_wallpaper(home.home / "missing.png", home)


def test_step_wallpaper_empty(home):
    assert nv.step_wallpaper("next", home) is None


# ── migration ───────────────────────────────────────────────────────────────
def test_migrate_legacy_conf(tmp_path):
    (tmp_path / "conf.d").mkdir()
    (tmp_path / "hyprland.conf").write_text(
        "# comment\nsource = ./conf.d/*.conf\nmonitor=,preferred,auto,1   # fallback\n"
        "input {\n  kb_layout = de # german\n}\n")
    (tmp_path / "conf.d/monitors.conf").write_text(
        "monitor = DP-1, 3440x1440@240, 0x0, 1, vrr, 1, bitdepth, 10\n"
        "monitor = DP-2, 1920x1080@144, 3440x-240, 1.25, transform, 1, foo, bar\n"
        "monitor = HDMI-A-1, disable\n"
        "#monitor = DP-9, 1x1, 0x0, 1\n")
    r = mig.extract(tmp_path)
    assert r["kb_layout"] == "de"
    assert r["monitors"][0] == 'hl.monitor({ output = "", mode = "preferred", position = "auto", scale = 1 })'
    assert 'output = "DP-1", mode = "3440x1440@240", position = "0x0", scale = 1, vrr = 1, bitdepth = 10' in r["monitors"][1]
    assert "transform = 1" in r["monitors"][2] and "scale = 1.25" in r["monitors"][2] and "not migrated: foo=bar" in r["monitors"][2]
    assert r["monitors"][3] == 'hl.monitor({ output = "HDMI-A-1", disabled = true })'
    assert len(r["monitors"]) == 4


def test_migrate_lua_config(tmp_path):
    (tmp_path / "hyprland.lua").write_text(
        'require("mon")\n-- hl.monitor({ output = "OLD" })\nhl.config({ input = { kb_layout = "us" } })\n')
    (tmp_path / "mon.lua").write_text(
        'hl.monitor({\n  output = "DP-1", mode = "3440x1440@240",\n  position = "0x0", scale = 1 })\n'
        'hl.monitor({ output = "DP-2", mode = "1920x1080@144", position = "3440x0", scale = 1, transform = 1 })\n')
    r = mig.extract(tmp_path)
    assert len(r["monitors"]) == 2 and "transform = 1" in r["monitors"][1]
    assert r["kb_layout"] == "us"
    out = mig.user_lua(r)
    assert out.count("hl.monitor(") == 2


def test_migrated_user_lua_is_valid_lua(tmp_path):
    (tmp_path / "hyprland.conf").write_text('monitor = DP-1, 2560x1440@165, 0x0, 1, cm, hdr\n')
    out = mig.user_lua(mig.extract(tmp_path))
    f = tmp_path / "u.lua"
    f.write_text("local calls = {}\nhl = { monitor = function(t) calls[#calls+1] = t end }\n" + out + "\nreturn calls[1]")
    got = lua_eval_json(f"return dofile({json.dumps(str(f))})")
    assert got == {"output": "DP-1", "mode": "2560x1440@165", "position": "0x0", "scale": 1, "cm": "hdr"}


def test_user_lua_preserved():
    assert mig.user_lua({"monitors": ["x"]}, "-- mine\n") == "-- mine\n"


def test_fuzzel_color_keys_follow_probe():
    old = [l.split("=")[0] for l in nv.gen_fuzzel(nv.DEFAULTS, extended=False).splitlines()]
    new = [l.split("=")[0] for l in nv.gen_fuzzel(nv.DEFAULTS, extended=True).splitlines()]
    assert not {"input", "placeholder", "counter"} & set(old)
    assert {"input", "placeholder", "counter"} <= set(new)
    assert old.count("prompt") == 1 and new.count("prompt") == 2  # [main] prompt + [colors] prompt
    assert all(ord(c) < 128 for c in nv.gen_fuzzel(nv.DEFAULTS, extended=True).split("[colors]")[0])


# ── monitors ────────────────────────────────────────────────────────────────
FAKE_MONS = json.loads((ROOT / "tests/fake_monitors.json").read_text())


@pytest.fixture
def fake_mons(home, monkeypatch):
    monkeypatch.setattr(nv, "hyprctl_json", lambda *a: copy.deepcopy(FAKE_MONS) if a[:1] == ("monitors",) else None)
    return home


def test_parse_mode():
    assert nv.parse_mode("3440x1440@239.99Hz") == (3440, 1440, 239.99)
    assert nv.parse_mode("1920x1080@60") == (1920, 1080, 60.0)
    for bad in ["", "3440x1440", "highrr", "3440x1440@9999", "1x1@60", "3440x1440@60; rm -rf ~"]:
        assert nv.parse_mode(bad) is None


def test_list_monitors_parses_hyprctl(fake_mons):
    mons = nv.list_monitors()
    dp1, dp2 = mons
    assert dp1["name"] == "DP-1" and dp1["current"] == (3440, 1440, 59.973)
    assert dp1["best_refresh"] == 239.99
    assert nv.resolutions(dp1["modes"])[0] == (3440, 1440)
    assert nv.refresh_rates(dp1["modes"], (3440, 1440))[0] == 239.99
    assert dp2["transform"] == 1 and dp2["position"] == "3440x-240"


def test_refresh_labels_disambiguate():
    assert nv.refresh_labels([239.99, 143.97, 60.0, 59.94]) == ["240 Hz", "144 Hz", "60.00 Hz", "59.94 Hz"]


def test_set_output_keeps_live_position_scale_rotation(fake_mons):
    out = nv.set_output("DP-2", "1920x1080@360", live=False)
    assert out == {"mode": "1920x1080@360.00", "position": "3440x-240", "scale": 1.0, "transform": 1,
                   "hdr": False, "sdr_white": 203}
    out = nv.set_output("DP-2", "1920x1080@240", live=False)          # keeps pinned fields
    assert out["position"] == "3440x-240" and out["transform"] == 1 and out["mode"].endswith("@240.00")
    gen = fake_mons.target("hypr").read_text()
    assert 'output = "DP-2"' in gen and 'mode = "1920x1080@240.00"' in gen


def test_output_validation(fake_mons):
    for bad in [("DP 1", "1920x1080@60"), ("DP-1", "fast"), ("../x", "1920x1080@60")]:
        with pytest.raises(nv.SettingError):
            nv.set_output(*bad, live=False)
    with pytest.raises(nv.SettingError):
        nv.set_output("DP-1", "1920x1080@60", position="here", live=False)
    s, warns = nv.normalize({"outputs": {"DP-1": {"mode": "x"}, "eDP-1": {"mode": "2880x1800@120"}, "bad name": {}}})
    assert list(s["outputs"]) == ["eDP-1"] and len(warns) == 2


def test_clear_and_restore_output(fake_mons):
    nv.set_output("DP-1", "3440x1440@239.99", live=False)
    prev = copy.deepcopy(nv.load()["outputs"]["DP-1"])
    nv.set_output("DP-1", "2560x1440@239.97", live=False)
    nv.restore_output("DP-1", prev, live=False)
    assert nv.load()["outputs"]["DP-1"]["mode"] == "3440x1440@239.99"
    nv.restore_output("DP-1", None, live=False)
    assert "DP-1" not in nv.load()["outputs"]
    assert nv.clear_output("DP-1", live=False) is False
    assert "outputs" not in nv.hypr_data(nv.load())


def test_generated_outputs_roundtrip_lua(fake_mons, tmp_path):
    nv.set_output("DP-1", "3440x1440@239.99", live=False)
    nv.set_output("DP-2", "1920x1080@360", scale="auto", live=False)
    f = tmp_path / "g.lua"
    f.write_text(nv.gen_hypr(nv.load()))
    got = lua_eval_json(f"return dofile({json.dumps(str(f))})")
    assert got["outputs"] == {
        "1": {"mode": "3440x1440@239.99", "output": "DP-1", "position": "0x0", "scale": 1, "transform": 0,
              "hdr": False, "sdr_white": 203},
        "2": {"mode": "1920x1080@360.00", "output": "DP-2", "position": "3440x-240", "scale": "auto", "transform": 1,
              "hdr": False, "sdr_white": 203}}


def test_outputs_load_after_user_lua():
    main = (ROOT / "config/hypr/hyprland.lua").read_text()
    assert main.index('pcall(require, "user")') < main.index('require("nullvoid/outputs")')


# ── bluetooth (fake bluetoothctl mirroring BlueZ strings) ──────────────────
BT_STATE = {
    "powered": True, "blocked": False,
    "devices": {
        "AC:80:0A:11:22:33": {"name": "WH-1000XM5", "icon": "audio-headset", "paired": True, "trusted": True,
                              "connected": True, "battery": 70},
        "C8:7B:23:44:55:66": {"name": "MX Master 3S", "icon": "input-mouse", "paired": True, "trusted": True,
                              "connected": False, "battery": 55},
        "F4:4E:FC:77:88:99": {"name": "Keychron K8", "icon": "input-keyboard", "in_range": True, "needs_agent": True},
        "11:22:33:44:55:66": {"name": "11-22-33-44-55-66", "in_range": True},
    },
}


@pytest.fixture
def fake_bt(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("bluetoothctl", "rfkill"):
        (bindir / name).symlink_to(ROOT / "tests/fake_bluetoothctl.py")
    (ROOT / "tests/fake_bluetoothctl.py").chmod(0o755)
    state = tmp_path / "bt.json"
    state.write_text(json.dumps(BT_STATE))
    monkeypatch.setenv("FAKE_BT_STATE", str(state))
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    return state


def test_bt_status_and_devices(fake_bt):
    st = nv.bt_status()
    assert st == {"available": True, "powered": True, "discovering": False, "blocked": False, "name": "test-desktop", "reason": ""}
    devs = nv.bt_devices()
    assert [d["name"] for d in devs] == ["WH-1000XM5", "MX Master 3S"]        # connected first, only known devices
    assert devs[0]["battery"] == 70 and devs[0]["connected"] and devs[0]["icon"] == "audio-headset"
    assert devs[1]["battery"] is None                                           # BlueZ only reports battery when connected


def test_bt_connect_disconnect_forget(fake_bt):
    assert nv.bt_connect("c8:7b:23:44:55:66") == (True, "Connected")
    assert nv.bt_disconnect("AC:80:0A:11:22:33") == (True, "Disconnected")
    assert nv.bt_forget("AC:80:0A:11:22:33") is True
    assert [d["name"] for d in nv.bt_devices()] == ["MX Master 3S"]
    ok, msg = nv.bt_connect("AA:AA:AA:AA:AA:AA")
    assert not ok and "not found" in msg


def test_bt_rejects_bad_addresses(fake_bt):
    for bad in ["", "AC:80", "AC:80:0A:11:22:33; rm -rf ~", "zz:zz:zz:zz:zz:zz"]:
        with pytest.raises(nv.SettingError):
            nv.bt_connect(bad)


def test_bt_scan_then_pair_needs_agent_session(fake_bt):
    found = {d["name"] for d in nv.bt_scan(2) if not d["paired"]}
    assert "Keychron K8" in found
    # plain non-interactive pair fails for this device (no agent) ...
    r = subprocess.run(["bluetoothctl", "pair", "F4:4E:FC:77:88:99"], capture_output=True, text=True)
    assert "AuthenticationFailed" in r.stdout
    # ... the interactive session registers an agent, then pair → trust → connect
    ok, msg = nv.bt_pair("F4:4E:FC:77:88:99", timeout=20)
    assert ok and msg == "Paired and connected"
    d = next(d for d in nv.bt_devices() if d["mac"] == "F4:4E:FC:77:88:99")
    assert d["paired"] and d["trusted"] and d["connected"]


def test_bt_pair_unknown_device_explains(fake_bt):
    ok, msg = nv.bt_pair("DE:AD:BE:EF:00:01", timeout=10)
    assert not ok and "pairing mode" in msg


def test_bt_power_unblocks_rfkill(fake_bt):
    st = json.loads(fake_bt.read_text())
    st.update(powered=False, blocked=True)
    fake_bt.write_text(json.dumps(st))
    assert nv.bt_status()["blocked"] is True
    assert nv.bt_power(True) is True
    assert nv.bt_status()["powered"] is True and nv.bt_status()["blocked"] is False


def test_bt_unavailable(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert nv.bt_status()["available"] is False


# ── HDR ────────────────────────────────────────────────────────────────────
def test_hdr_output_roundtrip(fake_mons, tmp_path):
    out = nv.set_output("DP-1", "3440x1440@239.99", hdr=True, sdr_white=260, live=False)
    assert out["hdr"] is True and out["sdr_white"] == 260
    out = nv.set_output("DP-1", "3440x1440@239.99", live=False)       # unspecified → kept
    assert out["hdr"] is True
    f = tmp_path / "g.lua"
    f.write_text(nv.gen_hypr(nv.load()))
    got = lua_eval_json(f"return dofile({json.dumps(str(f))})")["outputs"]["1"]
    assert got["hdr"] is True and got["sdr_white"] == 260
    s, w = nv.normalize({"outputs": {"DP-1": {"mode": "3440x1440@60", "hdr": True, "sdr_brightness": 1.4}}})
    assert not w and s["outputs"]["DP-1"]["sdr_white"] == 203          # old 1.2.0 multiplier dropped → 203
    for bad in [{"hdr": "yes"}, {"sdr_white": 40}, {"sdr_white": 900}, {"sdr_white": True}]:
        with pytest.raises(nv.SettingError):
            nv.check_output_spec({"mode": "3440x1440@60", **bad})


def test_hdr_live_detection(fake_mons, monkeypatch):
    data = copy.deepcopy(FAKE_MONS)
    data[0].update(colorManagementPreset="hdr", sdrMaxLuminance=80, hardwareDetails={"hdr": True})
    data[1].update(sdrMaxLuminance=280)
    monkeypatch.setattr(nv, "hyprctl_json", lambda *a: copy.deepcopy(data) if a[:1] == ("monitors",) else None)
    dp1, dp2 = nv.list_monitors()
    assert dp1["hdr_on"] and dp1["hdr_capable"] is True and dp1["sdr_white"] == 80
    assert dp2["hdr_capable"] is None and not dp2["hdr_on"]
    out = nv.set_output("DP-1", "3440x1440@239.99", live=False)       # inherits live HDR, but not the dim 80
    assert out["hdr"] is True and out["sdr_white"] == 203
    assert nv.set_output("DP-2", "1920x1080@360", live=False)["sdr_white"] == 280   # a chosen value is kept


def test_waybar_bluetooth_toggle(home):
    assert "bluetooth" in nv.gen_waybar_config(nv.DEFAULTS, home)["modules-right"]
    s = copy.deepcopy(nv.DEFAULTS); s["bar"]["bluetooth"] = False
    assert "bluetooth" not in nv.gen_waybar_config(s, home)["modules-right"]


# ── GTK theme ──────────────────────────────────────────────────────────────
def test_gtk4_css_named_and_variables():
    css = nv.gen_gtk4(nv.DEFAULTS)
    for name in ("window_bg_color", "sidebar_bg_color", "popover_bg_color", "accent_bg_color", "view_bg_color"):
        assert f"@define-color {name} " in css                        # libadwaita <= 1.5
        assert f"--{name.replace('_', '-')}: " in css                  # libadwaita >= 1.6
    assert "#5cd0e6" in css and "#0b0e13" in css
    s = copy.deepcopy(nv.DEFAULTS); s["accent"] = "rose"
    assert "#f2849a" in nv.gen_gtk4(s)
    s["gtk"]["theme"] = False
    assert "@define-color" not in nv.gen_gtk4(s) and "@define-color" not in nv.gen_gtk3(s)


def test_gtk3_css_has_legacy_names():
    css = nv.gen_gtk3(nv.DEFAULTS)
    assert "@define-color theme_bg_color #0e1218;" in css and "@define-color window_bg_color #0e1218;" in css


def test_icon_theme_setting():
    assert nv.coerce("gtk.icon_theme", "Papirus-Dark") == "Papirus-Dark"
    assert nv.coerce("gtk.icon_theme", "") == ""
    for bad in ["../../etc", "a;b", "x" * 80]:
        with pytest.raises(nv.SettingError):
            nv.coerce("gtk.icon_theme", bad)


def test_list_icon_themes_skips_cursor_only(home):
    icons = home.home / ".local/share/icons"
    (icons / "MyIcons").mkdir(parents=True)
    (icons / "MyIcons/index.theme").write_text("[Icon Theme]\nName=My\nDirectories=48x48/apps\n")
    (icons / "MyCursor").mkdir()
    (icons / "MyCursor/index.theme").write_text("[Icon Theme]\nName=Cursor\nInherits=Adwaita\n")
    themes = nv.list_icon_themes()
    assert "MyIcons" in themes and "MyCursor" not in themes


def test_apply_writes_gtk_files(home):
    nv.apply(dict(nv.DEFAULTS), home, live=False)
    assert "--window-bg-color" in home.target("gtk4").read_text()
    assert "theme_bg_color" in home.target("gtk3").read_text()


def test_gtk3_explicit_selection_rules():
    css = nv.gen_gtk3(nv.DEFAULTS)
    assert "treeview.view:selected" in css and "alpha(@accent_bg_color" in css


def test_console_service_file(home, monkeypatch):
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    svc = home.target("console_service")
    assert svc == home.home / ".local/share/dbus-1/services/org.gnome.Console.service"
    s = copy.deepcopy(nv.DEFAULTS)
    nv.apply(s, home, live=False)
    text = svc.read_text()
    assert "Name=org.gnome.Console" in text and f"Exec={home.bin / 'nv-console-bridge'}" in text
    s["gtk"]["console_bridge"] = False
    nv.apply(s, home, live=False)
    assert not svc.exists()


def test_console_service_honors_xdg_data_home(home, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "stage-data"))
    assert str(home.target("console_service")).startswith(str(tmp_path / "stage-data"))


def test_gtk3_theme_detection(home):
    assert nv.gtk3_theme_installed() in (None, "adw-gtk3-dark")
    (home.home / ".local/share/themes/adw-gtk3-dark/gtk-3.0").mkdir(parents=True)
    assert nv.gtk3_theme_installed() == "adw-gtk3-dark"
