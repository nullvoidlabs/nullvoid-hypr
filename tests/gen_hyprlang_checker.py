#!/usr/bin/env python3
"""Generate a C++ config checker for hyprlock or hypridle from their real
source: the exact addConfigValue/addSpecialCategory/addSpecialConfigValue
registration block is copied verbatim, then compiled against hyprlang.
Custom value types (layout, gradient) are registered as strings, so key names,
categories and syntax are validated; their value grammar is not.
Usage: gen_hyprlang_checker.py ConfigManager.cpp OUT.cpp"""
import re
import sys

src = open(sys.argv[1]).read()
init = src[src.index("void CConfigManager::init()"):]
init = init[: init.index("m_config.commence()")]
keep = []
for line in init.splitlines():
    s = line.strip()
    if s.startswith(("#define", "m_config.addConfigValue", "m_config.addSpecialCategory",
                     "m_config.addSpecialConfigValue", "SHADOWABLE(", "CLICKABLE(")) or (keep and keep[-1].rstrip().endswith("\\")):
        keep.append(line)
body = "\n".join(keep)
body = re.sub(r"#define SHADOWABLE", "#undef SHADOWABLE\n#define SHADOWABLE", body, count=1)
body = re.sub(r"#define CLICKABLE", "#undef CLICKABLE\n#define CLICKABLE", body, count=1)

cpp = r'''
#include <hyprlang.hpp>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <filesystem>
#define GRADIENTCONFIG(x) Hyprlang::STRING{x}
#define LAYOUTCONFIG(x) Hyprlang::STRING{x}
static Hyprlang::CConfig* g_cfg = nullptr;
static Hyprlang::CParseResult handleSource(const char*, const char* value) {
    std::string p = value;
    if (p.starts_with("~/")) p = std::string(getenv("HOME")) + p.substr(1);
    Hyprlang::CParseResult r;
    if (!std::filesystem::exists(p)) { r.setError(("source: missing " + p).c_str()); return r; }
    return g_cfg->parseFile(p.c_str());
}
static Hyprlang::CParseResult noop(const char*, const char*) { return {}; }
int main(int argc, char** argv) {
    Hyprlang::CConfig m_config(argv[1], Hyprlang::SConfigOptions{.throwAllErrors = false, .allowMissingConfig = false});
    g_cfg = &m_config;
''' + body + r'''
    m_config.registerHandler(&handleSource, "source", {.allowFlags = false});
    m_config.registerHandler(&noop, "bezier", {.allowFlags = false});
    m_config.registerHandler(&noop, "animation", {.allowFlags = false});
    m_config.commence();
    auto r = m_config.parse();
    if (r.error) { printf("ERROR %s\n", r.getError()); return 1; }
    printf("ok %s\n", argv[1]);
    return 0;
}
'''
open(sys.argv[2], "w").write(cpp)
print(f"{sys.argv[2]}: {body.count('m_config.add') + body.count('SHADOWABLE(') + body.count('CLICKABLE(')} registrations")
