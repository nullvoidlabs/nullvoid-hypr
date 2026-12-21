-- Motion. Speed unit is deciseconds (2.5 = 250 ms).
-- Profiles (S): "snappy" (default) · "fluid" · "minimal" · "off"
--
-- Design notes:
--  * Expo-out curves front-load the motion: ~80% of the travel happens in the
--    first third, so windows feel instant while still easing in.
--  * Exits are shorter than entrances; closing should never make you wait.
--  * Nothing exceeds ~400 ms even on "fluid". At 240 Hz that is ~96 frames,
--    which reads as smooth rather than slow.
local NV = require("nullvoid/lib")
local profile = NV.settings.animations

if profile == "off" then
    hl.config({ animations = { enabled = false } })
    return
end

hl.config({ animations = { enabled = true, workspace_wraparound = false } })

hl.curve("nvExpo",      { type = "bezier", points = { {0.16, 1.00}, {0.30, 1.00} } })
hl.curve("nvQuint",     { type = "bezier", points = { {0.22, 1.00}, {0.36, 1.00} } })
hl.curve("nvAccel",     { type = "bezier", points = { {0.55, 0.00}, {1.00, 0.45} } })
hl.curve("nvOvershoot", { type = "bezier", points = { {0.05, 0.90}, {0.10, 1.05} } })
hl.curve("nvLinear",    { type = "bezier", points = { {0.00, 0.00}, {1.00, 1.00} } })

local function anim(leaf, speed, curve, style)
    local spec = { leaf = leaf, enabled = true, speed = speed, bezier = curve }
    if style then spec.style = style end
    hl.animation(spec)
end

local function off(leaf)
    hl.animation({ leaf = leaf, enabled = false, speed = 1, bezier = "nvLinear" })
end

if profile == "fluid" then
    anim("global",          8.0, "nvQuint")
    anim("border",          4.0, "nvQuint")
    anim("windows",         3.8, "nvOvershoot")
    anim("windowsIn",       3.6, "nvOvershoot", "popin 88%")
    anim("windowsOut",      2.4, "nvQuint",     "popin 92%")
    anim("windowsMove",     3.6, "nvOvershoot")
    anim("fade",            3.0, "nvQuint")
    anim("fadeIn",          2.8, "nvQuint")
    anim("fadeOut",         2.0, "nvQuint")
    anim("layersIn",        3.0, "nvExpo",      "popin 94%")
    anim("layersOut",       2.0, "nvQuint",     "fade")
    anim("fadeLayersIn",    2.6, "nvQuint")
    anim("fadeLayersOut",   1.8, "nvQuint")
    anim("workspaces",      4.0, "nvExpo",      "slidefade 15%")
    anim("specialWorkspace",3.6, "nvExpo",      "slidefadevert 20%")
    anim("zoomFactor",      4.0, "nvQuint")
elseif profile == "minimal" then
    -- Opacity only: no movement, nothing to track with your eyes.
    anim("global",          5.0, "nvQuint")
    off("windows")
    off("border")
    anim("fade",            1.6, "nvQuint")
    anim("fadeIn",          1.4, "nvQuint")
    anim("fadeOut",         1.0, "nvQuint")
    anim("layers",          1.4, "nvQuint",     "fade")
    anim("workspaces",      1.6, "nvQuint",     "fade")
    anim("specialWorkspace",1.6, "nvQuint",     "fade")
    anim("zoomFactor",      2.0, "nvQuint")
else -- "snappy"
    anim("global",          6.0, "nvQuint")
    anim("border",          3.0, "nvQuint")
    anim("windows",         2.8, "nvExpo")
    anim("windowsIn",       2.6, "nvExpo",      "popin 92%")
    anim("windowsOut",      1.6, "nvQuint",     "popin 95%")
    anim("windowsMove",     2.6, "nvExpo")
    anim("fade",            2.0, "nvQuint")
    anim("fadeIn",          1.8, "nvQuint")
    anim("fadeOut",         1.3, "nvQuint")
    anim("layersIn",        2.2, "nvExpo",      "popin 96%")
    anim("layersOut",       1.3, "nvQuint",     "fade")
    anim("fadeLayersIn",    1.8, "nvQuint")
    anim("fadeLayersOut",   1.2, "nvQuint")
    anim("workspaces",      2.6, "nvExpo",      "slidefade 12%")
    anim("specialWorkspace",2.4, "nvExpo",      "slidefadevert 15%")
    anim("zoomFactor",      3.0, "nvQuint")
end
