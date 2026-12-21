-- Keybinds. Every bind carries a description: SUPER+/ shows them all,
-- generated live from `hyprctl binds`, so the cheat sheet never drifts.
local NV  = require("nullvoid/lib")
local dsp = hl.dsp
local ctl = NV.ctl

local mod = "SUPER"

local terminal = NV.which("kitty") and "kitty" or (NV.which("foot") and "foot" or "alacritty")
local launcher = "fuzzel"

local function bind(keys, action, desc, opts)
    opts = opts or {}
    opts.description = desc
    hl.bind(keys, action, opts)
end
local function run(cmd) return dsp.exec_cmd(cmd) end
local M = function(k) return mod .. " + " .. k end

-- Apps --------------------------------------------------------------------
bind(M("Return"),          run(terminal),                         "Terminal")
bind(M("T"),               run(terminal),                         "Terminal")
bind(M("SHIFT + Return"),  run(terminal .. " --class nv-float-term"), "Floating terminal")
bind(M("Space"),           run(launcher),                         "App launcher")
bind(M("E"),               run(ctl("run files")),                 "File manager")
bind(M("B"),               run(ctl("run browser")),               "Web browser")
bind(M("I"),               run(ctl("settings")),                  "NullVoid Settings")
bind(M("slash"),           run(ctl("menu binds")),                "Keybind cheat sheet")
bind(M("SHIFT + V"),       run(ctl("menu clipboard")),            "Clipboard history")

-- Windows -----------------------------------------------------------------
bind(M("Q"),               dsp.window.close(),                    "Close window")
bind(M("F"),               dsp.window.fullscreen(),               "Fullscreen")
bind(M("M"),               dsp.window.fullscreen({ mode = "maximized" }), "Maximize (keep bar)")
bind(M("V"),               dsp.window.float({ action = "toggle" }), "Toggle floating")
bind(M("C"),               dsp.window.center(),                   "Center floating window")
bind(M("P"),               dsp.window.pseudo(),                   "Pseudo-tile")
bind(M("SHIFT + P"),       dsp.window.pin(),                      "Pin (show on all workspaces)")
bind(M("J"),               dsp.layout("togglesplit"),             "Toggle split direction")
bind(M("O"),               dsp.window.set_prop({ prop = "opaque", value = "toggle" }), "Toggle window opacity override")
bind("ALT + Tab",          dsp.window.cycle_next(),               "Cycle windows")

local dirs = {
    { "left",  "left"  }, { "right", "right" }, { "up", "up" }, { "down", "down" },
    { "H",     "left"  }, { "L",     "right" }, { "K",  "up" },
}
for _, d in ipairs(dirs) do
    bind(M(d[1]),           dsp.focus({ direction = d[2] }),        "Focus " .. d[2])
    bind(M("SHIFT + " .. d[1]), dsp.window.move({ direction = d[2] }), "Move window " .. d[2])
end
-- SUPER+J is "toggle split"; SUPER+SHIFT+J still moves down for vim users.
bind(M("SHIFT + J"),       dsp.window.move({ direction = "down" }), "Move window down")

local step = 40
bind(M("CTRL + left"),  dsp.window.resize({ x = -step, y = 0, relative = true }), "Shrink width",  { repeating = true })
bind(M("CTRL + right"), dsp.window.resize({ x =  step, y = 0, relative = true }), "Grow width",    { repeating = true })
bind(M("CTRL + up"),    dsp.window.resize({ x = 0, y = -step, relative = true }), "Shrink height", { repeating = true })
bind(M("CTRL + down"),  dsp.window.resize({ x = 0, y =  step, relative = true }), "Grow height",   { repeating = true })

bind(M("mouse:272"),    dsp.window.drag(),   "Drag window",   { mouse = true })
bind(M("mouse:273"),    dsp.window.resize(), "Resize window", { mouse = true })

-- Workspaces --------------------------------------------------------------
for i = 1, 10 do
    local key = tostring(i % 10)
    bind(M(key),               dsp.focus({ workspace = i }),                       "Workspace " .. i)
    bind(M("SHIFT + " .. key), dsp.window.move({ workspace = i }),                 "Move window to workspace " .. i)
    bind(M("ALT + " .. key),   dsp.window.move({ workspace = i, follow = false }), "Send window to workspace " .. i .. " (stay)")
end
bind(M("Tab"),          dsp.focus({ workspace = "previous" }),  "Previous workspace")
bind(M("mouse_down"),   dsp.focus({ workspace = "e+1" }),       "Next workspace")
bind(M("mouse_up"),     dsp.focus({ workspace = "e-1" }),       "Previous workspace (scroll)")
bind(M("S"),            dsp.workspace.toggle_special("scratch"), "Scratchpad")
bind(M("SHIFT + S"),    dsp.window.move({ workspace = "special:scratch" }), "Move window to scratchpad")

-- NullVoid: look & comfort --------------------------------------------------
bind(M("ALT + O"),      run(ctl("opacity cycle")),       "Cycle glass level (100/95/90/85/80/75%)")
bind(M("W"),            run(ctl("menu wallpaper")),      "Pick wallpaper")
bind(M("SHIFT + W"),    run(ctl("wallpaper next")),      "Next wallpaper")
bind(M("ALT + W"),      run(ctl("wallpaper random")),    "Random wallpaper")
bind(M("N"),            run(ctl("night toggle")),        "Night light on/off")
bind(M("Z"),            run(ctl("focus toggle")),        "Focus mode (DND + timer)")
bind(M("SHIFT + B"),    run(ctl("bar toggle")),          "Show/hide bar")
bind(M("SHIFT + R"),    run(ctl("reload")),              "Reload desktop")

-- Session -----------------------------------------------------------------
bind(M("Escape"),       run(ctl("lock")),                "Lock screen")
bind(M("X"),            run(ctl("menu power")),          "Power menu")

-- Screenshots -------------------------------------------------------------
bind(M("R"),            run(ctl("record toggle")),       "OBS: choose capture / pause / resume")
bind(M("CTRL + R"),     run(ctl("record stop")),         "OBS: stop and save")
bind("Print",           run(ctl("shot region")),         "Screenshot region → clipboard + file")
bind("SHIFT + Print",   run(ctl("shot screen")),         "Screenshot monitor")
bind("ALT + Print",     run(ctl("shot window")),         "Screenshot window")

-- Media / hardware keys (work on the lock screen too) -----------------------
bind("XF86AudioRaiseVolume",  run(ctl("volume up")),        "Volume up",       { locked = true, repeating = true })
bind("XF86AudioLowerVolume",  run(ctl("volume down")),      "Volume down",     { locked = true, repeating = true })
bind("XF86AudioMute",         run(ctl("volume mute")),      "Mute",            { locked = true })
bind("XF86AudioMicMute",      run("wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle"), "Mute mic", { locked = true })
bind("XF86MonBrightnessUp",   run(ctl("brightness up")),    "Brightness up",   { locked = true, repeating = true })
bind("XF86MonBrightnessDown", run(ctl("brightness down")),  "Brightness down", { locked = true, repeating = true })
bind("XF86AudioPlay",         run("playerctl play-pause"),  "Play/pause",      { locked = true })
bind("XF86AudioPause",        run("playerctl play-pause"),  "Play/pause",      { locked = true })
bind("XF86AudioNext",         run("playerctl next"),        "Next track",      { locked = true })
bind("XF86AudioPrev",         run("playerctl previous"),    "Previous track",  { locked = true })
-- Keyboards without media keys:
bind(M("ALT + Space"),        run("playerctl play-pause"),  "Play/pause")
bind(M("ALT + period"),       run("playerctl next"),        "Next track")
bind(M("ALT + comma"),        run("playerctl previous"),    "Previous track")
