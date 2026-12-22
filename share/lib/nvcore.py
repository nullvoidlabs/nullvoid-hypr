"""NullVoid core: settings model, config generators, live apply, desktop actions.

Single source of truth is ~/.config/nullvoid/settings.json. Everything else
(Hyprland's generated.lua, Waybar, kitty, fuzzel, mako, hyprlock, hypridle) is
rendered from it by pure functions below, then the affected programs are told
to reload. The GTK settings app and the `nvctl` CLI are thin layers over this.
"""
from __future__ import annotations

import copy
import json
import math
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

APP_ID = "io.nullvoid.Settings"
VERSION = "1.4.0"
MIN_HYPRLAND = (0, 55, 0)

# ─────────────────────────────────────────────────────────────── palette ──
# Contrast ratios vs BASE (#0e1218), WCAG 2.x: text 13.6:1, subtext 7.1:1,
# every ANSI color >= 7:1 except bright black (4.6:1, AA) which is meant to be dim.
PALETTE = {
    "base": "0e1218", "mantle": "0b0e13", "surface": "151b24", "overlay": "1f2836",
    "line": "2a3341", "muted": "6e7d93", "subtext": "93a0b4", "text": "d4dce8",
    "bright": "eef2f8", "selection": "263042",
    "red": "f07a85", "green": "8fd694", "yellow": "e8c77d", "blue": "7aa8f5",
    "magenta": "c49cf0", "cyan": "5cd0d0",
}

# name -> (primary, secondary, label). Secondary feeds the border gradient.
ACCENTS: dict[str, tuple[str, str, str]] = {
    "cyan":   ("5cd0e6", "6fdcb0", "Cyan"),
    "ice":    ("9cc4ff", "5cd0e6", "Ice"),
    "violet": ("a99cf5", "5cd0e6", "Violet"),
    "mint":   ("6fdcb0", "5cd0e6", "Mint"),
    "amber":  ("e8bf73", "f2849a", "Amber"),
    "rose":   ("f2849a", "a99cf5", "Rose"),
}

GLASS_LEVELS = [100, 95, 90, 85, 80, 75]

BLUR_STRENGTH = {  # name -> (size, passes)
    "low": (4, 2), "medium": (6, 2), "high": (6, 3), "ultra": (8, 4),
}

ANIMATION_PROFILES = {
    "snappy":  "Snappy — quick expo curves, nothing over 280 ms",
    "fluid":   "Fluid — longer, slight overshoot, more cinematic",
    "minimal": "Minimal — fades only, no movement",
    "off":     "Off — instant",
}

WALL_TRANSITIONS = ["grow", "wipe", "fade", "outer", "wave", "none"]
WALL_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".pnm", ".tga"}

DEFAULTS: dict[str, Any] = {
    "accent": "cyan",
    "opacity": {"active": 1.0, "inactive": 0.94, "fullscreen": 1.0, "terminal": 0.9},
    "blur": {"enabled": True, "strength": "high"},
    "shadow": True,
    "glow": False,
    "dim_inactive": False,
    "smart_gaps": False,
    "gaps": {"inner": 5, "outer": 12},
    "rounding": 12,
    "border_size": 2,
    "animations": "snappy",
    "monitor": {"mode": "highrr", "scale": "auto", "vrr": 2, "hdr_auto": True},
    "input": {"kb_layout": "us", "repeat_rate": 40, "repeat_delay": 280, "sensitivity": 0.0},
    "terminal": {"font": "JetBrainsMono Nerd Font", "size": 12.5, "padding": 14, "line_height": 108},
    "bar": {"position": "top", "music": True, "gpu": True, "system": True, "bluetooth": True, "music_width": 48},
    "wallpaper": {"dir": "~/Pictures/Wallpapers", "current": "", "transition": "grow"},
    "night_light": {"enabled": False, "temperature": 4500},
    "focus": {"minutes": 50, "dnd": True, "hide_bar": False},
    "idle": {"lock_minutes": 10, "screen_off_minutes": 15, "suspend_minutes": 0},
    # GTK apps (Nautilus, settings dialogs, file pickers…): NullVoid colors + icon theme ("" = leave as is)
    "gtk": {"theme": True, "icon_theme": "", "console_bridge": True},
    # Per-monitor choices from Settings › Display, keyed by output name (e.g. "DP-1").
    # Each: {"mode": "3440x1440@239.99", "position": "auto"|"XxY", "scale": "auto"|float, "transform": 0-7}
    "outputs": {},
}

# dotted key -> (kind, *constraints). Anything not listed is rejected by `set`.
SPEC: dict[str, tuple] = {
    "accent": ("enum", list(ACCENTS)),
    "opacity.active": ("float", 0.5, 1.0),
    "opacity.inactive": ("float", 0.5, 1.0),
    "opacity.fullscreen": ("float", 0.5, 1.0),
    "opacity.terminal": ("float", 0.5, 1.0),
    "blur.enabled": ("bool",),
    "blur.strength": ("enum", list(BLUR_STRENGTH)),
    "shadow": ("bool",),
    "glow": ("bool",),
    "dim_inactive": ("bool",),
    "smart_gaps": ("bool",),
    "gaps.inner": ("int", 0, 40),
    "gaps.outer": ("int", 0, 80),
    "rounding": ("int", 0, 20),  # 0.55 caps decoration:rounding at 20
    "border_size": ("int", 0, 6),
    "animations": ("enum", list(ANIMATION_PROFILES)),
    "monitor.mode": ("enum", ["highrr", "highres", "preferred"]),
    "monitor.scale": ("scale",),
    "monitor.vrr": ("int", 0, 3),
    "monitor.hdr_auto": ("bool",),
    "input.kb_layout": ("layout",),
    "input.repeat_rate": ("int", 10, 100),
    "input.repeat_delay": ("int", 150, 800),
    "input.sensitivity": ("float", -1.0, 1.0),
    "terminal.font": ("font",),
    "terminal.size": ("float", 7.0, 32.0),
    "terminal.padding": ("int", 0, 48),
    "terminal.line_height": ("int", 90, 150),
    "bar.position": ("enum", ["top", "bottom"]),
    "bar.music": ("bool",),
    "bar.gpu": ("bool",),
    "bar.system": ("bool",),
    "bar.music_width": ("int", 16, 120),
    "bar.bluetooth": ("bool",),
    "wallpaper.dir": ("path",),
    "wallpaper.current": ("path",),
    "wallpaper.transition": ("enum", WALL_TRANSITIONS),
    "night_light.enabled": ("bool",),
    "night_light.temperature": ("int", 2500, 6500),
    "focus.minutes": ("int", 5, 240),
    "focus.dnd": ("bool",),
    "focus.hide_bar": ("bool",),
    "idle.lock_minutes": ("int", 0, 240),
    "idle.screen_off_minutes": ("int", 0, 240),
    "idle.suspend_minutes": ("int", 0, 480),
    "gtk.theme": ("bool",),
    "gtk.icon_theme": ("icon_theme",),
    "gtk.console_bridge": ("bool",),
}


class SettingError(ValueError):
    pass


# ───────────────────────────────────────────────────────────────── paths ──
@dataclass(frozen=True)
class Paths:
    home: Path

    @classmethod
    def from_env(cls) -> "Paths":
        return cls(Path(os.environ.get("HOME") or os.path.expanduser("~")))

    @property
    def data_home(self) -> Path:
        x = os.environ.get("XDG_DATA_HOME")
        return Path(x) if x else self.home / ".local/share"

    @property
    def config(self) -> Path:
        x = os.environ.get("XDG_CONFIG_HOME")
        return Path(x) if x else self.home / ".config"

    @property
    def state(self) -> Path:
        x = os.environ.get("XDG_STATE_HOME")
        return (Path(x) if x else self.home / ".local/state") / "nullvoid"

    @property
    def cache(self) -> Path:
        x = os.environ.get("XDG_CACHE_HOME")
        return (Path(x) if x else self.home / ".cache") / "nullvoid"

    @property
    def share(self) -> Path:
        return self.home / ".local/share/nullvoid"

    @property
    def bin(self) -> Path:
        return self.home / ".local/bin"

    @property
    def nvctl(self) -> Path:
        return self.bin / "nvctl"

    @property
    def settings(self) -> Path:
        return self.config / "nullvoid/settings.json"

    @property
    def backups(self) -> Path:
        return self.share / "backups"

    def target(self, name: str) -> Path:
        return {
            "hypr": self.config / "hypr/nullvoid/generated.lua",
            "hyprlock": self.config / "hypr/nullvoid/hyprlock-colors.conf",
            "hypridle": self.config / "hypr/hypridle.conf",
            "waybar_config": self.config / "waybar/config.jsonc",
            "waybar_colors": self.config / "waybar/colors.css",
            "kitty": self.config / "kitty/nullvoid-generated.conf",
            "gtk4": self.config / "gtk-4.0/gtk.css",
            "gtk3": self.config / "gtk-3.0/gtk.css",
            "console_service": self.data_home / "dbus-1/services/org.gnome.Console.service",
            "fuzzel": self.config / "fuzzel/fuzzel.ini",
            "mako": self.config / "mako/config",
        }[name]


def expand(p: str, paths: Paths | None = None) -> Path:
    paths = paths or Paths.from_env()
    if p.startswith("~"):
        return paths.home / p[1:].lstrip("/")
    return Path(p)


# ───────────────────────────────────────────────────────── settings model ──
def _get(d: dict, dotted: str) -> Any:
    cur: Any = d
    for part in dotted.split("."):
        cur = cur[part]
    return cur


def _set(d: dict, dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    cur = d
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value


def coerce(key: str, value: Any) -> Any:
    """Convert/validate a raw value (str from CLI, or typed from the GUI)."""
    if key not in SPEC:
        raise SettingError(f"unknown setting '{key}'")
    kind, *c = SPEC[key]
    if kind == "bool":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off"):
            return False
        raise SettingError(f"{key}: expected on/off, got '{value}'")
    if kind in ("int", "float"):
        if isinstance(value, bool):
            raise SettingError(f"{key}: expected a number, got '{value}'")
        try:
            num = float(value) if isinstance(value, (int, float)) else float(str(value).strip().rstrip("%"))
        except ValueError:
            raise SettingError(f"{key}: expected a number, got '{value}'") from None
        if not math.isfinite(num):
            raise SettingError(f"{key}: must be finite")
        if kind == "float" and key.startswith("opacity.") and num > 1.0:
            num = num / 100.0  # accept "90" or "90%"
        lo, hi = c
        if not lo <= num <= hi:
            raise SettingError(f"{key}: {value} is outside {lo}..{hi}")
        return int(round(num)) if kind == "int" else round(num, 3)
    if kind == "enum":
        s = str(value).strip().lower()
        if s not in c[0]:
            raise SettingError(f"{key}: choose one of {', '.join(c[0])}")
        return s
    if kind == "scale":
        s = str(value).strip().lower()
        if s == "auto":
            return "auto"
        try:
            f = float(s)
        except ValueError:
            raise SettingError(f"{key}: 'auto' or a number like 1.25") from None
        if not 0.5 <= f <= 3.0:
            raise SettingError(f"{key}: scale must be within 0.5..3")
        return round(f, 4)
    if kind == "layout":
        s = str(value).strip()
        if not re.fullmatch(r"[a-z]{2,8}(\([a-z0-9_-]+\))?(,[a-z]{2,8})*", s):
            raise SettingError(f"{key}: xkb layout like 'us' or 'us,de'")
        return s
    if kind == "font":
        s = str(value).strip()
        if not s or len(s) > 80 or any(ch in s for ch in "\n\r\"'\\;{}"):
            raise SettingError(f"{key}: invalid font name")
        return s
    if kind == "icon_theme":
        s = str(value).strip()
        if s and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+ -]{0,63}", s):
            raise SettingError(f"{key}: invalid icon theme name")
        return s
    if kind == "path":
        s = str(value).strip()
        if "\n" in s or "\0" in s:
            raise SettingError(f"{key}: invalid path")
        return s
    raise SettingError(f"{key}: unsupported kind {kind}")


def normalize(raw: Any) -> tuple[dict, list[str]]:
    """Merge user settings over defaults, dropping anything invalid. Never raises."""
    out = copy.deepcopy(DEFAULTS)
    warnings: list[str] = []
    if not isinstance(raw, dict):
        return out, (["settings file is not an object; using defaults"] if raw is not None else [])
    for key in SPEC:
        try:
            value = _get(raw, key)
        except (KeyError, TypeError):
            continue
        try:
            _set(out, key, coerce(key, value))
        except SettingError as e:
            warnings.append(str(e))
    outputs = raw.get("outputs")
    if isinstance(outputs, dict):
        for name, spec in outputs.items():
            try:
                key = check_output_name(name)
                out["outputs"][key] = check_output_spec(spec)
            except SettingError as e:
                warnings.append(f"outputs.{name}: {e}")
    elif outputs is not None:
        warnings.append("outputs: expected an object")
    return out, warnings


# ─────────────────────────────────────────────────────────────── monitors ──
OUTPUT_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
MODE_RE = re.compile(r"(\d{3,5})x(\d{3,5})@(\d{2,3}(?:\.\d{1,3})?)(?:Hz)?")
POSITION_RE = re.compile(r"-?\d{1,5}x-?\d{1,5}")
SDR_WHITE_DEFAULT, SDR_WHITE_MIN, SDR_WHITE_MAX = 203, 80, 400
SCALES = ["auto", 1.0, 1.25, 1.5, 1.75, 2.0]
TRANSFORMS = [(0, "Normal"), (1, "Rotated 90°"), (2, "Rotated 180°"), (3, "Rotated 270°")]


def check_output_name(name: Any) -> str:
    if not isinstance(name, str) or not OUTPUT_NAME_RE.fullmatch(name):
        raise SettingError(f"invalid monitor name {name!r}")
    return name


def parse_mode(text: str) -> tuple[int, int, float] | None:
    m = MODE_RE.fullmatch(str(text).strip())
    if not m:
        return None
    w, h, hz = int(m.group(1)), int(m.group(2)), float(m.group(3))
    if not (320 <= w <= 16384 and 200 <= h <= 16384 and 23 <= hz <= 1000):
        return None
    return w, h, hz


def fmt_mode(w: int, h: int, hz: float) -> str:
    return f"{w}x{h}@{hz:.2f}"


def check_output_spec(spec: Any) -> dict:
    if not isinstance(spec, dict):
        raise SettingError("expected an object")
    out: dict[str, Any] = {}
    mode = parse_mode(spec.get("mode", ""))
    if mode is None:
        raise SettingError(f"mode must look like 3440x1440@239.99, got {spec.get('mode')!r}")
    out["mode"] = fmt_mode(*mode)
    pos = str(spec.get("position", "auto"))
    if pos != "auto" and not POSITION_RE.fullmatch(pos):
        raise SettingError(f"position must be 'auto' or like 0x0 / 3440x-240, got {pos!r}")
    out["position"] = pos
    sc = spec.get("scale", "auto")
    out["scale"] = coerce("monitor.scale", sc)
    tr = spec.get("transform", 0)
    if isinstance(tr, bool) or not isinstance(tr, int) or not 0 <= tr <= 7:
        raise SettingError("transform must be an integer 0-7")
    out["transform"] = tr
    hdr = spec.get("hdr", False)
    if not isinstance(hdr, bool):
        raise SettingError("hdr must be true or false")
    out["hdr"] = hdr
    # Luminance (nits) that SDR white maps to while HDR is on. Hyprland's own
    # default is 80 (sRGB studio reference), which makes every normal app look
    # dim next to SDR mode; 203 is the ITU-R BT.2408 reference white.
    # (Older 1.2.0 settings stored a 1.0-2.0 'sdr_brightness' multiplier; it is dropped.)
    white = spec.get("sdr_white", SDR_WHITE_DEFAULT)
    if isinstance(white, bool) or not isinstance(white, (int, float)) or not SDR_WHITE_MIN <= white <= SDR_WHITE_MAX:
        raise SettingError(f"sdr_white must be {SDR_WHITE_MIN}-{SDR_WHITE_MAX} nits")
    out["sdr_white"] = int(round(white))
    return out


def list_monitors() -> list[dict]:
    """Live monitors from Hyprland, including every mode each one advertises.
    Returns [] when not running inside Hyprland."""
    data = hyprctl_json("monitors", "all")
    if not isinstance(data, list):
        return []
    mons = []
    for m in data:
        if not isinstance(m, dict) or "name" not in m:
            continue
        modes = []
        for txt in m.get("availableModes") or []:
            pm = parse_mode(txt)
            if pm and pm not in modes:
                modes.append(pm)
        cur = (int(m.get("width", 0)), int(m.get("height", 0)), float(m.get("refreshRate", 0.0)))
        if cur[0] and cur not in modes and not any(abs(x[2] - cur[2]) < 0.05 and x[:2] == cur[:2] for x in modes):
            modes.append(cur)
        modes.sort(key=lambda t: (-(t[0] * t[1]), -t[2]))
        mons.append({
            "name": m["name"],
            "description": re.sub(r"\s*\(" + re.escape(str(m["name"])) + r"\)\s*$", "",
                                  str(m.get("description") or "")).strip(),
            "current": cur,
            "position": f"{int(m.get('x', 0))}x{int(m.get('y', 0))}",
            "scale": float(m.get("scale", 1.0)),
            "transform": int(m.get("transform", 0)),
            "disabled": bool(m.get("disabled", False)),
            "modes": modes,
            # hardwareDetails.hdr: the monitor's EDID advertises HDR (Hyprland 0.57+; None = unknown)
            "hdr_capable": (m.get("hardwareDetails") or {}).get("hdr") if isinstance(m.get("hardwareDetails"), dict) else None,
            "hdr_on": str(m.get("colorManagementPreset", "")).lower() in ("hdr", "hdredid"),
            "sdr_white": int(m.get("sdrMaxLuminance") or SDR_WHITE_DEFAULT),
            "best_refresh": max((x[2] for x in modes), default=cur[2]),
        })
    return mons


def resolutions(modes: list[tuple[int, int, float]]) -> list[tuple[int, int]]:
    seen: list[tuple[int, int]] = []
    for w, h, _ in modes:
        if (w, h) not in seen:
            seen.append((w, h))
    return sorted(seen, key=lambda r: (-(r[0] * r[1]), -r[0]))


def refresh_rates(modes: list[tuple[int, int, float]], res: tuple[int, int]) -> list[float]:
    return sorted({hz for w, h, hz in modes if (w, h) == res}, reverse=True)


def refresh_labels(rates: list[float]) -> list[str]:
    """'240 Hz', but keep decimals where rounding would make two entries look identical."""
    rounded = [round(r) for r in rates]
    return [f"{r:.2f} Hz" if rounded.count(round(r)) > 1 else f"{round(r)} Hz" for r in rates]


def set_output(name: str, mode: str | None = None, *, position: str | None = None, scale: Any = None,
               transform: int | None = None, hdr: bool | None = None, sdr_white: int | None = None,
               paths: Paths | None = None, live: bool = True) -> dict:
    """Pin one monitor. Unspecified fields keep the pinned value, else the live value,
    so changing the refresh rate never moves or rescales the monitor."""
    paths = paths or Paths.from_env()
    name = check_output_name(name)
    s = load(paths)
    cur = dict(s["outputs"].get(name) or {})
    if not cur:
        live_mon = next((m for m in list_monitors() if m["name"] == name), None)
        if live_mon:
            cur = {"mode": fmt_mode(*live_mon["current"]), "position": live_mon["position"],
                   "scale": round(live_mon["scale"], 4), "transform": live_mon["transform"],
                   "hdr": live_mon["hdr_on"],
                   # live default (80) is the problem we're fixing; only inherit a value someone chose
                   "sdr_white": live_mon["sdr_white"] if live_mon["sdr_white"] > 80 else SDR_WHITE_DEFAULT}
    for key, val in (("mode", mode), ("position", position), ("scale", scale), ("transform", transform),
                     ("hdr", hdr), ("sdr_white", sdr_white)):
        if val is not None:
            cur[key] = val
    s["outputs"][name] = check_output_spec(cur)
    apply(s, paths, live=live)
    return s["outputs"][name]


def clear_output(name: str, paths: Paths | None = None, live: bool = True) -> bool:
    paths = paths or Paths.from_env()
    s = load(paths)
    if s["outputs"].pop(name, None) is None:
        return False
    apply(s, paths, live=live)
    return True


def restore_output(name: str, previous: dict | None, paths: Paths | None = None, live: bool = True) -> None:
    """Undo helper for the 'keep these display settings?' countdown."""
    paths = paths or Paths.from_env()
    s = load(paths)
    if previous is None:
        s["outputs"].pop(name, None)
    else:
        s["outputs"][name] = check_output_spec(previous)
    apply(s, paths, live=live)


def load(paths: Paths | None = None) -> dict:
    paths = paths or Paths.from_env()
    try:
        raw = json.loads(paths.settings.read_text())
    except FileNotFoundError:
        raw = None
    except (OSError, json.JSONDecodeError):
        raw = {}
    s, _ = normalize(raw)
    return s


def reset_settings(paths: Paths | None = None) -> dict:
    """Defaults, but keep the wallpaper you are looking at and your folder."""
    cur = load(paths)
    s = copy.deepcopy(DEFAULTS)
    s["wallpaper"] = dict(cur["wallpaper"])
    return s


def save(settings: dict, paths: Paths | None = None) -> None:
    paths = paths or Paths.from_env()
    s, _ = normalize(settings)
    atomic_write(paths.settings, json.dumps(s, indent=2, sort_keys=True) + "\n")


def atomic_write(path: Path, text: str) -> bool:
    """Write only if content changed. Returns True if the file was (re)written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.read_text() == text:
            return False
    except (FileNotFoundError, UnicodeDecodeError, IsADirectoryError):
        pass
    tmp = path.with_name(f".{path.name}.nv-tmp-{os.getpid()}")
    tmp.write_text(text)
    os.replace(tmp, path)
    return True


# ─────────────────────────────────────────────────────────────── helpers ──
def accent(s: dict) -> tuple[str, str]:
    a, b, _ = ACCENTS.get(s["accent"], ACCENTS["cyan"])
    return a, b


def glass_level(s: dict) -> int:
    t = s["opacity"]["terminal"] * 100
    return min(GLASS_LEVELS, key=lambda lv: abs(lv - t))


def apply_glass(s: dict, level: int) -> dict:
    """Glass presets: terminal background = level; unfocused windows dim
    proportionally (60% of the terminal's transparency); focused windows stay
    100% so text you are reading is never see-through."""
    if level not in GLASS_LEVELS:
        raise SettingError(f"glass level must be one of {GLASS_LEVELS}")
    s = copy.deepcopy(s)
    t = level / 100
    s["opacity"]["terminal"] = round(t, 3)
    s["opacity"]["inactive"] = round(1 - (1 - t) * 0.6, 3)
    s["opacity"]["active"] = 1.0
    return s


def hexa(h: str, alpha: float = 1.0) -> str:
    return f"{h}{int(round(alpha * 255)):02x}"


def css_rgba(h: str, alpha: float) -> str:
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


# ──────────────────────────────────────────────────────────── generators ──
def lua_literal(v: Any, indent: int = 0) -> str:
    pad = "    " * indent
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(v, (list, tuple)):
        if not v:
            return "{}"
        return "{\n" + "\n".join(f"{pad}    {lua_literal(x, indent + 1)}," for x in v) + f"\n{pad}}}"
    if isinstance(v, dict):
        if not v:
            return "{}"
        items = []
        for k in sorted(v):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
                raise ValueError(f"bad lua key {k!r}")
            items.append(f"{pad}    {k} = {lua_literal(v[k], indent + 1)},")
        return "{\n" + "\n".join(items) + f"\n{pad}}}"
    raise TypeError(f"cannot render {type(v)}")


def hypr_data(s: dict) -> dict:
    a, b = accent(s)
    size, passes = BLUR_STRENGTH[s["blur"]["strength"]]
    data = {
        "accent": a, "accent2": b,
        "opacity": {k: float(s["opacity"][k]) for k in ("active", "inactive", "fullscreen")},
        "blur": {"enabled": s["blur"]["enabled"], "size": size, "passes": passes},
        "shadow": s["shadow"], "glow": s["glow"],
        "dim_inactive": s["dim_inactive"], "smart_gaps": s["smart_gaps"],
        "gaps": dict(s["gaps"]), "rounding": s["rounding"], "border_size": s["border_size"],
        "animations": s["animations"],
        "monitor": dict(s["monitor"]),
        "input": {**s["input"], "sensitivity": float(s["input"]["sensitivity"])},
    }
    if s.get("outputs"):
        data["outputs"] = [
            {"output": name, "mode": o["mode"], "position": o["position"],
             "scale": o["scale"] if o["scale"] == "auto" else float(o["scale"]), "transform": o["transform"],
             "hdr": o["hdr"], "sdr_white": int(o["sdr_white"])}
            for name, o in sorted(s["outputs"].items())
        ]
    return data


def gen_hypr(s: dict) -> str:
    return ("-- GENERATED by nvctl from ~/.config/nullvoid/settings.json — do not edit.\n"
            "-- Change values in NullVoid Settings (SUPER+I) or override in hypr/user.lua.\n"
            "return " + lua_literal(hypr_data(s)) + "\n")


def gen_kitty(s: dict) -> str:
    a, _ = accent(s)
    t = s["terminal"]
    return "\n".join([
        "# GENERATED by nvctl — edit via NullVoid Settings or kitty.conf (loaded after this).",
        f"font_family      {t['font']}",
        f"font_size        {t['size']}",
        f"modify_font      cell_height {t['line_height']}%",
        f"window_padding_width {t['padding']}",
        f"background_opacity {s['opacity']['terminal']}",
        f"cursor           #{a}",
        f"cursor_text_color #{PALETTE['base']}",
        f"active_border_color #{a}",
        f"active_tab_background #{a}",
        f"url_color        #{a}",
        "",
    ])


def gen_waybar_colors(s: dict) -> str:
    a, b = accent(s)
    p = PALETTE
    lines = ["/* GENERATED by nvctl — palette + accent for style.css */"]
    for name, val in [("accent", a), ("accent2", b), ("base", p["base"]), ("surface", p["surface"]),
                      ("overlay", p["overlay"]), ("line", p["line"]), ("muted", p["muted"]),
                      ("subtext", p["subtext"]), ("text", p["text"]), ("bright", p["bright"]),
                      ("red", p["red"]), ("green", p["green"]), ("yellow", p["yellow"])]:
        lines.append(f"@define-color {name} #{val};")
    # Bar island translucency follows the glass level so it matches windows.
    island = max(0.55, min(0.92, s["opacity"]["terminal"] - 0.06))
    lines.append(f"@define-color island {css_rgba(p['surface'], island)};")
    lines.append(f"@define-color island_hover {css_rgba(p['overlay'], min(0.98, island + 0.08))};")
    lines.append(f"@define-color accent_soft {css_rgba(a, 0.16)};")
    lines.append(f"@define-color accent_line {css_rgba(a, 0.45)};")
    return "\n".join(lines) + "\n"


def gen_waybar_config(s: dict, paths: Paths) -> dict:
    a, _ = accent(s)
    ctl = shlex.quote(str(paths.nvctl))
    bar = s["bar"]
    right: list[str] = []
    if bar["music"]:
        right.append("custom/music")
    right.append("custom/focus")
    if bar["system"]:
        right += ["cpu", "memory"]
    if bar["gpu"]:
        right.append("custom/gpu")
    right += ["battery", "pulseaudio", "network"]
    if bar["bluetooth"]:
        right.append("bluetooth")
    right += ["tray", "custom/notifications", "custom/night", "custom/settings", "custom/power"]
    return {
        "layer": "top",
        "position": bar["position"],
        "height": 34,
        "margin-top": 8 if bar["position"] == "top" else 0,
        "margin-bottom": 8 if bar["position"] == "bottom" else 0,
        "margin-left": 10, "margin-right": 10,
        "spacing": 6,
        "exclusive": True,
        "reload_style_on_change": True,
        "modules-left": ["custom/launcher", "hyprland/workspaces", "hyprland/window"],
        "modules-center": ["clock", "custom/record"],
        "modules-right": right,
        "custom/launcher": {"format": "\u25c8", "tooltip-format": "Apps (Super+Space)", "on-click": "fuzzel"},
        "hyprland/workspaces": {
            "format": "{name}", "persistent-workspaces": {"*": 5},
        },
        "hyprland/window": {"format": "{title}", "max-length": 56, "separate-outputs": True, "icon": False},
        "clock": {
            "format": "{:%a %d  %H:%M}",
            "format-alt": "{:%A, %d %B %Y  %H:%M:%S}",
            "interval": 1,
            "tooltip-format": "<tt>{calendar}</tt>",
            "calendar": {
                "mode": "month", "weeks-pos": "left", "on-scroll": 1,
                "format": {
                    "months": f"<span color='#{PALETTE['bright']}'><b>{{}}</b></span>",
                    "weeks": f"<span color='#{PALETTE['muted']}'>{{}}</span>",
                    "weekdays": f"<span color='#{PALETTE['subtext']}'>{{}}</span>",
                    "today": f"<span color='#{a}'><b><u>{{}}</u></b></span>",
                },
            },
            "actions": {"on-scroll-up": "shift_up", "on-scroll-down": "shift_down", "on-click-right": "mode"},
        },
        "custom/record": {
            "exec": f"{ctl} bar record", "return-type": "json", "exec-on-event": False,
            "hide-empty-text": True, "restart-interval": 3,
            "on-click": f"{ctl} record pause", "on-click-right": f"{ctl} record stop",
        },
        "custom/music": {
            "exec": f"{ctl} bar music", "return-type": "json", "escape": False,
            "on-click": "playerctl play-pause", "on-click-right": "playerctl next",
            "on-click-middle": "playerctl previous",
            "on-scroll-up": "playerctl volume 0.05+", "on-scroll-down": "playerctl volume 0.05-",
        },
        "custom/focus": {
            "exec": f"{ctl} bar focus", "return-type": "json",
            "on-click": f"{ctl} focus toggle", "on-click-right": f"{ctl} focus extend 10",
        },
        "cpu": {"format": "\U000f035b {usage}%", "interval": 3, "states": {"warning": 70, "critical": 90}},
        "memory": {"format": "\U000f061a {percentage}%", "interval": 5,
                   "tooltip-format": "{used:0.1f} / {total:0.1f} GiB used", "states": {"warning": 75, "critical": 90}},
        "custom/gpu": {"exec": f"{ctl} bar gpu", "return-type": "json", "exec-if": "command -v nvidia-smi"},
        "battery": {"format": "{icon} {capacity}%", "format-charging": "\U000f0084 {capacity}%",
                    "format-icons": ["\U000f007a", "\U000f007c", "\U000f007e", "\U000f0080", "\U000f0079"],
                    "states": {"warning": 25, "critical": 12}, "tooltip-format": "{timeTo}"},
        "pulseaudio": {
            "format": "{icon} {volume}%", "format-muted": "\U000f075f muted",
            "format-icons": {"default": ["\U000f057f", "\U000f0580", "\U000f057e"], "headphone": "\U000f02cb"},
            "scroll-step": 5, "max-volume": 100,
            "on-click": f"{ctl} run mixer", "on-click-right": "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle",
            "tooltip-format": "{desc}",
        },
        "network": {
            "format-wifi": "\U000f0928 {signalStrength}%", "format-ethernet": "\U000f0200",
            "format-disconnected": "\U000f092d", "format-linked": "\U000f0200 no IP",
            "tooltip-format-wifi": "{essid} · {ipaddr}\n\u21e3 {bandwidthDownBytes}  \u21e1 {bandwidthUpBytes}",
            "tooltip-format-ethernet": "{ifname} · {ipaddr}/{cidr}\n\u21e3 {bandwidthDownBytes}  \u21e1 {bandwidthUpBytes}",
            "tooltip-format-disconnected": "Offline", "interval": 5,
            "on-click": f"{ctl} settings network",
            "on-click-right": "nm-connection-editor",
        },
        "bluetooth": {
            "format": "\U000f00af", "format-off": "\U000f00b2", "format-disabled": "",
            "format-no-controller": "", "format-connected": "\U000f00b1 {num_connections}",
            "format-connected-battery": "\U000f00b1 {device_battery_percentage}%",
            "tooltip-format": "{controller_alias} · {status}",
            "tooltip-format-connected": "{controller_alias}\n{device_enumerate}",
            "tooltip-format-enumerate-connected": "{device_alias}",
            "tooltip-format-enumerate-connected-battery": "{device_alias} · {device_battery_percentage}%",
            "on-click": f"{ctl} settings bluetooth", "on-click-right": f"{ctl} bt toggle",
        },
        "tray": {"icon-size": 15, "spacing": 8},
        "custom/notifications": {
            "format": "\uf0f3", "tooltip-format": "Notification history · Super+Ctrl+N",
            "on-click": shlex.quote(str(paths.bin / "nv-panel")) + " history",
        },
        "custom/night": {
            "exec": f"{ctl} bar night", "return-type": "json", "interval": "once", "signal": 9,
            "on-click": f"{ctl} night toggle",
        },
        "custom/settings": {"format": "\U000f0493", "tooltip-format": "NullVoid Settings (Super+I)", "on-click": f"{ctl} settings"},
        "custom/power": {"format": "\U000f0425", "tooltip-format": "Power menu (Super+X)", "on-click": f"{ctl} menu power"},
    }


def gen_waybar_config_text(s: dict, paths: Paths) -> str:
    return ("// GENERATED by nvctl — use NullVoid Settings (Super+I) to change the bar.\n"
            + json.dumps(gen_waybar_config(s, paths), indent=2, ensure_ascii=False) + "\n")


_FUZZEL_EXT: bool | None = None


def fuzzel_extended_colors() -> bool:
    """Newer fuzzel has [colors] prompt/input/placeholder/counter; older versions
    reject them and refuse to start. Ask the installed fuzzel instead of guessing
    by version: it parses the config before connecting to Wayland, so a probe with
    no compositor reports unknown keys and exits. Cached per fuzzel version."""
    global _FUZZEL_EXT
    if _FUZZEL_EXT is not None:
        return _FUZZEL_EXT
    if not have("fuzzel"):
        _FUZZEL_EXT = True
        return True
    import tempfile
    ver = run(["fuzzel", "--version"]).stdout.strip()
    cache = Paths.from_env().cache / "fuzzel-colors.json"
    try:
        data = json.loads(cache.read_text())
        if data.get("version") == ver:
            _FUZZEL_EXT = bool(data["extended"])
            return _FUZZEL_EXT
    except (OSError, ValueError, KeyError):
        pass
    with tempfile.TemporaryDirectory() as td:
        ini = Path(td) / "probe.ini"
        ini.write_text("[colors]\nprompt=5cd0e6ff\ninput=eef2f8ff\nplaceholder=6e7d93ff\ncounter=6e7d93ff\n")
        rt = Path(td) / "rt"
        rt.mkdir(mode=0o700)
        env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
        env.update(XDG_RUNTIME_DIR=str(rt), WAYLAND_DISPLAY="nullvoid-probe-none")
        try:
            r = subprocess.run(["fuzzel", "--config", str(ini), "--dmenu"], input="", capture_output=True,
                               text=True, timeout=5, env=env)
            out = r.stderr + r.stdout
        except (OSError, subprocess.TimeoutExpired):
            out = "not a valid option"
    # Supported only if fuzzel got past config parsing (it then fails to reach
    # the fake Wayland display) without complaining about the color keys.
    _FUZZEL_EXT = "not a valid option" not in out and "wayland" in out.lower()
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"version": ver, "extended": _FUZZEL_EXT}))
    except OSError:
        pass
    return _FUZZEL_EXT


def gen_fuzzel(s: dict, extended: bool | None = None) -> str:
    a, b = accent(s)
    p = PALETTE
    font = s["terminal"]["font"]
    ext = fuzzel_extended_colors() if extended is None else extended
    extra = [f"prompt={hexa(a)}", f"placeholder={hexa(p['muted'])}", f"input={hexa(p['bright'])}",
             f"counter={hexa(p['muted'])}"] if ext else []
    return "\n".join([
        "# GENERATED by nvctl",
        "[main]",
        f"font={font}:size=12",
        # ASCII on purpose: fuzzel rejects non-ASCII strings under a non-UTF-8 locale
        # and then refuses to start. Menus launched via nvctl inherit Python's
        # UTF-8 LC_CTYPE (PEP 538) and can use the ❯ glyph safely.
        'prompt="> "',
        "terminal=kitty -e",
        "layer=overlay",
        "width=44",
        "lines=10",
        "horizontal-pad=22",
        "vertical-pad=16",
        "inner-pad=10",
        "line-height=24",
        "show-actions=no",
        "",
        "[colors]",
        f"background={hexa(p['base'], 0.93)}",
        f"text={hexa(p['text'])}",
        *extra,
        f"match={hexa(a)}",
        f"selection={hexa(p['selection'])}",
        f"selection-text={hexa(p['bright'])}",
        f"selection-match={hexa(b)}",
        f"border={hexa(a, 0.8)}",
        "",
        "[border]",
        "width=2",
        f"radius={max(0, min(s['rounding'] + 2, 24))}",
        "",
    ])


def gen_mako(s: dict) -> str:
    a, _ = accent(s)
    p = PALETTE
    return "\n".join([
        "# GENERATED by nvctl",
        f"font={s['terminal']['font']} 11",
        f"background-color=#{hexa(p['surface'], 0.92)}",
        f"text-color=#{p['text']}",
        f"border-color=#{a}",
        f"progress-color=over #{hexa(a, 0.35)}",
        "border-size=2",
        f"border-radius={max(0, min(s['rounding'] + 2, 24))}",
        "padding=12,16",
        "margin=12",
        "width=380",
        "height=180",
        "max-visible=4",
        "default-timeout=6000",
        "layer=overlay",
        "anchor=top-right",
        "icons=1",
        "max-icon-size=48",
        "markup=1",
        "",
        "[urgency=low]",
        f"border-color=#{p['line']}",
        "",
        "[urgency=critical]",
        f"border-color=#{p['red']}",
        "default-timeout=0",
        "",
        "[app-name=nullvoid-osd]",
        "width=280",
        "default-timeout=1400",
        "group-by=app-name",
        "",
        # Must stay last so it overrides everything above.
        "[mode=do-not-disturb]",
        "invisible=1",
        "",
    ])


def gen_hyprlock_colors(s: dict) -> str:
    a, b = accent(s)
    p = PALETTE
    return "\n".join([
        "# GENERATED by nvctl — sourced by hyprlock.conf",
        f"$accent = rgb({a})",
        f"$accent2 = rgb({b})",
        f"$text = rgb({p['text']})",
        f"$subtext = rgb({p['subtext']})",
        f"$surface = rgba({hexa(p['surface'], 0.85)})",
        f"$red = rgb({p['red']})",
        f"$font = {s['terminal']['font']}",
        "",
    ])


def gen_hypridle(s: dict, paths: Paths) -> str:
    ctl = str(paths.nvctl)
    idle = s["idle"]
    out = [
        "# GENERATED by nvctl — idle timeouts are set in NullVoid Settings › Power.",
        "general {",
        "    lock_cmd = pidof swaylock || swaylock -f -c 151b24",
    "    inhibit_sleep = 3",
        "    before_sleep_cmd = loginctl lock-session",
        f"    after_sleep_cmd = {ctl} dpms on",
        "}",
    ]
    if idle["lock_minutes"] > 0:
        out += ["", "listener {", f"    timeout = {idle['lock_minutes'] * 60}",
                "    on-timeout = loginctl lock-session", "}"]
    if idle["screen_off_minutes"] > 0:
        out += ["", "listener {", f"    timeout = {idle['screen_off_minutes'] * 60}",
                f"    on-timeout = {ctl} dpms off", f"    on-resume = {ctl} dpms on", "}"]
    if idle["suspend_minutes"] > 0:
        out += ["", "listener {", f"    timeout = {idle['suspend_minutes'] * 60}",
                "    on-timeout = systemctl suspend", "}"]
    return "\n".join(out) + "\n"



# ─────────────────────────────────────────────────────────────── GTK theme ──
def _gtk_colors(s: dict) -> list[tuple[str, str]]:
    """(libadwaita name, value). Depth comes from three steps of the same
    blue-graphite: sidebar (mantle) < window/content (base) < cards & menus (surface)."""
    a, _ = accent(s)
    p = PALETTE
    fg = f"#{p['text']}"
    return [
        ("accent_color", f"#{a}"), ("accent_bg_color", f"#{a}"), ("accent_fg_color", f"#{p['base']}"),
        ("destructive_color", f"#{p['red']}"), ("destructive_bg_color", f"#{p['red']}"),
        ("destructive_fg_color", f"#{p['base']}"),
        ("success_color", f"#{p['green']}"), ("warning_color", f"#{p['yellow']}"), ("error_color", f"#{p['red']}"),
        ("window_bg_color", f"#{p['base']}"), ("window_fg_color", fg),
        ("view_bg_color", f"#{p['base']}"), ("view_fg_color", fg),
        ("headerbar_bg_color", f"#{p['base']}"), ("headerbar_fg_color", fg),
        ("headerbar_border_color", f"#{p['line']}"), ("headerbar_backdrop_color", f"#{p['base']}"),
        ("headerbar_shade_color", "rgba(0, 0, 0, 0.36)"),
        ("sidebar_bg_color", f"#{p['mantle']}"), ("sidebar_fg_color", fg),
        ("sidebar_backdrop_color", f"#{p['mantle']}"), ("sidebar_border_color", f"#{p['line']}"),
        ("sidebar_shade_color", "rgba(0, 0, 0, 0.36)"),
        ("secondary_sidebar_bg_color", f"#{p['mantle']}"), ("secondary_sidebar_fg_color", fg),
        ("card_bg_color", f"#{p['surface']}"), ("card_fg_color", fg), ("card_shade_color", "rgba(0, 0, 0, 0.36)"),
        ("dialog_bg_color", f"#{p['surface']}"), ("dialog_fg_color", fg),
        ("popover_bg_color", f"#{p['surface']}"), ("popover_fg_color", fg),
        ("popover_shade_color", "rgba(0, 0, 0, 0.36)"),
        ("thumbnail_bg_color", f"#{p['surface']}"), ("thumbnail_fg_color", fg),
        ("shade_color", "rgba(0, 0, 0, 0.36)"), ("scrollbar_outline_color", "rgba(0, 0, 0, 0.5)"),
    ]


GTK_EXTRA = """
/* Selection and focus in the accent, softly (not a solid block of color). */
selection, *:selected, row:selected, .view:selected, gridview > child:selected,
columnview > listview > row:selected { background-color: alpha(@accent_bg_color, 0.22); color: @window_fg_color; }
row:selected:hover { background-color: alpha(@accent_bg_color, 0.28); }
/* Menus: rounded, hairline border, no harsh outline. */
popover.menu > contents, popover > contents {
  border-radius: 12px; border: 1px solid alpha(@window_fg_color, 0.08);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
}
popover.menu modelbutton { border-radius: 7px; min-height: 30px; }
/* Sidebar rows with a little air. */
.navigation-sidebar > row { border-radius: 8px; margin: 1px 6px; }
"""


GTK3_EXTRA = """
window.background, .background { background-color: @window_bg_color; color: @window_fg_color; }
treeview.view, iconview, .view, textview text, list { background-color: @view_bg_color; color: @view_fg_color; }
placessidebar, placessidebar list, .sidebar, stacksidebar list { background-color: @sidebar_bg_color; }
headerbar, .titlebar { background: @headerbar_bg_color; color: @headerbar_fg_color; box-shadow: none;
                       border-bottom: 1px solid @headerbar_border_color; }
treeview.view:hover, row:hover { background-color: alpha(@window_fg_color, 0.05); }
treeview.view:selected, treeview.view:selected:focus, iconview:selected, .view:selected, row:selected,
placessidebar row:selected, flowboxchild:selected {
  background-color: alpha(@accent_bg_color, 0.25); color: @window_fg_color;
}
treeview.view:selected:focus, row:selected:focus { background-color: alpha(@accent_bg_color, 0.32); }
button.suggested-action { background: @accent_bg_color; color: @accent_fg_color; border-color: transparent; }
selection { background-color: alpha(@accent_bg_color, 0.35); color: @window_fg_color; }
"""

GTK3_THEMES = ["adw-gtk3-dark", "adw-gtk3"]


def gtk3_theme_installed() -> str | None:
    paths = Paths.from_env()
    for name in GTK3_THEMES[:1]:
        for root in (paths.home / ".local/share/themes", paths.home / ".themes", Path("/usr/share/themes"),
                     Path("/usr/local/share/themes")):
            if (root / name / "gtk-3.0").is_dir():
                return name
    return None


def gen_console_service(s: dict, paths: Paths) -> str | None:
    """D-Bus activation file that makes Nautilus' "Open in Console" open kitty.
    Nautilus (49) hardcodes a D-Bus call to org.gnome.Console → org.freedesktop.Application.Open;
    a user service file takes precedence over the system one. None = remove it."""
    if not s["gtk"]["console_bridge"]:
        return None
    return ("# GENERATED by nvctl — routes Nautilus \"Open in Console\" to your terminal.\n"
            "# Turn off in Settings › Appearance › GTK apps.\n"
            "[D-BUS Service]\nName=org.gnome.Console\n"
            f"Exec={paths.bin / 'nv-console-bridge'}\n")


def gen_gtk4(s: dict) -> str:
    if not s["gtk"]["theme"]:
        return "/* NullVoid GTK theming is off (Settings › Appearance). */\n"
    cols = _gtk_colors(s)
    named = "\n".join(f"@define-color {k} {v};" for k, v in cols)
    # libadwaita >= 1.6 reads CSS variables; older releases read the named colors.
    variables = "\n".join(f"  --{k.replace('_', '-')}: {v};" for k, v in cols)
    return ("/* GENERATED by nvctl — NullVoid colors for GTK 4 / libadwaita apps.\n"
            " * Turn off in Settings › Appearance › GTK apps. Restart an app to see changes. */\n"
            + named + "\n\n:root {\n" + variables + "\n}\n" + GTK_EXTRA)


def gen_gtk3(s: dict) -> str:
    if not s["gtk"]["theme"]:
        return "/* NullVoid GTK theming is off (Settings › Appearance). */\n"
    cols = dict(_gtk_colors(s))
    # adw-gtk3 uses the libadwaita names; stock Adwaita (gtk3) uses theme_* names.
    legacy = {
        "theme_bg_color": cols["window_bg_color"], "theme_fg_color": cols["window_fg_color"],
        "theme_base_color": cols["view_bg_color"], "theme_text_color": cols["view_fg_color"],
        "theme_selected_bg_color": cols["accent_bg_color"], "theme_selected_fg_color": cols["accent_fg_color"],
        "insensitive_bg_color": cols["window_bg_color"], "borders": f"#{PALETTE['line']}",
    }
    lines = [f"@define-color {k} {v};" for k, v in list(cols.items()) + list(legacy.items())]
    return ("/* GENERATED by nvctl — NullVoid colors for GTK 3 apps (save dialogs in browsers, pavucontrol…).\n"
            " * The adw-gtk3 theme reads the named colors below; the explicit rules after them make\n"
            " * backgrounds and selection right even under the stock Adwaita theme. */\n"
            + "\n".join(lines) + "\n" + GTK3_EXTRA)


def list_icon_themes() -> list[str]:
    """Installed icon themes (not cursor-only themes), by directory name."""
    paths = Paths.from_env()
    roots = [paths.home / ".local/share/icons", paths.home / ".icons", Path("/usr/share/icons"),
             Path("/usr/local/share/icons")]
    names = set()
    for root in roots:
        if not root.is_dir():
            continue
        for d in root.iterdir():
            idx = d / "index.theme"
            if d.name in ("hicolor", "default", "locolor") or not idx.is_file():
                continue
            try:
                text = idx.read_text(errors="replace")
            except OSError:
                continue
            if re.search(r"^Directories\s*=\s*\S", text, re.M):
                names.add(d.name)
    return sorted(names, key=str.lower)


def _gset(key: str, want: str) -> None:
    cur = run(["gsettings", "get", "org.gnome.desktop.interface", key]).stdout.strip().strip("'")
    if cur != want:
        run(["gsettings", "set", "org.gnome.desktop.interface", key, want])


def sync_icon_theme(s: dict) -> None:
    """Icon theme, and the GTK 3 theme (adw-gtk3-dark) so GTK 3 dialogs follow the NullVoid colors."""
    if not have("gsettings"):
        return
    if s["gtk"]["icon_theme"]:
        _gset("icon-theme", s["gtk"]["icon_theme"])
    if s["gtk"]["theme"]:
        theme = gtk3_theme_installed()
        if theme:
            _gset("gtk-theme", theme)


def render_all(s: dict, paths: Paths) -> dict[str, str]:
    return {
        "hypr": gen_hypr(s),
        "kitty": gen_kitty(s),
        "gtk4": gen_gtk4(s),
        "gtk3": gen_gtk3(s),
        "waybar_colors": gen_waybar_colors(s),
        "waybar_config": gen_waybar_config_text(s, paths),
        "fuzzel": gen_fuzzel(s),
        "mako": gen_mako(s),
        "hyprlock": gen_hyprlock_colors(s),
        "hypridle": gen_hypridle(s, paths),
    }


# ────────────────────────────────────────────────────────── process utils ──
def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def run(argv: list[str], timeout: float = 5, input: str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, input=input)
    except (FileNotFoundError, subprocess.TimeoutExpired, PermissionError) as e:
        return subprocess.CompletedProcess(argv, 127, "", str(e))


def spawn(argv: list[str], env: dict | None = None) -> int | None:
    """Start a detached process (survives nvctl exiting)."""
    try:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True,
                             env={**os.environ, **(env or {})})
        return p.pid
    except (FileNotFoundError, PermissionError):
        return None


def running(name: str) -> bool:
    return run(["pgrep", "-x", name]).returncode == 0


def pkill(name: str, sig: str = "TERM") -> bool:
    return run(["pkill", f"-{sig}", "-x", name]).returncode == 0


def in_hyprland() -> bool:
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")) and have("hyprctl")


def hyprctl_json(*args: str) -> Any:
    r = run(["hyprctl", "-j", *args])
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


def hypr_version() -> tuple[int, int, int] | None:
    data = hyprctl_json("version")
    tag = ""
    if isinstance(data, dict):
        tag = str(data.get("tag") or data.get("version") or "")
    if not tag and have("Hyprland"):
        tag = run(["Hyprland", "--version"]).stdout
    return parse_version(tag)


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def notify(summary: str, body: str = "", *, icon: str = "", urgency: str = "normal",
           osd_tag: str = "", value: int | None = None, timeout_ms: int | None = None,
           paths: Paths | None = None) -> None:
    if not have("notify-send"):
        return
    argv = ["notify-send", "-a", "nullvoid-osd" if osd_tag else "NullVoid", "-u", urgency]
    if icon:
        argv += ["-i", icon]
    if value is not None:
        argv += ["-h", f"int:value:{max(0, min(100, value))}"]
    if timeout_ms is not None:
        argv += ["-t", str(timeout_ms)]
    idfile = None
    if osd_tag:
        paths = paths or Paths.from_env()
        idfile = paths.state / f"osd-{osd_tag}.id"
        try:
            prev = idfile.read_text().strip()
            if prev.isdigit():
                argv += ["-r", prev]
        except OSError:
            pass
        argv += ["-p"]
    argv += ["--", summary] + ([body] if body else [])
    r = run(argv)
    if r.returncode != 0 and osd_tag:  # older libnotify: no -r/-p; retry plain
        argv = [x for x in argv if x not in ("-p",)]
        if "-r" in argv:
            i = argv.index("-r")
            del argv[i:i + 2]
        run(argv)
        return
    if idfile and r.stdout.strip().isdigit():
        idfile.parent.mkdir(parents=True, exist_ok=True)
        idfile.write_text(r.stdout.strip())


# ──────────────────────────────────────────────────────────────── apply ──
RELOADERS: dict[str, Callable[[], None]] = {}


def _reload_hypr() -> None:
    if in_hyprland():
        run(["hyprctl", "reload"])


def _reload_kitty() -> None:
    pkill("kitty", "USR1")  # kitty re-reads kitty.conf on SIGUSR1


def _reload_dbus() -> None:
    """Ask the session bus to re-read service files (dbus-broker doesn't watch them)."""
    if have("gdbus"):
        run(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path",
             "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.ReloadConfig"])


def _reload_waybar() -> None:
    pkill("waybar", "USR2")  # waybar reloads config + style on SIGUSR2


def _reload_mako() -> None:
    if running("mako") and have("makoctl"):
        run(["makoctl", "reload"])


def _restart_hypridle() -> None:
    if in_hyprland() and have("hypridle"):
        pkill("hypridle")
        time.sleep(0.15)
        spawn(["hypridle"])


RELOADERS.update({
    "hypr": _reload_hypr, "kitty": _reload_kitty, "waybar_colors": _reload_waybar,
    "waybar_config": _reload_waybar, "mako": _reload_mako, "hypridle": _restart_hypridle,
    "console_service": _reload_dbus,
})


def write_targets(s: dict, paths: Paths) -> list[str]:
    changed = []
    for name, text in render_all(s, paths).items():
        if atomic_write(paths.target(name), text):
            changed.append(name)
    svc = paths.target("console_service")
    want = gen_console_service(s, paths)
    if want is None:
        if svc.exists():
            svc.unlink()
            changed.append("console_service")
    elif atomic_write(svc, want):
        changed.append("console_service")
    return changed



def apply(s: dict | None = None, paths: Paths | None = None, live: bool = True) -> list[str]:
    """Persist settings, regenerate files, reload what changed. Returns changed targets."""
    paths = paths or Paths.from_env()
    s = load(paths) if s is None else normalize(s)[0]
    save(s, paths)
    changed = write_targets(s, paths)
    if live:
        done: set[Callable] = set()
        for name in changed:
            fn = RELOADERS.get(name)
            if fn and fn not in done:
                done.add(fn)
                fn()
        nl_sync(s)
        sync_icon_theme(s)
    return changed


def set_values(pairs: Iterable[tuple[str, Any]], paths: Paths | None = None, live: bool = True) -> dict:
    paths = paths or Paths.from_env()
    s = load(paths)
    for key, value in pairs:
        _set(s, key, coerce(key, value))
    apply(s, paths, live=live)
    return s


# ─────────────────────────────────────────────────────────── wallpapers ──
def list_wallpapers(s: dict, paths: Paths | None = None) -> list[Path]:
    root = expand(s["wallpaper"]["dir"], paths)
    if not root.is_dir():
        return []
    files = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in WALL_EXTS
             and not any(part.startswith(".") for part in p.relative_to(root).parts)]
    return sorted(files, key=lambda p: str(p.relative_to(root)).lower())


def wallpaper_backend() -> str | None:
    for name in ("awww", "swww"):
        if have(name) and have(f"{name}-daemon"):
            return name
    if have("swaybg"):
        return "swaybg"
    return None


def max_refresh() -> int:
    mons = hyprctl_json("monitors") or []
    rates = [float(m.get("refreshRate", 60)) for m in mons if isinstance(m, dict)]
    return int(round(max(rates))) if rates else 60


def _ensure_wall_daemon(backend: str) -> bool:
    if run([backend, "query"]).returncode == 0:
        return True
    spawn([f"{backend}-daemon"])
    for _ in range(40):
        time.sleep(0.05)
        if run([backend, "query"]).returncode == 0:
            return True
    return False


def set_wallpaper(path: Path, paths: Paths | None = None, transition: str | None = None, save_state: bool = True) -> str:
    paths = paths or Paths.from_env()
    path = Path(path).expanduser()
    if not path.is_file():
        raise SettingError(f"wallpaper not found: {path}")
    s = load(paths)
    backend = wallpaper_backend()
    if backend is None:
        raise SettingError("no wallpaper tool found (install awww, swww or swaybg)")
    trans = transition or s["wallpaper"]["transition"]
    if backend in ("awww", "swww"):
        if not _ensure_wall_daemon(backend):
            raise SettingError(f"{backend}-daemon did not start")
        argv = [backend, "img", str(path), "--resize", "crop"]
        if trans == "none":
            argv += ["--transition-type", "none"]
        else:
            argv += ["--transition-type", trans, "--transition-duration", "0.9",
                     "--transition-fps", str(min(max(max_refresh(), 60), 360)),
                     "--transition-pos", "0.92,0.96", "--transition-bezier", ".16,1,.3,1"]
        r = run(argv, timeout=10)
        if r.returncode != 0:
            raise SettingError(f"{backend} failed: {r.stderr.strip()[:200]}")
    else:
        pidfile = paths.state / "swaybg.pid"
        try:
            old = int(pidfile.read_text())
            os.kill(old, signal.SIGTERM)
        except (OSError, ValueError):
            pass
        pid = spawn(["swaybg", "-m", "fill", "-i", str(path)])
        if pid:
            pidfile.parent.mkdir(parents=True, exist_ok=True)
            pidfile.write_text(str(pid))
    if save_state:
        s["wallpaper"]["current"] = str(path)
        save(s, paths)
    return backend


def step_wallpaper(direction: str, paths: Paths | None = None) -> Path | None:
    paths = paths or Paths.from_env()
    s = load(paths)
    walls = list_wallpapers(s, paths)
    if not walls:
        return None
    cur = s["wallpaper"]["current"]
    idx = next((i for i, w in enumerate(walls) if str(w) == cur), -1)
    if direction == "random":
        choices = [w for w in walls if str(w) != cur] or walls
        nxt = random.choice(choices)
    elif direction == "prev":
        nxt = walls[(idx - 1) % len(walls)] if idx >= 0 else walls[-1]
    else:
        nxt = walls[(idx + 1) % len(walls)] if idx >= 0 else walls[0]
    set_wallpaper(nxt, paths)
    return nxt


# ─────────────────────────────────────────────────────────── night light ──
def nl_running() -> bool:
    return running("hyprsunset")


def nl_sync(s: dict) -> None:
    """Make the hyprsunset process match settings (start/stop/retune)."""
    if not in_hyprland() or not have("hyprsunset"):
        return
    nl = s["night_light"]
    paths = Paths.from_env()
    tfile = paths.state / "night.temp"
    want = str(nl["temperature"])
    if nl["enabled"]:
        try:
            current = tfile.read_text().strip()
        except OSError:
            current = ""
        if nl_running() and current == want:
            return
        pkill("hyprsunset")
        time.sleep(0.1)
        spawn(["hyprsunset", "-t", want])
        tfile.parent.mkdir(parents=True, exist_ok=True)
        tfile.write_text(want)
    elif nl_running():
        pkill("hyprsunset")
        tfile.unlink(missing_ok=True)


def night(action: str, paths: Paths | None = None) -> bool:
    paths = paths or Paths.from_env()
    s = load(paths)
    if action == "toggle":
        enabled = not s["night_light"]["enabled"]
    else:
        enabled = action == "on"
    if enabled and not have("hyprsunset"):
        notify("Night light unavailable", "Install hyprsunset to use the night light.")
        return False
    s["night_light"]["enabled"] = enabled
    save(s, paths)
    nl_sync(s)
    pkill("waybar", "RTMIN+9")
    notify("Night light " + ("on" if enabled else "off"),
           f"{s['night_light']['temperature']} K" if enabled else "", osd_tag="night", timeout_ms=1500)
    return enabled


# ──────────────────────────────────────────────────────────── focus mode ──
def _focus_file(paths: Paths) -> Path:
    return paths.state / "focus.json"


def focus_state(paths: Paths | None = None) -> dict | None:
    paths = paths or Paths.from_env()
    try:
        st = json.loads(_focus_file(paths).read_text())
        return st if isinstance(st, dict) and "until" in st else None
    except (OSError, json.JSONDecodeError):
        return None


def _set_dnd(on: bool) -> None:
    if have("makoctl"):
        run(["makoctl", "mode", "-a" if on else "-r", "do-not-disturb"])


def focus_start(paths: Paths | None = None, minutes: int | None = None) -> dict:
    paths = paths or Paths.from_env()
    s = load(paths)
    mins = int(minutes or s["focus"]["minutes"])
    now = time.time()
    st = {"started": now, "until": now + mins * 60, "minutes": mins,
          "dnd": s["focus"]["dnd"], "hide_bar": s["focus"]["hide_bar"]}
    atomic_write(_focus_file(paths), json.dumps(st))
    if st["dnd"]:
        _set_dnd(True)
    if st["hide_bar"]:
        pkill("waybar", "USR1")
    return st


def focus_stop(paths: Paths | None = None, completed: bool = False) -> bool:
    """Idempotent and race-safe across several waybar instances: whoever wins the
    rename performs the teardown; everyone else is a no-op."""
    paths = paths or Paths.from_env()
    f = _focus_file(paths)
    claim = f.with_name(f".focus-claim-{os.getpid()}")
    try:
        os.rename(f, claim)
    except FileNotFoundError:
        return False
    try:
        st = json.loads(claim.read_text())
    except (OSError, json.JSONDecodeError):
        st = {}
    claim.unlink(missing_ok=True)
    if st.get("dnd"):
        _set_dnd(False)
    if st.get("hide_bar"):
        pkill("waybar", "USR1")
    if completed:
        notify("Focus session complete", f"{st.get('minutes', '?')} minutes. Take a short break.",
               urgency="normal", icon="alarm-symbolic")
    return True


def focus_extend(minutes: int, paths: Paths | None = None) -> dict | None:
    paths = paths or Paths.from_env()
    st = focus_state(paths)
    if not st:
        return None
    st["until"] += minutes * 60
    st["minutes"] = st.get("minutes", 0) + minutes
    atomic_write(_focus_file(paths), json.dumps(st))
    return st


def fmt_remaining(seconds: float) -> str:
    seconds = max(0, int(math.ceil(seconds)))
    h, rem = divmod(seconds, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


# ─────────────────────────────────────────────────────────── bar modules ──
def pango_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def truncate(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: max(1, width - 1)].rstrip() + "\u2026"


def music_line(status: str, player: str, artist: str, title: str, album: str, width: int) -> dict:
    status = status.strip()
    if status not in ("Playing", "Paused") or not (title.strip() or artist.strip()):
        return {"text": "", "class": "stopped", "tooltip": ""}
    icon = "\U000f040a" if status == "Playing" else "\U000f03e4"
    label = f"{artist} \u2014 {title}" if artist.strip() and title.strip() else (title or artist)
    tip_lines = [f"<b>{pango_escape(title.strip() or '?')}</b>"]
    if artist.strip():
        tip_lines.append(pango_escape(artist.strip()))
    if album.strip():
        tip_lines.append(f"<i>{pango_escape(album.strip())}</i>")
    tip_lines.append(f"<small>{pango_escape(player)} · click: play/pause · right: next · middle: previous</small>")
    return {"text": f"{icon}  {pango_escape(truncate(label, width))}", "class": status.lower(),
            "alt": status.lower(), "tooltip": "\n".join(tip_lines)}


def gpu_line(csv_line: str) -> dict | None:
    parts = [p.strip() for p in csv_line.split(",")]
    if len(parts) < 4:
        return None
    try:
        util = int(float(parts[0]))
        temp = int(float(parts[1]))
        mem_used = float(parts[2])
        mem_total = float(parts[3])
    except ValueError:
        return None
    power = parts[4] if len(parts) > 4 else ""
    name = parts[5] if len(parts) > 5 else "GPU"
    cls = "critical" if temp >= 83 else "warning" if temp >= 75 else "normal"
    tip = f"{pango_escape(name)}\nLoad {util}% · {temp}°C\nVRAM {mem_used / 1024:.1f} / {mem_total / 1024:.1f} GiB"
    if power and power.replace(".", "", 1).isdigit():
        tip += f"\nPower {float(power):.0f} W"
    return {"text": f"\U000f08ae {util}% {temp}°", "class": cls, "tooltip": tip, "percentage": util}


def emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def stream_music(paths: Paths | None = None) -> None:
    s = load(paths)
    width = s["bar"]["music_width"]
    if not have("playerctl"):
        emit({"text": "", "class": "stopped"})
        while True:
            time.sleep(3600)
    fmt = "{{status}}\t{{playerName}}\t{{artist}}\t{{title}}\t{{album}}"
    last = None
    while True:
        p = subprocess.Popen(["playerctl", "--follow", "metadata", "--format", fmt],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        assert p.stdout is not None
        for line in p.stdout:
            fields = (line.rstrip("\n").split("\t") + [""] * 5)[:5]
            out = music_line(*fields, width=width)
            if out != last:
                emit(out)
                last = out
        p.wait()
        if last is None or last.get("text"):
            last = {"text": "", "class": "stopped", "tooltip": ""}
            emit(last)
        time.sleep(2)


def stream_focus(paths: Paths | None = None) -> None:
    paths = paths or Paths.from_env()
    last = None
    while True:
        st = focus_state(paths)
        if st:
            remaining = st["until"] - time.time()
            if remaining <= 0:
                focus_stop(paths, completed=True)
                out = {"text": "", "class": "idle", "tooltip": ""}
            else:
                total = max(1, st.get("minutes", 1) * 60)
                pct = int(100 * (1 - remaining / total))
                out = {"text": f"\U000f13ab {fmt_remaining(remaining)}", "class": "active", "percentage": pct,
                       "tooltip": "Focus session · click to end · right-click +10 min"}
        else:
            out = {"text": "", "class": "idle", "tooltip": ""}
        if out != last:
            emit(out)
            last = out
        time.sleep(1)


def stream_gpu() -> None:
    if not have("nvidia-smi"):
        emit({"text": ""})
        while True:
            time.sleep(3600)
    q = "utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,name"
    while True:
        p = subprocess.Popen(["nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader,nounits", "-l", "3"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        assert p.stdout is not None
        for line in p.stdout:
            out = gpu_line(line)
            if out:
                emit(out)
        p.wait()
        time.sleep(5)


def night_status(paths: Paths | None = None) -> dict:
    s = load(paths)
    on = s["night_light"]["enabled"]
    return {"text": "\U000f0594", "class": "on" if on else "off", "alt": "on" if on else "off",
            "tooltip": (f"Night light on · {s['night_light']['temperature']} K" if on else "Night light off")
            + " · click to toggle (Super+N)"}


# ──────────────────────────────────────────────────────────────── menus ──
MODS = [(64, "SUPER"), (4, "CTRL"), (8, "ALT"), (1, "SHIFT")]


def describe_binds(binds: list[dict]) -> list[str]:
    rows: list[tuple[str, str]] = []
    seen = set()
    for b in binds:
        if not b.get("has_description") or not b.get("description"):
            continue
        mods = [name for bit, name in MODS if int(b.get("modmask", 0)) & bit]
        key = str(b.get("key", ""))
        key = {"mouse:272": "LMB drag", "mouse:273": "RMB drag", "mouse_down": "Scroll ↓",
               "mouse_up": "Scroll ↑", "Return": "Enter", "slash": "/", "period": ".",
               "comma": ",", "Print": "PrtSc"}.get(key, key)
        combo = " + ".join(mods + [key])
        item = (combo, str(b["description"]))
        if item not in seen:
            seen.add(item)
            rows.append(item)
    width = max((len(c) for c, _ in rows), default=0)
    return [f"{c.ljust(width)}   {d}" for c, d in rows]


def fuzzel_pick(options: list[str], prompt: str, width: int = 44, lines: int | None = None) -> str | None:
    if not options or not have("fuzzel"):
        return None
    argv = ["fuzzel", "--dmenu", "--prompt", prompt, "--width", str(width),
            "--lines", str(lines or min(len(options), 12))]
    r = run(argv, timeout=600, input="\n".join(options) + "\n")
    choice = r.stdout.strip("\n")
    return choice if r.returncode == 0 and choice else None


POWER_ACTIONS = [
    ("\U000f033e  Lock", "lock"), ("\U000f04b2  Suspend", "suspend"),
    ("\U000f0343  Log out", "logout"), ("\U000f0709  Reboot", "reboot"),
    ("\U000f0425  Shut down", "poweroff"),
]


def power_action(action: str, paths: Paths | None = None) -> None:
    paths = paths or Paths.from_env()
    if action == "lock":
        lock()
    elif action == "suspend":
        run(["systemctl", "suspend"])
    elif action == "logout":
        run(["hyprctl", "dispatch", "hl.dsp.exit()"])
    elif action == "reboot":
        run(["systemctl", "reboot"])
    elif action == "poweroff":
        run(["systemctl", "poweroff"])


def lock() -> None:
    if not running("swaylock") and have("swaylock"):
        spawn(["swaylock", "-f", "-c", "151b24"])


# ─────────────────────────────────────────────────────────────── session ──
POLKIT_AGENTS = [
    "/usr/libexec/hyprpolkitagent", "/usr/lib/hyprpolkitagent/hyprpolkitagent", "/usr/lib/hyprpolkitagent",
    "/usr/libexec/polkit-gnome-authentication-agent-1", "/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1",
    "/usr/libexec/polkit-kde-authentication-agent-1", "/usr/lib/polkit-kde-authentication-agent-1",
]


def session_start(paths: Paths | None = None) -> list[str]:
    paths = paths or Paths.from_env()
    started: list[str] = []
    if not paths.settings.exists():
        apply(dict(DEFAULTS), paths, live=False)
    s = load(paths)
    write_targets(s, paths)

    if have("dbus-update-activation-environment"):
        run(["dbus-update-activation-environment", "--systemd", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP",
             "HYPRLAND_INSTANCE_SIGNATURE", "XDG_SESSION_TYPE", "PATH"])
    # Stale focus session from a previous login: drop it silently.
    _focus_file(paths).unlink(missing_ok=True)

    for name, argv in [("waybar", ["waybar"]), ("mako", ["mako"]), ("hypridle", ["hypridle"])]:
        if have(argv[0]) and not running(name):
            spawn(argv)
            started.append(name)
    if have("playerctld") and not running("playerctld"):
        spawn(["playerctld", "daemon"])
        started.append("playerctld")
    for agent in POLKIT_AGENTS:
        if os.access(agent, os.X_OK) and Path(agent).is_file():
            if not running(Path(agent).name[:15]):
                spawn([agent])
                started.append(Path(agent).name)
            break
    if have("wl-paste") and have("cliphist") and not running("wl-paste"):
        spawn(["wl-paste", "--type", "text", "--watch", "cliphist", "store"])
        spawn(["wl-paste", "--type", "image", "--watch", "cliphist", "store"])
        started.append("cliphist")
    # Wallpaper: last one, else the first available.
    try:
        cur = s["wallpaper"]["current"]
        if cur and Path(cur).is_file():
            set_wallpaper(Path(cur), paths, transition="none")
        else:
            walls = list_wallpapers(s, paths)
            if walls:
                set_wallpaper(walls[0], paths, transition="none")
        started.append("wallpaper")
    except SettingError:
        pass
    nl_sync(s)
    # hyprland.start runs once per session. Keep network work off the startup path.
    checker = paths.share / "lib/nvsync.py"
    if in_hyprland() and checker.is_file() and not (paths.share / "github/login-check.disabled").exists():
        spawn([sys.executable, "-B", str(checker), "--login-check"])
    return started


def reload_desktop(paths: Paths | None = None) -> None:
    paths = paths or Paths.from_env()
    s = load(paths)
    write_targets(s, paths)
    _reload_hypr()
    pkill("waybar")
    time.sleep(0.3)
    spawn(["waybar"])
    _reload_mako()
    notify("Desktop reloaded", osd_tag="reload", timeout_ms=1200)


# ──────────────────────────────────────────────────────────────── doctor ──
# ───────────────────────────────────────────────────────────── bluetooth ──
# Driven through BlueZ's `bluetoothctl`. Output formats verified against the
# BlueZ source (client/main.c, client/print.c): "\tKey: value", booleans as
# yes/no, "Device <MAC> <name>" rows, "Battery Percentage: 0x46 (70)".
MAC_RE = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x01\x02\r]")


def check_mac(mac: str) -> str:
    if not isinstance(mac, str) or not MAC_RE.fullmatch(mac):
        raise SettingError(f"invalid Bluetooth address {mac!r}")
    return mac.upper()


def _btctl(*args: str, timeout: float = 10) -> str:
    return _ANSI_RE.sub("", run(["bluetoothctl", *args], timeout=timeout).stdout)


def parse_bt_props(text: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for line in _ANSI_RE.sub("", text).splitlines():
        m = re.match(r"^\s+([A-Za-z][A-Za-z0-9 .]*?):\s?(.*)$", line)
        if m and m.group(1) not in props:
            props[m.group(1)] = m.group(2).strip()
    return props


def parse_bt_devices(text: str) -> list[tuple[str, str]]:
    out = []
    for line in _ANSI_RE.sub("", text).splitlines():
        m = re.search(r"Device (" + MAC_RE.pattern + r")(?: (.*))?$", line)
        if m and m.group(1).upper() not in {x[0] for x in out}:
            out.append((m.group(1).upper(), (m.group(2) or "").strip()))
    return out


def _battery(val: str | None) -> int | None:
    m = re.search(r"\((\d+)\)", val or "")
    return int(m.group(1)) if m else None


def bt_status() -> dict:
    """{'available': bool, 'powered', 'discovering', 'blocked', 'name', 'reason'}"""
    if not have("bluetoothctl"):
        return {"available": False, "reason": "bluetoothctl is not installed (package: bluez / bluez-utils)"}
    out = _btctl("show")
    if "Controller" not in out:
        reason = "No Bluetooth adapter found"
        if "Failed to connect" in out or "not available" in out.lower():
            reason = "Bluetooth service is not running (sudo systemctl enable --now bluetooth)"
        return {"available": False, "reason": reason}
    p = parse_bt_props(out)
    return {"available": True, "powered": p.get("Powered") == "yes", "discovering": p.get("Discovering") == "yes",
            "blocked": p.get("PowerState", "").endswith("blocked"), "name": p.get("Alias") or p.get("Name") or "Bluetooth",
            "reason": ""}


def bt_devices() -> list[dict]:
    devs = []
    for mac, name in parse_bt_devices(_btctl("devices")):
        p = parse_bt_props(_btctl("info", mac))
        devs.append({
            "mac": mac, "name": p.get("Alias") or p.get("Name") or name or mac, "icon": p.get("Icon", ""),
            "paired": p.get("Paired") == "yes" or p.get("Bonded") == "yes", "trusted": p.get("Trusted") == "yes",
            "connected": p.get("Connected") == "yes", "battery": _battery(p.get("Battery Percentage")),
        })
    devs.sort(key=lambda d: (not d["connected"], not d["paired"], d["name"].lower()))
    return devs


def bt_power(on: bool) -> bool:
    out = _btctl("power", "on" if on else "off")
    if on and "Blocked" in out and have("rfkill"):
        run(["rfkill", "unblock", "bluetooth"])  # soft block; /dev/rfkill is session-accessible via logind
        time.sleep(0.6)
        out = _btctl("power", "on")
    return "succeeded" in out


def bt_scan(seconds: int = 8) -> list[dict]:
    seconds = max(2, min(int(seconds), 30))
    _btctl("--timeout", str(seconds), "scan", "on", timeout=seconds + 5)
    return bt_devices()


def bt_connect(mac: str) -> tuple[bool, str]:
    out = _btctl("connect", check_mac(mac), timeout=25)
    if "Connection successful" in out:
        return True, "Connected"
    return False, _bt_error(out, "Could not connect")


def bt_disconnect(mac: str) -> tuple[bool, str]:
    out = _btctl("disconnect", check_mac(mac), timeout=15)
    # "Disconnection successful" (current BlueZ) / "Successful disconnected" (older releases)
    if "Disconnection successful" in out or "Successful disconnected" in out:
        return True, "Disconnected"
    return False, _bt_error(out, "Could not disconnect")


def bt_forget(mac: str) -> bool:
    out = _btctl("remove", check_mac(mac), timeout=15)
    return "Device has been removed" in out


def _bt_error(out: str, default: str) -> str:
    if "not available" in out:
        return "Device not found. Put it in pairing mode and scan again."
    m = re.search(r"Failed to \w+: (org\.bluez\.Error\.\w+)", out)
    hints = {
        "org.bluez.Error.AuthenticationFailed": "Pairing was rejected. The device may need a PIN; use Advanced.",
        "org.bluez.Error.AuthenticationRejected": "Pairing was rejected. The device may need a PIN; use Advanced.",
        "org.bluez.Error.ConnectionAttemptFailed": "The device didn't answer. Is it on and in range?",
        "org.bluez.Error.InProgress": "Already in progress. Try again in a moment.",
        "org.bluez.Error.NotReady": "Bluetooth is off.",
    }
    return hints.get(m.group(1), m.group(1)) if m else default


def bt_pair(mac: str, timeout: float = 40) -> tuple[bool, str]:
    """Pair → trust → connect in ONE interactive bluetoothctl session.
    Non-interactive bluetoothctl never registers a pairing agent
    (client/main.c skips agent_register when NON_INTERACTIVE is set), so a
    plain `bluetoothctl pair` fails on devices that need one. Here we register
    a NoInputNoOutput agent first, which covers headphones, speakers, mice and
    controllers. Devices that need a typed PIN must use the Advanced path."""
    import select
    mac = check_mac(mac)
    try:
        proc = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
    except OSError as e:
        return False, str(e)
    assert proc.stdin and proc.stdout
    buf = ""
    deadline = time.time() + timeout

    def send(line: str) -> None:
        proc.stdin.write((line + "\n").encode())
        proc.stdin.flush()

    def wait_for(ok: tuple[str, ...], fail: tuple[str, ...], start: int, limit: float) -> str | None:
        nonlocal buf
        end = min(deadline, time.time() + limit)
        while time.time() < end:
            seg = buf[start:]
            if any(x in seg for x in ok):
                return "ok"
            if any(x in seg for x in fail):
                return "fail"
            r, _, _ = select.select([proc.stdout], [], [], 0.2)
            if r:
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                buf += _ANSI_RE.sub("", chunk.decode(errors="replace"))
        return None

    try:
        mark = len(buf)
        send("agent NoInputNoOutput")
        wait_for(("Agent registered", "already registered"), ("Failed to register",), mark, 5)
        mark = len(buf)
        send("default-agent")
        wait_for(("Default agent request successful",), ("Failed",), mark, 5)
        steps = [
            ("pair", ("Pairing successful", "Error.AlreadyExists"), ("Failed to pair", "not available")),
            ("trust", ("trust succeeded",), ("Failed to set", "not available")),
            ("connect", ("Connection successful",), ("Failed to connect", "not available")),
        ]
        for cmd, ok, fail in steps:
            mark = len(buf)
            send(f"{cmd} {mac}")
            res = wait_for(ok, fail, mark, 30 if cmd == "pair" else 20)
            if res != "ok":
                if cmd == "connect" and res == "fail":
                    return True, "Paired. Connect failed; try Connect again."
                return False, _bt_error(buf[mark:], "Timed out while pairing" if res is None else f"{cmd} failed")
        return True, "Paired and connected"
    finally:
        try:
            send("quit")
            proc.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            proc.kill()


REQUIRED = ["Hyprland", "hyprctl", "waybar", "kitty", "fuzzel", "mako", "swaylock", "hypridle", "nmcli", "nm-connection-editor",
            "playerctl", "wpctl", "grim", "slurp", "wl-copy", "notify-send"]
OPTIONAL = {"hyprsunset": "night light", "cliphist": "clipboard history", "brightnessctl": "laptop brightness keys",
            "nvidia-smi": "GPU stats in bar", "pavucontrol": "audio mixer", "bluetoothctl": "Bluetooth"}


def doctor(paths: Paths | None = None) -> list[tuple[str, str, str]]:
    """Returns (status, item, detail) rows. status: ok | warn | fail."""
    paths = paths or Paths.from_env()
    rows: list[tuple[str, str, str]] = []
    v = hypr_version()
    if v is None:
        rows.append(("warn", "Hyprland version", "could not detect"))
    elif v < MIN_HYPRLAND:
        rows.append(("fail", "Hyprland version", f"{'.'.join(map(str, v))} < 0.55 (Lua config needs 0.55+)"))
    else:
        rows.append(("ok", "Hyprland version", ".".join(map(str, v))))
    for cmd in REQUIRED:
        rows.append(("ok" if have(cmd) else "fail", cmd, "found" if have(cmd) else "missing"))
    for cmd, why in OPTIONAL.items():
        rows.append(("ok" if have(cmd) else "warn", cmd, ("found" if have(cmd) else f"missing — {why}")))
    if have("bluetoothctl"):
        st = bt_status()
        rows.append(("ok" if st["available"] else "warn", "bluetooth",
                     (f"{st['name']} · {'on' if st['powered'] else 'off'}" if st["available"] else st["reason"])))
    wb = wallpaper_backend()
    if wb is None:
        rows.append(("fail", "wallpaper tool", "need awww, swww or swaybg"))
    elif wb == "swaybg":
        rows.append(("warn", "wallpaper tool", "swaybg (no transitions) — install awww or swww for animated changes"))
    else:
        rows.append(("ok", "wallpaper tool", wb))
    if have("fc-list"):
        fonts = run(["fc-list", ":", "family"]).stdout
        for fam in ("JetBrainsMono Nerd Font", "Symbols Nerd Font"):
            ok = fam.lower() in fonts.lower()
            rows.append(("ok" if ok else "warn", f"font: {fam}", "installed" if ok else "missing (icons may show as boxes)"))
    if in_hyprland():
        r = run(["hyprctl", "configerrors"])
        errs = [ln for ln in r.stdout.splitlines() if ln.strip()]
        if r.returncode == 0 and (not errs or errs == ["no errors"] or all("no errors" in e for e in errs)):
            rows.append(("ok", "config errors", "none"))
        else:
            rows.append(("fail", "config errors", " | ".join(errs)[:400] or r.stderr.strip()))
    for m in list_monitors():
        w, h, hz = m["current"]
        best = m["best_refresh"]
        ok = hz >= best - 0.5
        rows.append(("ok" if ok else "warn", f"refresh: {m['name']}",
                     f"{w}x{h} @ {round(hz)} Hz" + ("" if ok else f" — {round(best)} Hz available "
                                                     f"(Settings › Display, or: nvctl monitor set {m['name']} best)")))
    s = load(paths)
    walls = list_wallpapers(s, paths)
    rows.append(("ok" if walls else "warn", "wallpapers", f"{len(walls)} in {s['wallpaper']['dir']}"))
    return rows


def list_backups(paths: Paths | None = None) -> list[Path]:
    paths = paths or Paths.from_env()
    if not paths.backups.is_dir():
        return []
    return sorted((p for p in paths.backups.iterdir() if p.is_dir() and (p / "MANIFEST").exists()), reverse=True)
