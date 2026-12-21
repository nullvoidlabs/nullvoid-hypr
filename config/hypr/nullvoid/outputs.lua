-- Monitors pinned in NullVoid Settings › Display (or `nvctl monitor set`).
-- Loaded after user.lua on purpose: Hyprland uses the LAST rule naming a
-- monitor, so a resolution/refresh picked in the app always wins over older
-- lines. Clear a pin with the app's "Use automatic" button or
-- `nvctl monitor reset NAME`.
local NV = require("nullvoid/lib")

for _, o in ipairs(NV.settings.outputs or {}) do
    local spec = {
        output    = o.output,
        mode      = o.mode,
        position  = o.position,
        scale     = o.scale,
        transform = o.transform,
    }
    if o.hdr then
        -- HDR: wide-gamut HDR10 pipeline at 10 bits per channel.
        -- sdr_max_luminance = how bright SDR white (desktop, terminal, browser)
        -- is in nits. Hyprland defaults to 80, which looks far darker than SDR
        -- mode; 203 nits is the BT.2408 reference white.
        spec.cm                = "hdr"
        spec.bitdepth          = 10
        spec.sdr_max_luminance = o.sdr_white or 203
    end
    hl.monitor(spec)
end
