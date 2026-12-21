-- BEGIN NullVoid quick tools
local nvpanel = os.getenv("HOME") .. "/.local/bin/nv-panel"
hl.bind("SUPER + A", hl.dsp.exec_cmd(nvpanel), { description = "Control center" })
hl.bind("SUPER + SHIFT + N", hl.dsp.exec_cmd(nvpanel .. " capture"), { description = "Quick capture to Obsidian" })
hl.bind("SUPER + SHIFT + D", hl.dsp.exec_cmd(nvpanel .. " daily"), { description = "Append to today's Obsidian note" })
hl.window_rule({ name = "nv-controls", match = { class = [[^io\.nullvoid\.Controls$]] }, float = true, center = true, size = "506 565" })
hl.window_rule({ name = "nv-capture", match = { class = [[^io\.nullvoid\.QuickCapture$]] }, float = true, center = true, size = "680 484" })
hl.bind("SUPER + CTRL + N", hl.dsp.exec_cmd(nvpanel .. " history"), { description = "Notification history" })
hl.window_rule({ name = "nv-history", match = { class = [[^io\.nullvoid\.History$]] }, float = true, center = true, size = "510 540" })
-- END NullVoid quick tools
