-- Runs a Hyprland Lua config against a mock `hl` built from one Hyprland
-- version's source registries (see build_registry.py). Prints one error per
-- line; exit code 1 if any. Usage: lua hl_harness.lua CONFIG_DIR REGISTRY.lua VERSION
local cfgdir, regfile, VERSION = arg[1], arg[2], arg[3]
local R = dofile(regfile)
local errors = {}
-- Hyprland's Lua manager names options with ':' -> '.' and '-' -> '_'
-- (CConfigManager::luaConfigValueName). Mirror that exactly.
do
    local normalized = {}
    for k, v in pairs(R.options) do normalized[(k:gsub("%-", "_"))] = v end
    R.options = normalized
end

local function where()
    for lvl = 3, 30 do
        local info = debug.getinfo(lvl, "Sl")
        if not info then break end
        if info.source:sub(1, 1) == "@" and info.source:find(cfgdir, 1, true) then
            return info.short_src:gsub("^.*/hypr/", "") .. ":" .. info.currentline .. ": "
        end
    end
    return ""
end
local function err(msg) errors[#errors + 1] = where() .. msg end

local function set(list) local s = {} for _, v in ipairs(list) do s[v] = true end return s end
local API, WEFF, LEFF, MATCH = set(R.api), set(R.window_effects), set(R.layer_effects), set(R.match_props)
local LEAVES, BINDOPTS, EVENTS = set(R.animation_leaves), set(R.bind_options), set(R.events)
-- `mouse` is used by the official example config of every Lua release (0.55+);
-- 0.55 infers mouse binds from the key and ignores the flag.
BINDOPTS.mouse = true

-- Option prefixes (for walking nested hl.config tables).
local PREFIX = {}
for key in pairs(R.options) do
    local acc = ""
    for i = 1, #key do
        local c = key:sub(i, i)
        if c == ":" or c == "." then PREFIX[acc] = true end
        acc = acc .. c
    end
end

local function is_int(v) return math.type(v) == "integer" end

local function check_option(key, v)
    local o = R.options[key]
    local t = o.type
    local ok = true
    if t == "Bool" then ok = type(v) == "boolean"
    elseif t == "Int" then ok = is_int(v) or type(v) == "boolean"
    elseif t == "Float" then ok = type(v) == "number" or type(v) == "boolean"
    elseif t == "String" then ok = type(v) == "string"
    elseif t == "Color" then ok = type(v) == "string" or is_int(v)
    elseif t == "Gradient" then
        ok = type(v) == "string" or is_int(v)
        if type(v) == "table" then
            ok = type(v.colors) == "table" and #v.colors >= 1
            for k in pairs(v) do if k ~= "colors" and k ~= "angle" then ok = false end end
        end
    elseif t == "CssGap" then
        ok = is_int(v) or type(v) == "table"
    end
    if not ok then
        err(string.format("option %s: expected %s, got %s (%s)", key, t, type(v), tostring(v)))
        return
    end
    if type(v) == "number" then
        if o.min and v < o.min then err(string.format("option %s: %s below min %s", key, v, o.min)) end
        if o.max and v > o.max then err(string.format("option %s: %s above max %s", key, v, o.max)) end
    end
end

local function walk(tbl, prefix)
    for k, v in pairs(tbl) do
        local found = false
        for _, sep in ipairs({ ":", "." }) do
            local cand = prefix == "" and k or (prefix .. sep .. k)
            if R.options[cand] then
                check_option(cand, v); found = true; break
            elseif type(v) == "table" and PREFIX[cand] then
                walk(v, cand); found = true; break
            end
        end
        if not found then err("unknown option: " .. (prefix == "" and k or prefix .. ":" .. k)) end
    end
end

-- ── dispatchers ──────────────────────────────────────────────────────────
local DIRS = set({ "left", "right", "up", "down", "l", "r", "u", "d" })
local ARGS = {
    ["focus"] = set({ "direction", "monitor", "workspace", "window", "urgent_or_last", "last", "on_current_monitor" }),
    ["window.move"] = set({ "direction", "group_aware", "x", "y", "relative", "window", "workspace", "follow", "monitor",
                            "into_group", "into_or_create_group", "out_of_group" }),
    ["window.resize"] = set({ "x", "y", "relative", "window", "keep_aspect_ratio" }),
    ["window.fullscreen"] = set({ "mode", "action", "layout_aware", "window" }),
    ["window.float"] = set({ "action", "window" }),
    ["window.set_prop"] = set({ "prop", "value", "window" }),
    ["window.cycle_next"] = set({ "next", "tiled", "floating", "window" }),
    ["dpms"] = set({ "action", "monitor" }),
}
local function make_dsp(ns, name)
    return function(a, b)
        local full = ns == "" and name or (ns .. "." .. name)
        local allowed = ARGS[full]
        if type(a) == "table" and allowed then
            for k, v in pairs(a) do
                if not allowed[k] then err("hl.dsp." .. full .. ": unknown argument '" .. tostring(k) .. "'") end
                if k == "direction" and not DIRS[v] then err("hl.dsp." .. full .. ": bad direction " .. tostring(v)) end
                if k == "action" and not set({ "toggle", "on", "off", "enable", "disable", "set", "unset" })[v] then
                    err("hl.dsp." .. full .. ": bad action " .. tostring(v))
                end
                if k == "mode" and full == "window.fullscreen" and not set({ "fullscreen", "maximized", "0", "1" })[v] then
                    err("hl.dsp.window.fullscreen: bad mode " .. tostring(v))
                end
            end
            if full == "window.set_prop" and (type(a.prop) ~= "string" or type(a.value) ~= "string") then
                err("hl.dsp.window.set_prop: prop and value must be strings")
            end
            if full == "window.resize" and (a.x ~= nil) ~= (a.y ~= nil) then err("hl.dsp.window.resize: x and y go together") end
        end
        if full == "exec_cmd" and type(a) ~= "string" then err("hl.dsp.exec_cmd: command must be a string") end
        if full == "layout" and type(a) ~= "string" then err("hl.dsp.layout: message must be a string") end
        if full == "workspace.toggle_special" and a ~= nil and type(a) ~= "string" then err("toggle_special: name must be a string") end
        return { __dispatcher = full }
    end
end
local dsp = {}
for ns, names in pairs(R.dispatchers) do
    local target = dsp
    if ns ~= "" then dsp[ns] = dsp[ns] or {}; target = dsp[ns] end
    for _, n in ipairs(names) do target[n] = make_dsp(ns, n) end
end
local function strict(tbl, label)
    return setmetatable(tbl, { __index = function(_, k)
        err("unknown " .. label .. "." .. tostring(k) .. " in Hyprland " .. VERSION)
        return function() return {} end
    end })
end
for ns, t in pairs(dsp) do if type(t) == "table" then strict(t, "hl.dsp." .. ns) end end
strict(dsp, "hl.dsp")

-- ── hl API ───────────────────────────────────────────────────────────────
local hl = {}
local curves = { default = true, linear = true }
local binds, rule_names = {}, {}
local start_handlers = {}

local MODS = set({ "SUPER", "SHIFT", "CTRL", "CONTROL", "ALT", "MOD2", "MOD3", "MOD4", "MOD5", "CAPS", "META", "WIN", "LOGO" })

function hl.config(t)
    if type(t) ~= "table" then return err("hl.config expects a table") end
    walk(t, "")
end
function hl.env(k, v)
    if type(k) ~= "string" or type(v) ~= "string" then err("hl.env expects two strings") end
end
function hl.exec_cmd(c) if type(c) ~= "string" then err("hl.exec_cmd expects a string") end end
function hl.version() return VERSION end
function hl.on(ev, fn)
    if not EVENTS[ev] then err("unknown event '" .. tostring(ev) .. "'") end
    if type(fn) ~= "function" then err("hl.on: handler must be a function") end
    if ev == "hyprland.start" then start_handlers[#start_handlers + 1] = fn end
    return { remove = function() end, is_active = function() return true end }
end
function hl.bind(keys, d, opts)
    if type(keys) ~= "string" then return err("hl.bind: keys must be a string") end
    local parts = {}
    for p in keys:gmatch("[^+]+") do parts[#parts + 1] = p:match("^%s*(.-)%s*$") end
    local key = table.remove(parts)
    if not key or key == "" then err("hl.bind: missing key in '" .. keys .. "'") end
    for _, m in ipairs(parts) do if not MODS[m:upper()] then err("hl.bind: unknown modifier '" .. m .. "' in '" .. keys .. "'") end end
    table.sort(parts)
    local norm = table.concat(parts, "+") .. "+" .. tostring(key):lower()
    if binds[norm] then err("duplicate bind '" .. keys .. "' (also at " .. binds[norm] .. ")") end
    binds[norm] = where()
    if not (type(d) == "function" or (type(d) == "table" and d.__dispatcher)) then err("hl.bind: second argument must be a dispatcher") end
    if opts ~= nil then
        if type(opts) ~= "table" then return err("hl.bind: opts must be a table") end
        for k in pairs(opts) do if not BINDOPTS[k] then err("hl.bind: unknown option '" .. tostring(k) .. "'") end end
        if (opts.long_press or opts.release) and opts.repeating then err("hl.bind: release/long_press with repeating") end
        if opts.mouse and (opts.repeating or opts.release or opts.locked) then err("hl.bind: mouse is exclusive") end
        local desc = opts.description or opts.desc
        if desc and desc:find('["\\]') then err("hl.bind: description contains a quote/backslash (breaks hyprctl binds -j)") end
    end
    return { set_enabled = function() end, unbind = function() end }
end
function hl.curve(name, spec)
    if type(name) ~= "string" or type(spec) ~= "table" then return err("hl.curve(name, spec)") end
    if spec.type == "bezier" then
        local p = spec.points
        if type(p) ~= "table" or #p ~= 2 or #p[1] ~= 2 or #p[2] ~= 2 then err("hl.curve " .. name .. ": bezier needs points {{x,y},{x,y}}") end
    elseif spec.type ~= "spring" then
        err("hl.curve " .. name .. ": type must be bezier or spring")
    end
    curves[name] = true
end
local function style_ok(leaf, style)
    if style == nil or style == "" then return true end
    local function perc(s) return s:find("%%") == nil or tonumber(s:match("(%-?[%d.]+)%%")) ~= nil end
    if leaf:find("^window") then
        if style:find("^slide") or style == "gnome" or style == "gnomed" then return true end
        if style:find("^popin") then return perc(style) end
        return false
    elseif leaf:find("^workspaces") or leaf:find("^specialWorkspace") then
        if style == "slide" or style == "slidevert" or style == "fade" then return true end
        if style:find("^slide") then return perc(style) end
        return false
    elseif leaf:find("angle$") then
        return style == "loop" or style == "once"
    elseif leaf:find("^layers") then
        if style:find("^fade") or style:find("^slide") then return true end
        if style:find("^popin") then return perc(style) end
        return false
    end
    return false
end
function hl.animation(spec)
    if type(spec) ~= "table" then return err("hl.animation expects a table") end
    if not LEAVES[spec.leaf] then err("unknown animation leaf '" .. tostring(spec.leaf) .. "'") end
    if type(spec.enabled) ~= "boolean" then err("animation " .. tostring(spec.leaf) .. ": enabled must be boolean") end
    if spec.enabled and not (type(spec.speed) == "number" and spec.speed > 0) then err("animation " .. tostring(spec.leaf) .. ": speed > 0 required") end
    if spec.bezier and not curves[spec.bezier] then err("animation " .. tostring(spec.leaf) .. ": undefined curve '" .. spec.bezier .. "'") end
    if spec.spring and not curves[spec.spring] then err("animation " .. tostring(spec.leaf) .. ": undefined spring '" .. spec.spring .. "'") end
    if spec.style and not style_ok(spec.leaf or "", spec.style) then err("animation " .. tostring(spec.leaf) .. ": invalid style '" .. spec.style .. "'") end
end
local function check_rule(kind, spec, effects)
    if type(spec) ~= "table" then return err(kind .. " expects a table") end
    if spec.name then
        if rule_names[spec.name] then err(kind .. ": duplicate name '" .. spec.name .. "'") end
        rule_names[spec.name] = true
    end
    if type(spec.match) ~= "table" or next(spec.match) == nil then err(kind .. " '" .. tostring(spec.name) .. "': needs a non-empty match table") end
    for k, v in pairs(spec.match or {}) do
        if not MATCH[k] then err(kind .. " '" .. tostring(spec.name) .. "': unknown match prop '" .. k .. "'") end
        if type(v) == "string" and v:find("%%") then err(kind .. " '" .. tostring(spec.name) .. "': '%' in regex (Lua pattern escape?)") end
    end
    local n = 0
    for k in pairs(spec) do
        if k ~= "name" and k ~= "match" and k ~= "enabled" then
            n = n + 1
            if not effects[k] then err(kind .. " '" .. tostring(spec.name) .. "': unknown effect '" .. k .. "'") end
        end
    end
    if n == 0 then err(kind .. " '" .. tostring(spec.name) .. "': no effects") end
    return { set_enabled = function() end, is_enabled = function() return true end }
end
function hl.window_rule(spec) return check_rule("window_rule", spec, WEFF) end
function hl.layer_rule(spec) return check_rule("layer_rule", spec, LEFF) end
local WSRULE = set({ "workspace", "animation", "border_size", "decorate", "default", "default_name", "enabled", "float_gaps",
    "gaps_in", "gaps_out", "layout", "layout_opts", "monitor", "no_border", "no_rounding", "no_shadow", "on_created_empty", "persistent" })
function hl.workspace_rule(spec)
    for k in pairs(spec) do if not WSRULE[k] then err("workspace_rule: unknown field '" .. k .. "'") end end
    if type(spec.workspace) ~= "string" then err("workspace_rule: workspace must be a string") end
end
local MONF = set({ "output", "mode", "position", "scale", "transform", "mirror", "bitdepth", "vrr", "cm", "disabled", "icc",
    "max_avg_luminance", "max_luminance", "min_luminance", "reserved", "reserved_area", "sdr_eotf", "sdr_max_luminance",
    "sdr_min_luminance", "sdrbrightness", "sdrsaturation", "supports_hdr", "supports_wide_color" })
function hl.monitor(spec)
    for k in pairs(spec) do if not MONF[k] then err("hl.monitor: unknown field '" .. k .. "'") end end
    if type(spec.output) ~= "string" then err("hl.monitor: output must be a string") end
end
local GESTF = set({ "fingers", "direction", "action", "mods", "scale", "mode", "zoom_level", "workspace_name", "disable_inhibit" })
function hl.gesture(spec)
    for k in pairs(spec) do if not GESTF[k] then err("hl.gesture: unknown field '" .. k .. "'") end end
    if not is_int(spec.fingers) then err("hl.gesture: fingers must be an integer") end
end
hl.dsp = dsp

-- Only expose what this version actually has.
local real = {}
for k, v in pairs(hl) do
    if k == "dsp" or API[k] then real[k] = v
    else real[k] = function() err("hl." .. k .. " does not exist in Hyprland " .. VERSION) end end
end
_G.hl = strict(real, "hl")

-- Hyprland's require: errors are reported, execution continues.
package.path = cfgdir .. "/?.lua;" .. cfgdir .. "/?/init.lua"
local raw_require = require
_G.require = function(name)
    local ok, res = pcall(raw_require, name)
    if ok then return res end
    if tostring(res):find("module '" .. name .. "' not found", 1, true) then error(res, 2) end
    err("require('" .. name .. "'): " .. tostring(res))
    return {}
end

local ok, e = pcall(dofile, cfgdir .. "/hyprland.lua")
if not ok then err("hyprland.lua aborted: " .. tostring(e)) end
for _, fn in ipairs(start_handlers) do
    local ok2, e2 = pcall(fn)
    if not ok2 then err("hyprland.start handler: " .. tostring(e2)) end
end

local nb = 0
for _ in pairs(binds) do nb = nb + 1 end
for _, m in ipairs(errors) do print("ERROR " .. m) end
print(string.format("SUMMARY version=%s errors=%d binds=%d", VERSION, #errors, nb))
os.exit(#errors == 0 and 0 or 1)
