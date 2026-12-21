"""Temporary OBS profile and a portal that never supplies a frame."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"share/lib"))
ctl = runpy.run_path(str(ROOT/"bin/nvctl"),run_name="record_test")


def test_capture_profile(tmp_path):
    src = tmp_path/"obs-studio"
    profile = src/"basic/profiles/Studio"
    profile.mkdir(parents=True)
    scenes = src/"basic/scenes"
    scenes.mkdir()
    (src/"user.ini").write_text("[Basic]\nProfileDir=Studio\nSceneCollectionFile=Work.json\n")
    (src/"global.ini").write_text("[General]\nLastVersion=537001986\n")
    ini = profile/"basic.ini"
    ini.write_text("[Output]\nMode=Advanced\n[AdvOut]\nRecEncoder=obs_nvenc_h264_tex\nRecFilePath=/videos\n")
    (profile/"service.json").write_text("private stream key")
    original = scenes/"Work.json"
    content = json.dumps({"sources":[{"name":"Private scene"}],"AuxAudioDevice1":{"muted":True}})
    original.write_text(content)
    session = tmp_path/"isolated"
    dest = ctl["recording_config"](session,src)/"obs-studio"
    new = json.loads((dest/"basic/scenes/NullVoid.json").read_text())
    assert original.read_text()==content
    assert new["AuxAudioDevice1"]["muted"]
    assert new["sources"][0]["settings"]["items"]==[]
    assert "Private scene" not in str(new)
    assert not list(dest.rglob("service.json"))
    assert "RecFilePath=/videos" in (dest/"basic/profiles/NullVoid/basic.ini").read_text()
    assert new["modules"]["scripts-tool"][0]["path"]==str(session/"capture.lua")
    ini.write_text("[Output]\nMode=Advanced\n[AdvOut]\nRecEncoder=none\n")
    with pytest.raises(ValueError,match="separate recording encoder"):
        ctl["recording_config"](tmp_path/"bad",src)


def test_no_recording_without_selection(tmp_path):
    lua = shutil.which("luajit") or shutil.which("lua")
    if not lua:
        pytest.skip("Lua required")
    script = tmp_path/"check.lua"
    script.write_text(r'''
local tick
os.execute=function() return 0 end
obslua=setmetatable({
    os_gettime_ns=function() return 1000000000 end,
    timer_add=function(fn) tick=fn end,
    obs_frontend_get_current_scene=function() return {} end,
    obs_source_get_name=function() return "NullVoid Capture" end,
    obs_scene_from_source=function() return {} end,
    obs_data_create=function() return {} end,
    obs_source_create_private=function() return {} end,
    obs_scene_add=function() return {} end,
    obs_video_info=function() return {base_width=640,base_height=360} end,
    vec2=function() return {} end,
    obs_source_get_width=function() return 0 end,
    obs_frontend_recording_start=function() error("capture without consent") end
},{__index=function() return function() return false end end})
''' + ctl["OBS_BRIDGE"] + r'''
script_load()
local function command(name)
    local f=assert(io.open(dir.."request","w"))
    f:write(os.time(),"\n",name,"\n")
    f:close()
    tick()
end
command("toggle")
tick()
assert(phase=="selecting")
command("stop")
assert(phase=="idle" and not source)
command("toggle")
since=os.time()-121
tick()
assert(phase=="idle" and not source)
''')
    subprocess.run([lua,str(script)],env={"NULLVOID_REC_DIR":str(tmp_path)},check=True)


def test_waybar_recording_timer(tmp_path,monkeypatch):
    indicator = ctl["recording_indicator"]
    monkeypatch.setitem(indicator.__globals__, "recording_alive", lambda _:True)
    timer = tmp_path/"timer"
    assert indicator(tmp_path)["text"]==""
    monkeypatch.setattr(ctl["time"],"monotonic_ns",lambda:9_000_000_000)
    timer.write_text("recording 58000000000 6000000000")
    assert indicator(tmp_path)["text"].endswith("01:01")
    timer.write_text("paused 61200000000 0")
    frozen = indicator(tmp_path)
    assert frozen["class"]=="paused" and frozen["text"].endswith("01:01")
    monkeypatch.setattr(ctl["time"],"monotonic_ns",lambda:3609_000_000_000)
    assert indicator(tmp_path)==frozen
    timer.write_text("recording 61200000000 9000000000")
    assert indicator(tmp_path)["text"].endswith("01:01:01")
    monkeypatch.setitem(indicator.__globals__, "recording_alive", lambda _:False)
    assert indicator(tmp_path)["text"]==""


def test_waybar_controls(tmp_path,monkeypatch):
    nv=ctl["nv"]
    paths=nv.Paths(tmp_path)
    cfg=nv.gen_waybar_config(nv.DEFAULTS,paths)
    assert "custom/record" in cfg["modules-center"]
    record=cfg["custom/record"]
    assert record["on-click"].endswith("nvctl record pause")
    assert record["on-click-right"].endswith("nvctl record stop")
    monkeypatch.setenv("XDG_RUNTIME_DIR",str(tmp_path))
    ctl["cmd_record"](["pause"])
    assert not (tmp_path/"nullvoid-obs/request").exists()
