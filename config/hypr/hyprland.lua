-- ┌──────────────────────────────────────────────────────────────┐
-- │  NullVoid · Hyprland (Lua, 0.55+)                            │
-- │  Settings UI: SUPER+I   ·   Keybind list: SUPER+/            │
-- │  Personal tweaks go in user.lua (never overwritten).         │
-- └──────────────────────────────────────────────────────────────┘
--
-- Load order matters: later files override earlier ones.
--   nullvoid/lib        helpers + merged settings (generated.lua)
--   nullvoid/env        environment (PATH, toolkits, NVIDIA)
--   nullvoid/monitors   outputs
--   nullvoid/look       general / decoration / input / misc
--   nullvoid/animations motion profile
--   nullvoid/binds      keybinds
--   nullvoid/rules      window / layer rules
--   nullvoid/autostart  session services
--   user                your overrides
--   nullvoid/outputs    monitors you picked in Settings › Display (applied last,
--                       so a choice made in the app always takes effect)

require("nullvoid/env")
require("nullvoid/monitors")
require("nullvoid/look")
require("nullvoid/animations")
require("nullvoid/binds")
require("nullvoid/rules")
require("nullvoid/autostart")

-- Optional personal overrides. Missing file is fine.
local ok, err = pcall(require, "user")
if not ok and not tostring(err):find("module 'user' not found", 1, true) then
    error(err)
end

-- Per-monitor resolution/refresh chosen in NullVoid Settings.
require("nullvoid/outputs")
