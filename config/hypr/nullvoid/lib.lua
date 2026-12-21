-- NullVoid helper library. Pure Lua; no Hyprland side effects.
local M = {}

M.home  = os.getenv("HOME") or ""
M.bin   = M.home .. "/.local/bin"
M.nvctl = M.bin .. "/nvctl"

-- Fallback settings. MUST match DEFAULTS in nvcore.py (checked by tests).
-- The real values come from generated.lua, written by `nvctl apply`.
M.defaults = {
    accent      = "5cd0e6",
    accent2     = "6fdcb0",
    opacity     = { active = 1.0, inactive = 0.94, fullscreen = 1.0 },
    blur        = { enabled = true, size = 6, passes = 3 },
    shadow      = true,
    glow        = false,
    dim_inactive = false,
    smart_gaps  = false,
    gaps        = { inner = 5, outer = 12 },
    rounding    = 12,
    border_size = 2,
    animations  = "snappy",
    monitor     = { mode = "highrr", scale = "auto", vrr = 2, hdr_auto = true },
    input       = { kb_layout = "us", repeat_rate = 40, repeat_delay = 280, sensitivity = 0.0 },
}

local function deep_merge(base, over)
    local out = {}
    for k, v in pairs(base) do out[k] = v end
    if type(over) ~= "table" then return out end
    for k, v in pairs(over) do
        if type(v) == "table" and type(out[k]) == "table" then
            out[k] = deep_merge(out[k], v)
        else
            out[k] = v
        end
    end
    return out
end
M.deep_merge = deep_merge

-- generated.lua returns a plain data table. A missing or broken file falls
-- back to defaults instead of taking the whole session down.
do
    local ok, gen = pcall(require, "nullvoid/generated")
    if not ok or type(gen) ~= "table" then gen = {} end
    M.settings = deep_merge(M.defaults, gen)
end

-- Version helpers ---------------------------------------------------------
local function parse_version(s)
    local a, b, c = tostring(s or ""):match("(%d+)%.(%d+)%.?(%d*)")
    return { tonumber(a) or 0, tonumber(b) or 0, tonumber(c) or 0 }
end
M.parse_version = parse_version

M.version = parse_version(hl and hl.version and hl.version() or "0.0.0")

function M.ver_ge(s)
    local want = parse_version(s)
    for i = 1, 3 do
        if M.version[i] ~= want[i] then return M.version[i] > want[i] end
    end
    return true
end

-- Environment probes (cheap: file checks only, no subprocesses) -----------
local function file_exists(p)
    local f = io.open(p, "r")
    if f then f:close() return true end
    return false
end
M.file_exists = file_exists

function M.which(cmd)
    for dir in (os.getenv("PATH") or ""):gmatch("[^:]+") do
        if file_exists(dir .. "/" .. cmd) then return dir .. "/" .. cmd end
    end
    for _, dir in ipairs({ M.bin, "/usr/local/bin", "/usr/bin", "/bin" }) do
        if file_exists(dir .. "/" .. cmd) then return dir .. "/" .. cmd end
    end
    return nil
end

function M.is_nvidia()
    return os.getenv("NULLVOID_FORCE_NVIDIA") == "1" or file_exists("/proc/driver/nvidia/version")
end

-- Color helpers: "5cd0e6" + alpha byte → "rgba(5cd0e6ee)"
function M.rgba(hex, alpha)
    hex = tostring(hex):gsub("^#", "")
    return string.format("rgba(%s%s)", hex, alpha or "ff")
end

-- Shell-quote one argument for hl.dsp.exec_cmd strings.
function M.q(s)
    return "'" .. tostring(s):gsub("'", "'\\''") .. "'"
end

-- Build "nvctl <args>" with an absolute path (PATH may not include ~/.local/bin).
function M.ctl(args)
    return M.q(M.nvctl) .. " " .. args
end

return M
