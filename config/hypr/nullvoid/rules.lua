-- Window & layer rules.
local function float_center(name, match, size)
    local r = { name = name, match = match, float = true, center = true }
    if size then r.size = size end
    hl.window_rule(r)
end

-- Ignore apps that maximize themselves on launch; tiling decides.
hl.window_rule({ name = "nv-suppress-maximize", match = { class = ".*" }, suppress_event = "maximize" })

-- XWayland drag ghost windows.
hl.window_rule({
    name  = "nv-xwayland-drag-fix",
    match = { class = "^$", title = "^$", xwayland = true, float = true, fullscreen = false, pin = false },
    no_focus = true,
})

-- Small utility windows float, centered.
float_center("nv-settings",   { class = [[^(io\.nullvoid\.Settings)$]] }, "960 700")
float_center("nv-float-term", { class = [[^(nv-float-term)$]] },         "1100 680")
float_center("nv-audio",      { class = [[^(org\.pulseaudio\.pavucontrol|com\.saivert\.pwvucontrol)$]] }, "900 600")
float_center("nv-network",    { class = [[^(nm-connection-editor|\.?blueman-manager.*|org\.gnome\.Calculator)$]] })
float_center("nv-portal",     { class = [[^(xdg-desktop-portal-gtk|xdg-desktop-portal-gnome|org\.freedesktop\.impl\.portal\..*)$]] }, "1000 680")
float_center("nv-dialogs",    { title = "^(Open File|Save File|Save As|Open Folder|Choose Files?|File Upload.*)$" })
float_center("nv-polkit",     { class = [[^(hyprpolkitagent|polkit-gnome-authentication-agent-1|org\.kde\.polkit-kde-authentication-agent-1)$]] })

-- Picture-in-picture: float, pinned, bottom-right corner, always opaque.
hl.window_rule({
    name  = "nv-pip",
    match = { title = [[^(Picture-in-[Pp]icture)$]] },
    float = true, pin = true, keep_aspect_ratio = true,
    size  = "640 360",
    move  = "monitor_w-660 monitor_h-380",
    opaque = true,
})

-- Video & games are never translucent, and don't let the screen idle while fullscreen.
hl.window_rule({
    name  = "nv-media-opaque",
    match = { class = [[^(mpv|vlc|org\.videolan\.VLC|steam_app_.*|gamescope|com\.obsproject\.Studio)$]] },
    opaque = true,
})
hl.window_rule({ name = "nv-idle-fullscreen", match = { class = ".*" }, idle_inhibit = "fullscreen" })

-- Layers: blur behind the bar, launcher and notifications.
local function blur_layer(name, ns)
    hl.layer_rule({ name = name, match = { namespace = ns }, blur = true, ignore_alpha = 0.25 })
end
blur_layer("nv-blur-waybar",   "^(waybar)$")
blur_layer("nv-blur-launcher", "^(launcher)$")
blur_layer("nv-blur-notify",   "^(notifications)$")
blur_layer("nv-blur-logout",   "^(logout_dialog)$")
