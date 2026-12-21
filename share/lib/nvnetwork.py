"""NullVoid network preferences. GTK stays on the main thread.
NetworkManager snapshots run only while this page is in use.
"""
import subprocess
import threading
import time
import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk, GLib
import nvcore as nv


def clean(value):
    return "".join(c if c.isprintable() else "�" for c in str(value))


def snapshot():
    gi.require_version("NM", "1.0")
    from gi.repository import NM
    context = GLib.MainContext.new()
    context.push_thread_default()
    try:
        client = NM.Client.new(None)
        if not client.get_nm_running():
            raise RuntimeError("NetworkManager is not running.")
        return describe(client, NM)
    finally:
        context.pop_thread_default()


def describe(client, NM):
    primary = client.get_primary_connection()
    result = dict(enabled=client.networking_get_enabled(),
                  wifi=client.wireless_get_enabled(), hardware=client.wireless_hardware_get_enabled(),
                  primary=primary.get_id() if primary else "",
                  connectivity=client.get_connectivity().value_nick,
                  links=[], radios=[], nearby=[], profiles=[])
    devices = client.get_devices()
    ports = {p.get_iface(): d.get_iface() for d in devices for p in d.get_ports() or []}
    active = {c.get_uuid() for c in client.get_active_connections()}
    result["vpns"] = [(c.get_id(),c.get_uuid()) for c in client.get_active_connections() if c.get_vpn()]
    for d in devices:
        name = d.get_iface()
        kind = d.get_device_type().value_nick
        if kind not in ("bridge", "ethernet", "wifi", "wireguard", "tun", "vlan", "bond"):
            continue
        ac = d.get_active_connection()
        up = d.get_state() == NM.DeviceState.ACTIVATED
        info = []
        for cfg in (d.get_ip4_config(), d.get_ip6_config()):
            if cfg is None:
                continue
            info += [("Address", f"{a.get_address()}/{a.get_prefix()}") for a in cfg.get_addresses()]
            if cfg.get_gateway():
                info.append(("Gateway", cfg.get_gateway()))
            info += [("DNS", ip) for ip in cfg.get_nameservers() or []]
        if kind == "ethernet" and d.get_speed():
            info.append(("Link speed", f"{d.get_speed()} Mb/s"))
        if name in ports:
            info.append(("Bridge or controller", ports[name]))
        if kind == "wifi":
            result["radios"].append(name)
            ap = d.get_active_access_point()
            if ap:
                info.append(("Signal", f"{ap.get_strength()}%"))
            if result["wifi"] and result["hardware"]:
                seen = set()
                for a in sorted(d.get_access_points(), key=lambda x: -x.get_strength()):
                    b = a.get_ssid()
                    if not b or not a.get_bssid():
                        continue
                    raw = bytes(b.get_data())
                    secured = bool(a.get_flags() or a.get_wpa_flags() or a.get_rsn_flags())
                    key = (raw, secured)
                    if key in seen or (ap and ap.get_ssid() and raw == bytes(ap.get_ssid().get_data())):
                        continue
                    seen.add(key)
                    result["nearby"].append((NM.utils_ssid_to_utf8(raw), a.get_strength(),
                                             secured, a.get_bssid(), name))
        if kind == "wifi" and not up and not result["wifi"]:
            continue
        result["links"].append(dict(name=name, kind=kind, up=up, details=info,
            primary=bool(ac and primary and ac.get_uuid() == primary.get_uuid()),
            profile=ac.get_id() if ac else "", state=d.get_state().value_nick,
            uuid=ac.get_uuid() if ac and name not in ports else None))
    result["links"].sort(key=lambda l: (not l["primary"], not l["up"], l["name"]))
    for c in client.get_connections():
        s = c.get_setting_connection()
        if not s or s.get_controller() or c.get_uuid() in active:
            continue
        kind = c.get_connection_type()
        if kind in ("802-11-wireless", "802-3-ethernet", "bridge", "vpn", "wireguard", "bond", "vlan"):
            result["profiles"].append((c.get_id(), kind, c.get_uuid()))
    result["profiles"].sort(key=lambda row: row[0].casefold())
    return result


def change(args):
    p = subprocess.run(["nmcli", "--wait", "25", *args], timeout=30, stdin=subprocess.DEVNULL,
                       text=True, capture_output=True)
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or "NetworkManager could not complete this action.")
    if args[:2] == ["device", "wifi"] or args[0] == "radio":
        time.sleep(2)


class Network(Adw.PreferencesPage):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.busy = False
        self.last = None
        self.groups = []
        top = window.group("Network")
        self.add(top)
        self.refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh status")
        self.refresh_btn.add_css_class("flat")
        self.refresh_btn.connect("clicked", lambda *_: self.refresh(force=True))
        top.set_header_suffix(self.refresh_btn)
        self.status = self.row("Checking NetworkManager…")
        self.icon = Gtk.Image.new_from_icon_name("network-wired-symbolic")
        self.status.add_prefix(self.icon)
        self.spin = Gtk.Spinner()
        self.status.add_suffix(self.spin)
        top.add(self.status)
        self.add_button(self.status, "Profiles…", lambda: self.editor())
        self.timer = None
        self.connect("map", self.enter)
        self.connect("unmap", self.leave)

    def enter(self, *_):
        self.refresh(force=True)
        if self.timer is None:
            self.timer = GLib.timeout_add_seconds(12, self.poll)

    def poll(self):
        self.refresh()
        return True

    def leave(self, *_):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    @staticmethod
    def row(title, sub=""):
        r = Adw.ActionRow(use_markup=False, title=clean(title), subtitle=clean(sub))
        return r

    @staticmethod
    def add_button(row, label, action):
        b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: action())
        row.add_suffix(b)

    def group(self, title):
        g = self.win.group(title)
        self.groups.append(g)
        self.add(g)
        return g

    def editor(self, uuid=None):
        if not nv.spawn(["nm-connection-editor"] + (["--edit=" + uuid] if uuid else [])):
            self.win.toast("Install nm-connection-editor to edit profiles.")

    def refresh(self, args=None, force=False):
        if self.busy:
            if args:
                self.win.toast("Please retry when the current request finishes.")
            return
        self.busy = True
        self.refresh_btn.set_sensitive(False)
        if force or args:
            self.spin.start()
        if args:
            for g in self.groups:
                g.set_sensitive(False)

        def worker():
            error = ""
            try:
                if args:
                    change(args)
            except Exception as e:
                error = str(e)
            try:
                data = snapshot()
            except Exception as e:
                data = None
                error = error or str(e)
            GLib.idle_add(self.finish, data, error, bool(args))
        threading.Thread(target=worker, daemon=True).start()

    def finish(self, data, error, action):
        self.spin.stop()
        self.busy = False
        self.refresh_btn.set_sensitive(True)
        for g in self.groups:
            g.set_sensitive(True)
        if action:
            self.win.toast(error or "Network request completed")
        if data is None:
            self.status.set_title("NetworkManager unavailable")
            self.status.set_subtitle(clean(error))
            self.icon.set_from_icon_name("network-offline-symbolic")
        if self.last == data:
            return False
        self.last = data
        for g in self.groups:
            self.remove(g)
        self.groups.clear()
        if data is not None:
            self.populate(data)
        return False

    def confirm(self, title, label, args):
        self.win._confirm(title, "This may interrupt active connections.", label,
                          lambda: self.refresh(args))

    def ask(self, args):
        # NetworkManager prompts in a terminal. No password goes into argv, logs or Settings.
        if not nv.spawn(["kitty", "--class", "nv-float-term", "--hold", "-e", "nmcli",
                         "--ask", "--wait", "90", *args]):
            self.win.toast("Could not launch kitty. Use Profiles to edit the connection.")

    def populate(self, d):
        state = {"full": "Internet connected", "limited": "Limited connectivity",
                 "portal": "Sign-in required", "none": "Offline"}.get(d["connectivity"], "Connectivity unknown")
        self.status.set_title(state if d["enabled"] else "Networking disabled")
        self.status.set_subtitle(clean(d["primary"] or "No primary connection"))
        main = next((l for l in d["links"] if l["primary"]), None)
        icon = "network-wireless-symbolic" if main and main["kind"] == "wifi" else "network-wired-symbolic"
        self.icon.set_from_icon_name(icon if main else "network-offline-symbolic")
        if not d["enabled"]:
            g = self.group("NetworkManager")
            g.add(self.win.button_row("Networking is off", "Saved profiles may reconnect.", "Enable",
                                      lambda: self.refresh(["networking", "on"])))
            return
        if d["links"]:
            g = self.group("Interfaces")
            for link in d["links"]:
                self.link(g, link)
        if d["vpns"]:
            g = self.group("Active VPNs")
            for name, uid in d["vpns"]:
                row = self.row(name)
                self.add_button(row, "Edit", lambda u=uid: self.editor(u))
                self.add_button(row, "Disconnect", lambda u=uid: self.confirm("Disconnect this VPN?", "Disconnect",
                                                                               ["connection","down","uuid",u]))
                g.add(row)
        if d["radios"]:
            g = self.group("Wi-Fi")
            on = d["wifi"] and d["hardware"]
            r = self.row("Wi-Fi " + ("on" if on else "off"), ", ".join(d["radios"]))
            if not d["hardware"]:
                r.set_subtitle("Blocked by a hardware radio switch")
            elif on:
                self.add_button(r, "Scan", lambda: self.refresh(["device", "wifi", "rescan"]))
                self.add_button(r, "Turn off", lambda: self.confirm("Turn off Wi-Fi?", "Turn off", ["radio","wifi","off"]))
            else:
                self.add_button(r, "Turn on", lambda: self.refresh(["radio","wifi","on"]))
            g.add(r)
            if on:
                self.nearby(d["nearby"])
        if d["profiles"]:
            g = self.group("Saved connections")
            exp = Adw.ExpanderRow(title="Available profiles", subtitle="Edit IP, DNS and VPN settings or activate a profile")
            for name, kind, uuid in d["profiles"]:
                row = self.row(name, {"802-11-wireless": "Wi-Fi", "802-3-ethernet": "Ethernet"}.get(kind, kind))
                self.add_button(row, "Edit", lambda u=uuid: self.editor(u))
                self.add_button(row, "Connect", lambda u=uuid: self.ask(["connection","up","uuid",u]))
                exp.add_row(row)
            g.add(exp)

    def nearby(self, aps):
        g = self.group("Nearby networks")
        g.set_description("Connect opens a terminal for NetworkManager’s password prompt.")
        if not aps:
            g.add(self.row("No networks found", "Try Scan or add a hidden network in Profiles."))
        for ssid, strength, secure, bssid, iface in aps:
            row = self.row(ssid, f"{strength}%  ·  {'Secured' if secure else 'Open'}  ·  {iface}")
            self.add_button(row, "Connect", lambda b=bssid,i=iface:
                            self.ask(["device", "wifi", "connect", b, "ifname", i]))
            g.add(row)

    def link(self, g, link):
        title = {"ethernet":"Ethernet", "bridge":"Bridge", "wifi":"Wi-Fi"}.get(link["kind"],link["kind"])
        address = next((v for k,v in link["details"] if k=="Address"), "")
        state = "Connected" if link["up"] else link["state"].replace("-", " ").capitalize()
        sub = "  ·  ".join(filter(None, (state, address, "Primary" if link["primary"] else "")))
        exp = Adw.ExpanderRow(use_markup=False, title=f"{title}  ·  {clean(link['name'])}", subtitle=sub)
        g.add(exp)
        for key, value in link["details"]:
            r = self.row(key, value)
            if key in ("Address", "Gateway", "DNS"):
                self.add_button(r, "Copy", lambda v=value: self.copy(v.split("/")[0]))
            exp.add_row(r)
        if link["uuid"]:
            uid = link["uuid"]
            r = self.row(link["profile"], "Active profile")
            self.add_button(r, "Edit", lambda: self.editor(uid))
            if link["up"] and link["kind"] not in ("bridge","bond","tun"):
                self.add_button(r, "Disconnect", lambda: self.confirm("Disconnect this profile?", "Disconnect",
                                                                      ["connection","down","uuid",uid]))
            exp.add_row(r)
        elif not link["details"]:
            exp.add_row(self.row("No active profile", "Choose a saved connection or open Profiles."))

    def copy(self, value):
        self.get_clipboard().set(value)
        self.win.toast("Copied to clipboard")
