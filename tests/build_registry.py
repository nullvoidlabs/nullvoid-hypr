#!/usr/bin/env python3
"""Extract Hyprland's Lua-config registries from a source tree into JSON.

Usage: build_registry.py SRC_DIR OUT.json
Everything comes from upstream source: option names/types/ranges
(ConfigValues.cpp), dispatcher names (LuaBindingsDispatchers.cpp), rule
effects/match props, animation leaves, bind options, event names.
"""
import json
import re
import sys
from pathlib import Path


def strings(path: Path) -> list[str]:
    return sorted(set(re.findall(r'"([a-z_]+)"', path.read_text()))) if path.exists() else []


def main(src: str, out: str) -> None:
    root = Path(src)
    cv = (root / "src/config/values/ConfigValues.cpp").read_text()
    options = {}
    for m in re.finditer(r'MS<(\w+)>\("([a-z0-9_:.\-]+)"', cv):
        typ, key = m.group(1), m.group(2)
        # balanced-paren scan for the full MS<...>( ... ) call (may span lines)
        i, depth, q = m.end() - len(key) - 3, 0, False
        j = i
        while j < len(cv):
            c = cv[j]
            if q:
                if c == "\\":
                    j += 2
                    continue
                if c == '"':
                    q = False
            elif c == '"':
                q = True
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        rest = re.sub(r'"(?:[^"\\]|\\.)*"', '""', cv[i:j])
        rng = {}
        mm = re.search(r"\.min\s*=\s*(-?[\d.]+)", rest)
        mx = re.search(r"\.max\s*=\s*(-?[\d.]+)", rest)
        if mm:
            rng["min"] = float(mm.group(1))
        if mx:
            rng["max"] = float(mx.group(1))
        options[key] = {"type": typ, **rng}
    # fall back for any entries the strict regex missed
    for typ, key in re.findall(r'MS<(\w+)>\("([a-z0-9_:.\-]+)"', cv):
        options.setdefault(key, {"type": typ})

    disp_src = (root / "src/config/lua/bindings/LuaBindingsDispatchers.cpp").read_text()
    # names registered under hl.dsp (+ sub-namespaces)
    dispatchers = {"": [], "cursor": [], "group": [], "window": [], "workspace": []}
    blocks = re.split(r'lua_setfield\(L, -2, "(cursor|group|window|workspace)"\);', disp_src)
    # blocks alternate: [code, ns, code, ns, code...]; names before a ns marker belong to it
    for i in range(0, len(blocks) - 1, 2):
        ns = blocks[i + 1]
        dispatchers[ns] = sorted(set(re.findall(r'set(?:Dispatcher)?Fn\(L, "([a-z_]+)"', blocks[i])))
    dispatchers[""] = sorted(set(re.findall(r'set(?:Dispatcher)?Fn\(L, "([a-z_]+)"', blocks[-1])))

    rule = root / "src/desktop/rule"
    anim_names = set()
    for f in list((root / "src").rglob("*.cpp")):
        if "animation" in str(f).lower() or f.name in ("ConfigManager.cpp",):
            anim_names |= set(re.findall(r'(?:addNode|createNode|setConfigForNode)\("([A-Za-z]+)"', f.read_text(errors="replace")))
    toplevel = (root / "src/config/lua/bindings/LuaBindingsToplevel.cpp").read_text()
    bind_opts = set(re.findall(r'(?:getBool|readOptString|readOptBool|tableOptBool|tableOptStr)\("([a-z_]+)"\)', toplevel))
    bind_opts |= set(re.findall(r'"(repeating|locked|release|non_consuming|transparent|ignore_mods|dont_inhibit|long_press|click|drag|description|desc|mouse|submap_universal|auto_consuming|device|allow_input_capture)"', toplevel))
    ev = (root / "src/config/lua/LuaEventHandler.cpp").read_text()
    events = sorted(set(re.findall(r'dispatch\("([a-z_.]+)"', ev)))

    api = set()
    for name in ("LuaBindingsToplevel.cpp", "LuaBindingsConfigRules.cpp", "LuaBindingsRegistration.cpp", "LuaBindingsQuery.cpp"):
        f = root / "src/config/lua/bindings" / name
        if f.exists():
            api |= set(re.findall(r'set(?:Mgr)?Fn\(L, (?:mgr, |this, )?"([a-z_]+)"', f.read_text()))
    reg = {
        "api": sorted(api),
        "options": options,
        "dispatchers": dispatchers,
        "window_effects": strings(rule / "windowRule/WindowRuleEffectContainer.cpp"),
        "layer_effects": strings(rule / "layerRule/LayerRuleEffectContainer.cpp"),
        "match_props": strings(rule / "Rule.cpp"),
        "animation_leaves": sorted(anim_names),
        "bind_options": sorted(bind_opts),
        "events": events,
    }
    Path(out).write_text(json.dumps(reg, indent=1, sort_keys=True))
    print(f"{out}: {len(options)} options, {sum(map(len, dispatchers.values()))} dispatchers, "
          f"{len(reg['window_effects'])} window effects, {len(anim_names)} anim leaves, "
          f"{len(bind_opts)} bind opts, {len(events)} events")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
