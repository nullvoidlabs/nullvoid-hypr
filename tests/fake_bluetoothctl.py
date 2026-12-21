#!/usr/bin/env python3
"""Stand-in for BlueZ's bluetoothctl, for tests. Strings and behaviour mirror
the BlueZ source (client/main.c, client/print.c, client/agent.c):
  - "\tKey: value" properties, booleans yes/no, "Battery Percentage: 0x46 (70)"
  - non-interactive mode never registers an agent; devices with needs_agent
    fail to pair unless an agent was registered in an interactive session
  - interactive prompt wrapped in readline \x01/\x02 + ANSI colour codes
State lives in $FAKE_BT_STATE (JSON). Also acts as `rfkill` when argv[0] ends with rfkill."""
import json
import os
import sys
import time

STATE = os.environ["FAKE_BT_STATE"]
PROMPT = "\x01\x1b[0;94m\x02[bluetooth]\x01\x1b[0m\x02# "


def load():
    with open(STATE) as f:
        return json.load(f)


def save(st):
    with open(STATE, "w") as f:
        json.dump(st, f)


def out(text):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def known(st):
    return {m: d for m, d in st["devices"].items() if d.get("paired") or d.get("discovered")}


def run(cmd, args, st, agent):
    if not st["powered"] and cmd in ("scan", "pair", "connect"):
        out(f"Failed to {'start discovery' if cmd == 'scan' else cmd}: org.bluez.Error.NotReady")
        return
    if cmd == "show":
        out("Controller 02:00:00:00:00:01 (public)")
        out("\tName: test-desktop\n\tAlias: test-desktop")
        out(f"\tPowered: {'yes' if st['powered'] else 'no'}")
        out(f"\tPowerState: {'off-blocked' if st['blocked'] else ('on' if st['powered'] else 'off')}")
        out("\tDiscovering: no")
    elif cmd == "devices":
        for mac, d in known(st).items():
            out(f"Device {mac} {d['name']}")
    elif cmd == "info":
        d = known(st).get(args[0].upper())
        if not d:
            out(f"Device {args[0]} not available")
            return
        out(f"Device {args[0].upper()} (public)")
        out(f"\tName: {d['name']}\n\tAlias: {d['name']}\n\tClass: 0x00240404\n\tIcon: {d.get('icon', '')}")
        for k in ("paired", "bonded", "trusted", "blocked", "connected"):
            v = d.get(k, d.get("paired") if k == "bonded" else False)
            out(f"\t{k.capitalize()}: {'yes' if v else 'no'}")
        if d.get("battery") is not None and d.get("connected"):
            out(f"\tBattery Percentage: 0x{d['battery']:02x} ({d['battery']})")
    elif cmd == "power":
        if args[0] == "on" and st["blocked"]:
            out("Failed to set power on: org.bluez.Error.Blocked")
            return
        st["powered"] = args[0] == "on"
        out(f"Changing power {args[0]} succeeded")
    elif cmd == "scan":
        out("Discovery started")
        out("[\x1b[0;93mCHG\x1b[0m] Controller 02:00:00:00:00:01 Discovering: yes")
        for mac, d in st["devices"].items():
            if d.get("in_range") and not d.get("paired"):
                d["discovered"] = True
                out(f"[\x1b[0;92mNEW\x1b[0m] Device {mac} {d['name']}")
    elif cmd in ("pair", "trust", "connect", "disconnect", "remove"):
        mac = args[0].upper()
        d = known(st).get(mac)
        if not d:
            out(f"Device {args[0]} not available")
            return
        if cmd == "pair":
            out(f"Attempting to pair with {mac}")
            time.sleep(0.2)
            if d.get("paired"):
                out("Failed to pair: org.bluez.Error.AlreadyExists")
            elif d.get("needs_agent") and not agent:
                out("Failed to pair: org.bluez.Error.AuthenticationFailed")
            else:
                d["paired"] = True
                out(f"[CHG] Device {mac} Paired: yes")
                out("Pairing successful")
        elif cmd == "trust":
            d["trusted"] = True
            out(f"[CHG] Device {mac} Trusted: yes")
            out(f"Changing {mac} trust succeeded")
        elif cmd == "connect":
            out(f"Attempting to connect to {mac}")
            if not d.get("paired") or not d.get("in_range", True):
                out("Failed to connect: org.bluez.Error.Failed br-connection-profile-unavailable")
            else:
                d["connected"] = True
                out(f"[CHG] Device {mac} Connected: yes")
                out("Connection successful")
        elif cmd == "disconnect":
            out(f"Attempting to disconnect from {mac}")
            d["connected"] = False
            out(f"[CHG] Device {mac} Connected: no")
            out("Disconnection successful")
        elif cmd == "remove":
            st["devices"].pop(mac)
            out(f"[DEL] Device {mac} {d['name']}")
            out("Device has been removed")
    else:
        out(f"Invalid command in menu main: {cmd}")


def main():
    argv = sys.argv[1:]
    if os.path.basename(sys.argv[0]) == "rfkill":
        if argv[:2] == ["unblock", "bluetooth"]:
            st = load()
            st["blocked"] = False
            save(st)
        return
    if argv[:1] == ["--timeout"]:
        argv = argv[2:]
    st = load()
    if argv:
        run(argv[0], argv[1:], st, agent=False)   # NON_INTERACTIVE: no agent
        save(st)
        return
    agent = False
    sys.stdout.write("Agent registered\n" + PROMPT)
    sys.stdout.flush()
    for line in sys.stdin:
        parts = line.split()
        if not parts:
            continue
        if parts[0] in ("quit", "exit"):
            break
        st = load()
        if parts[0] == "agent":
            agent = True
            out("Agent is already registered" if False else "Agent registered")
        elif parts[0] == "default-agent":
            out("Default agent request successful")
        else:
            run(parts[0], parts[1:], st, agent)
        save(st)
        sys.stdout.write(PROMPT)
        sys.stdout.flush()


if __name__ == "__main__":
    main()
