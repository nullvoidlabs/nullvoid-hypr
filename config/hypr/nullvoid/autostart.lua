-- Session services. All startup logic lives in `nvctl session-start` (Python,
-- unit-tested): it picks whichever bar/wallpaper/polkit/idle tools are
-- installed and restores your last wallpaper, night light and focus state.
local NV = require("nullvoid/lib")

hl.on("hyprland.start", function()
    hl.exec_cmd(NV.ctl("session-start"))
end)
