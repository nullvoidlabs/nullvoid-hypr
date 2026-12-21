-- Outputs. Default: every monitor at its highest refresh rate, placed automatically.
-- Pin specific monitors in user.lua, e.g.
--   hl.monitor({ output = "DP-1", mode = "3440x1440@240", position = "0x0", scale = 1 })
local NV = require("nullvoid/lib")
local S  = NV.settings

hl.monitor({
    output   = "",
    mode     = S.monitor.mode,   -- "highrr" | "highres" | "preferred"
    position = "auto",
    scale    = S.monitor.scale,
})
