-- Look & feel. Values marked (S) come from NullVoid Settings (generated.lua).
local NV = require("nullvoid/lib")
local S  = NV.settings

local accent  = S.accent
local accent2 = S.accent2

hl.config({
    general = {
        gaps_in     = S.gaps.inner,                                   -- (S)
        gaps_out    = S.gaps.outer,                                   -- (S)
        border_size = S.border_size,                                  -- (S)
        col = {
            active_border   = { colors = { NV.rgba(accent, "ee"), NV.rgba(accent2, "ee") }, angle = 45 },
            inactive_border = NV.rgba("2a3341", "cc"),
        },
        resize_on_border = true,
        allow_tearing    = false,
        layout           = "dwindle",
        snap = { enabled = true },
    },

    decoration = {
        rounding         = S.rounding,                                -- (S)
        rounding_power   = 2.4,          -- slightly squircle: reads "engineered", not bubbly
        active_opacity   = S.opacity.active,                          -- (S)
        inactive_opacity = S.opacity.inactive,                        -- (S)
        fullscreen_opacity = S.opacity.fullscreen,                    -- (S)
        dim_inactive     = S.dim_inactive,                            -- (S)
        dim_strength     = 0.08,

        shadow = {
            enabled      = S.shadow,                                  -- (S)
            range        = 18,
            render_power = 3,
            color        = NV.rgba("05070a", "aa"),
        },

        blur = {
            enabled           = S.blur.enabled,                       -- (S)
            size              = S.blur.size,                          -- (S)
            passes            = S.blur.passes,                        -- (S)
            new_optimizations = true,
            xray              = false,
            noise             = 0.012,   -- breaks up banding on dark gradients
            contrast          = 1.0,
            brightness        = 0.9,
            vibrancy          = 0.18,
            popups            = false,  -- GTK4 menus carry a transparent shadow margin; blurring it draws a dark box around every right-click menu
        },

        -- Thin accent halo on the focused window only. Off by default (S).
        glow = {
            enabled      = S.glow,
            range        = 10,
            render_power = 3,
            color        = NV.rgba(accent, "40"),
            color_inactive = NV.rgba(accent, "00"),
        },
    },

    dwindle = {
        preserve_split = true,
        smart_split    = false,
    },

    input = {
        kb_layout    = S.input.kb_layout,                             -- (S)
        repeat_rate  = S.input.repeat_rate,                           -- (S)
        repeat_delay = S.input.repeat_delay,                          -- (S)
        follow_mouse = 1,
        sensitivity  = S.input.sensitivity,                           -- (S)
        accel_profile = "flat",
        touchpad = {
            natural_scroll       = true,
            disable_while_typing = true,
            tap_to_click         = true,
        },
    },

    misc = {
        disable_hyprland_logo    = true,
        disable_splash_rendering = true,
        force_default_wallpaper  = 0,
        background_color         = NV.rgba("0e1218", "ff"),
        vrr                      = S.monitor.vrr,                     -- (S) 0 off · 1 on · 2 fullscreen only
        focus_on_activate        = true,
        animate_manual_resizes   = true,
        animate_mouse_windowdragging = false, -- dragging tracks the cursor 1:1
        middle_click_paste       = false,
        enable_anr_dialog        = true,
        initial_workspace_tracking = 1,
    },

    binds = {
        allow_workspace_cycles = true,
        scroll_event_delay     = 150,
    },

    cursor = {
        hide_on_key_press = true,     -- cursor gets out of the way while you type
        inactive_timeout  = 8,
    },

    render = {
        direct_scanout = 2,           -- fullscreen games/video skip compositing (2 = auto by content type)
        cm_auto_hdr    = S.monitor.hdr_auto and 1 or 0,  -- (S) switch to HDR while an HDR game/video is fullscreen
    },

    xwayland = {
        force_zero_scaling = true,
    },

    ecosystem = {
        no_update_news  = true,
        no_donation_nag = true,
    },
})

-- Smart gaps (S): a single tiled window uses the full workspace.
if S.smart_gaps then
    hl.workspace_rule({ workspace = "w[tv1]", gaps_out = 0, gaps_in = 0 })
    hl.workspace_rule({ workspace = "f[1]",   gaps_out = 0, gaps_in = 0 })
    hl.window_rule({
        name  = "nv-solo-flat",
        match = { float = false, workspace = "w[tv1]" },
        border_size = 0,
        rounding    = 0,
    })
    hl.window_rule({
        name  = "nv-solo-flat-fs",
        match = { float = false, workspace = "f[1]" },
        border_size = 0,
        rounding    = 0,
    })
end

-- Laptop touchpads: 3-finger swipe between workspaces.
hl.gesture({ fingers = 3, direction = "horizontal", action = "workspace" })
