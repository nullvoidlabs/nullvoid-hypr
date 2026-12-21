-- Environment for the session and everything it launches.
local NV = require("nullvoid/lib")

-- Make ~/.local/bin reachable for binds, waybar and child apps.
-- Guarded so repeated reloads don't keep prepending.
local path = os.getenv("PATH") or "/usr/local/bin:/usr/bin:/bin"
if not (":" .. path .. ":"):find(":" .. NV.bin .. ":", 1, true) then
    hl.env("PATH", NV.bin .. ":" .. path)
end

hl.env("XCURSOR_SIZE", "24")
hl.env("HYPRCURSOR_SIZE", "24")

-- Native Wayland for toolkits that need a nudge.
hl.env("QT_QPA_PLATFORM", "wayland;xcb")
hl.env("QT_WAYLAND_DISABLE_WINDOWDECORATION", "1")
hl.env("QT_AUTO_SCREEN_SCALE_FACTOR", "1")
hl.env("GDK_BACKEND", "wayland,x11,*")
hl.env("CLUTTER_BACKEND", "wayland")
hl.env("ELECTRON_OZONE_PLATFORM_HINT", "auto")
hl.env("MOZ_ENABLE_WAYLAND", "1")

-- NVIDIA (proprietary driver). Detected at load time, so the same config
-- works on the 4080 desktop and on Intel/AMD laptops.
-- Ref: https://wiki.hypr.land/configuring/extra/nvidia/
if NV.is_nvidia() then
    hl.env("LIBVA_DRIVER_NAME", "nvidia")          -- VA-API via nvidia-vaapi-driver
    hl.env("__GLX_VENDOR_LIBRARY_NAME", "nvidia")
    hl.env("NVD_BACKEND", "direct")                 -- nvidia-vaapi-driver backend
end
