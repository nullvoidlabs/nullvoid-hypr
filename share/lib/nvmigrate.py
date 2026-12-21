"""Carry forward monitor layout and keyboard layout from an existing Hyprland
config (legacy hyprland.conf or Lua) so a fresh install keeps your displays
exactly as they were (refresh rate, position, scale, rotation)."""
from __future__ import annotations

import re
from pathlib import Path

# Legacy `monitor = NAME, MODE, POS, SCALE[, key, value]...` extra keys → Lua MonitorSpec fields.
EXTRA_KEYS = {
    "transform": "transform", "mirror": "mirror", "bitdepth": "bitdepth", "vrr": "vrr", "cm": "cm",
    "sdrbrightness": "sdrbrightness", "sdrsaturation": "sdrsaturation", "sdr_min_luminance": "sdr_min_luminance",
    "sdr_max_luminance": "sdr_max_luminance", "min_luminance": "min_luminance", "max_luminance": "max_luminance",
    "max_avg_luminance": "max_avg_luminance", "icc": "icc", "supports_hdr": "supports_hdr",
    "supports_wide_color": "supports_wide_color", "sdr_eotf": "sdr_eotf",
}
NUMERIC = {"transform", "bitdepth", "vrr", "sdrbrightness", "sdrsaturation", "sdr_min_luminance",
           "sdr_max_luminance", "min_luminance", "max_luminance", "max_avg_luminance",
           "supports_hdr", "supports_wide_color"}


def _lua_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _strip_comment(line: str) -> str:
    # hyprlang: '#' starts a comment, '##' is a literal '#'
    out, i = [], 0
    while i < len(line):
        if line[i] == "#":
            if line[i:i + 2] == "##":
                out.append("#")
                i += 2
                continue
            break
        out.append(line[i])
        i += 1
    return "".join(out).strip()


def _conf_files(main: Path, seen: set[Path] | None = None) -> list[Path]:
    """main + files pulled in with `source = …` (globs and ~ supported)."""
    seen = seen if seen is not None else set()
    try:
        main = main.resolve()
    except OSError:
        return []
    if main in seen or not main.is_file():
        return []
    seen.add(main)
    files = [main]
    try:
        text = main.read_text(errors="replace")
    except OSError:
        return files
    for raw in text.splitlines():
        line = _strip_comment(raw)
        m = re.match(r"source\s*=\s*(.+)$", line)
        if not m:
            continue
        target = m.group(1).strip().replace("$HOME", str(Path.home()))
        target = str(Path(target).expanduser()) if target.startswith("~") else target
        p = Path(target) if Path(target).is_absolute() else main.parent / target
        for hit in sorted(p.parent.glob(p.name)) if any(c in p.name for c in "*?[") else [p]:
            files += _conf_files(hit, seen)
    return files


def legacy_monitor_to_lua(value: str) -> str | None:
    parts = [p.strip() for p in value.split(",")]
    if not parts or not parts[0] and len(parts) < 2:
        return None
    name = parts[0]
    if len(parts) >= 2 and parts[1].lower() in ("disable", "disabled"):
        return f"hl.monitor({{ output = {_lua_str(name)}, disabled = true }})"
    if len(parts) < 4:
        return None
    fields = [f"output = {_lua_str(name)}", f"mode = {_lua_str(parts[1])}", f"position = {_lua_str(parts[2])}"]
    scale = parts[3]
    fields.append(f"scale = {scale}" if re.fullmatch(r"\d+(\.\d+)?", scale) else f"scale = {_lua_str(scale)}")
    rest = parts[4:]
    skipped = []
    for i in range(0, len(rest) - 1, 2):
        k, v = rest[i].strip().lower(), rest[i + 1].strip()
        if k in EXTRA_KEYS:
            lua_k = EXTRA_KEYS[k]
            fields.append(f"{lua_k} = {v}" if lua_k in NUMERIC and re.fullmatch(r"-?\d+(\.\d+)?", v) else f"{lua_k} = {_lua_str(v)}")
        else:
            skipped.append(f"{k}={v}")
    line = "hl.monitor({ " + ", ".join(fields) + " })"
    if skipped:
        line += "  -- not migrated: " + ", ".join(skipped)
    return line


def _balanced_calls(text: str, fn: str) -> list[str]:
    """Extract `fn(...)` call expressions with balanced parentheses (ignores strings/comments roughly)."""
    out, i = [], 0
    while True:
        i = text.find(fn + "(", i)
        if i < 0:
            return out
        line_start = text.rfind("\n", 0, i) + 1
        if text[line_start:i].lstrip().startswith("--"):
            i += len(fn)
            continue
        depth, j, q = 0, i + len(fn), None
        while j < len(text):
            c = text[j]
            if q:
                if c == "\\":
                    j += 2
                    continue
                if c == q:
                    q = None
            elif c in "\"'":
                q = c
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    out.append(text[i:j + 1])
                    break
            j += 1
        i = j + 1


def extract(hypr_dir: Path) -> dict:
    """Returns {'monitors': [lua lines], 'kb_layout': str|None, 'source': str}."""
    result: dict = {"monitors": [], "kb_layout": None, "source": None}
    lua_main = hypr_dir / "hyprland.lua"
    conf_main = hypr_dir / "hyprland.conf"
    if lua_main.is_file():
        result["source"] = str(lua_main)
        texts = []
        for p in sorted(hypr_dir.rglob("*.lua")):
            if "nullvoid" in p.parts:  # our own previous install; user.lua is carried separately
                continue
            if p.name == "user.lua":
                continue
            try:
                texts.append(p.read_text(errors="replace"))
            except OSError:
                pass
        for t in texts:
            result["monitors"] += _balanced_calls(t, "hl.monitor")
            m = re.search(r'kb_layout\s*=\s*"([^"]+)"', t)
            if m and not result["kb_layout"]:
                result["kb_layout"] = m.group(1)
    elif conf_main.is_file():
        result["source"] = str(conf_main)
        for f in _conf_files(conf_main):
            try:
                lines = f.read_text(errors="replace").splitlines()
            except OSError:
                continue
            for raw in lines:
                line = _strip_comment(raw)
                m = re.match(r"monitor\s*=\s*(.+)$", line)
                if m:
                    lua = legacy_monitor_to_lua(m.group(1))
                    if lua:
                        result["monitors"].append(lua)
                m = re.match(r"kb_layout\s*=\s*(\S+)$", line)
                if m and not result["kb_layout"]:
                    result["kb_layout"] = m.group(1)
    # Drop exact duplicates, keep order.
    seen = set()
    result["monitors"] = [x for x in result["monitors"] if not (x in seen or seen.add(x))]
    return result


def user_lua(migrated: dict, previous_user_lua: str | None = None) -> str:
    if previous_user_lua is not None:
        return previous_user_lua
    lines = [
        "-- Personal overrides. The installer updates only the marked quick tools block.",
        "-- Anything here wins over NullVoid defaults. Examples:",
        "--   hl.config({ general = { gaps_out = 20 } })",
        '--   hl.bind("SUPER + T", hl.dsp.exec_cmd("kitty -e btop"), { description = "btop" })',
        "",
    ]
    if migrated.get("monitors"):
        lines.append(f"-- Monitors carried over from your previous config ({migrated.get('source')}):")
        lines += migrated["monitors"]
        lines.append("")
    else:
        lines += ["-- Monitors: NullVoid uses every output at its highest refresh rate.",
                  '--   hl.monitor({ output = "DP-1", mode = "3440x1440@240", position = "0x0", scale = 1 })', ""]
    return "\n".join(lines) + "\n"
