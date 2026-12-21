#!/usr/bin/env python3
"""Run the Hyprland Lua config through hl_harness.lua for every registry
(Hyprland version) × settings variant. Exit 1 on any error."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "share/lib"))
import nvcore as nv  # noqa: E402
import nvmigrate as mig  # noqa: E402


def to_lua(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "{" + ",".join(to_lua(x) for x in v) + "}"
    if isinstance(v, dict):
        return "{" + ",".join(f"[{json.dumps(k)}]={to_lua(x)}" for k, x in v.items()) + "}"
    raise TypeError(type(v))


def variants():
    d = copy.deepcopy(nv.DEFAULTS)
    yield "defaults", d, {}
    for prof in nv.ANIMATION_PROFILES:
        s = copy.deepcopy(d); s["animations"] = prof
        yield f"anim-{prof}", s, {}
    s = copy.deepcopy(d)
    s.update(shadow=False, glow=True, dim_inactive=True, smart_gaps=True)
    s["blur"]["enabled"] = False
    s["monitor"].update(mode="highres", scale=1.25, vrr=0)
    yield "flipped", s, {"NULLVOID_FORCE_NVIDIA": "1"}
    lo, hi = copy.deepcopy(d), copy.deepcopy(d)
    for key, (kind, *c) in nv.SPEC.items():
        if kind in ("int", "float"):
            nv._set(lo, key, c[0] if kind == "float" else int(c[0]))
            nv._set(hi, key, c[1] if kind == "float" else int(c[1]))
    hi["blur"]["strength"] = "ultra"
    yield "minimums", lo, {}
    yield "maximums", hi, {}
    for a in nv.ACCENTS:
        s = copy.deepcopy(d); s["accent"] = a
        yield f"accent-{a}", s, {}
    s = copy.deepcopy(d)
    s["outputs"] = {"DP-1": {"mode": "3440x1440@239.99", "position": "0x0", "scale": 1.0, "transform": 0},
                    "DP-2": {"mode": "1920x1080@360", "position": "3440x-240", "scale": "auto", "transform": 1}}
    yield "pinned-outputs", s, {}
    s = copy.deepcopy(s)
    s["outputs"]["DP-1"].update(hdr=True, sdr_white=260)
    s["monitor"]["hdr_auto"] = False
    yield "hdr", s, {}
    for strength in nv.BLUR_STRENGTH:
        s = copy.deepcopy(d); s["blur"]["strength"] = strength
        yield f"blur-{strength}", s, {}


MIGRATED_CONF = """
monitor = DP-1, 3440x1440@240, 0x0, 1, vrr, 2, bitdepth, 10
monitor = DP-2, 1920x1080@144, 3440x-240, 1, transform, 1
monitor = HDMI-A-1, disable
input {
    kb_layout = us
}
"""


def main():
    regs = sorted((ROOT / "tests/registry").glob("v*.json"))
    harness = ROOT / "tests/hl_harness.lua"
    failures = 0
    runs = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # A user.lua as the installer would write after migrating a legacy config.
        legacy = tmp / "legacy-hypr"
        legacy.mkdir()
        (legacy / "hyprland.conf").write_text(MIGRATED_CONF)
        migrated = mig.extract(legacy)
        assert len(migrated["monitors"]) == 3, migrated
        user_lua = mig.user_lua(migrated)
        for reg in regs:
            version = reg.stem.lstrip("v")
            lua_reg = tmp / f"{reg.stem}.lua"
            lua_reg.write_text("return " + to_lua(json.loads(reg.read_text())))
            for name, s, env in variants():
                s, warns = nv.normalize(s)
                assert not warns, (name, warns)
                cfg = tmp / f"{reg.stem}-{name}"
                shutil.copytree(ROOT / "config/hypr", cfg)
                (cfg / "nullvoid/generated.lua").write_text(nv.gen_hypr(s))
                if name == "flipped":
                    (cfg / "user.lua").write_text(user_lua)
                r = subprocess.run([shutil.which("lua5.4") or "lua", str(harness), str(cfg), str(lua_reg), version],
                                   capture_output=True, text=True, env={**os.environ, **env})
                runs += 1
                if r.returncode != 0:
                    failures += 1
                    print(f"FAIL {version} {name}\n{r.stdout}{r.stderr}")
                elif name == "defaults":
                    print(f"ok   {version} {name}: {r.stdout.strip().splitlines()[-1]}")
    print(f"{runs} runs, {failures} failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
