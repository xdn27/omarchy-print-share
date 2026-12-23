#!/usr/bin/python3 -I
"""Root helper: share the default printer with the current WiFi, and stop sharing it."""

import fcntl
import ipaddress
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BEGIN = "# BEGIN omarchy-print-server\n"
END = "# END omarchy-print-server\n"
BLOCK = re.compile(re.escape(BEGIN) + ".*?" + re.escape(END), re.DOTALL)
CONF = "etc/cups/cupsd.conf"
STATE = "var/lib/omarchy-print-server/state.json"
AUTOSTART = "var/lib/omarchy-print-server/autostart.json"
# In /run, so it is gone after a boot: whether this boot's autostart is settled.
STARTED = "run/omarchy-print-server.started"
LIBRARY = "usr/local/lib/omarchy-print-server"
RULE = "etc/polkit-1/rules.d/49-omarchy-print-server.rules"
HOOK = "etc/NetworkManager/dispatcher.d/90-omarchy-print-server"


class HelperError(Exception):
    """A failure whose message is the line the widget reads."""


class CommandError(Exception):
    """A command that exited with an error."""


def run_command(args):
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"}
    try:
        done = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CommandError(f"{args[0]}: {error}") from error
    if done.returncode != 0:
        lines = (done.stderr or done.stdout).strip().splitlines()
        raise CommandError(f"{args[0]}: {lines[-1] if lines else done.returncode}")
    return done.stdout


def render_config(text, share):
    # The block goes first, so removing it gives back the original exactly.
    text = BLOCK.sub("", text)
    if share is None:
        return text
    lines = [f"Listen {share['address']}:631\n"]
    for path in (f"/printers/{share['printer']}", "/jobs", "/icons"):
        lines.append(f"<Location {path}>\n  Order allow,deny\n  Allow localhost\n"
                     f"  Allow {share['subnet']}\n</Location>\n")
    return BEGIN + "".join(lines) + END + text


def firewall_rule(share):
    return ["allow", "in", "on", share["interface"], "from", share["subnet"],
            "to", "any", "port", "631", "proto", "tcp"]


def current_wifi(run):
    for line in run(["nmcli", "-t", "-f", "UUID,TYPE,DEVICE", "connection", "show", "--active"]).splitlines():
        uuid, kind, interface = (line.split(":", 2) + ["", ""])[:3]
        if kind != "802-11-wireless" or not interface:
            continue
        for link in json.loads(run(["ip", "-j", "-4", "addr", "show", "dev", interface]) or "[]"):
            for entry in link.get("addr_info", []):
                if entry.get("scope") == "global":
                    address = ipaddress.ip_interface(f"{entry['local']}/{entry['prefixlen']}")
                    return {"uuid": uuid, "interface": interface,
                            "address": str(address.ip), "subnet": str(address.network)}
    return None


def default_printer(run):
    match = re.match(r"system default destination: (.*)\Z", run(["lpstat", "-d"]).strip(), re.DOTALL)
    if not match:
        raise HelperError("no-printer")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", match[1]):
        raise HelperError("failed: unsupported printer name")
    return match[1]


def choose_printer(run, name):
    """The printer the owner's session named; root does not see the owner's own default."""
    if name is None:
        return default_printer(run)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name not in run(["lpstat", "-e"]).splitlines():
        raise HelperError("no-printer")
    return name


def polkit_rule(owner):
    return f"""// Lets the owner switch the print server without a password.
polkit.addRule(function(action, subject) {{
  if (action.id === "org.freedesktop.policykit.exec"
      && action.lookup("program") === "/{LIBRARY}/switch"
      && action.lookup("user") === "root"
      && subject.user === {json.dumps(owner)} && subject.local && subject.active)
    return polkit.Result.YES
}})
"""


def write_file(path, data, mode):
    """Replace a file in one step, keeping the owner and mode of one already there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        if path.exists():
            old = path.stat()
            mode = old.st_mode & 0o7777
            os.chown(name, old.st_uid, old.st_gid)
        os.chmod(name, mode)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


class Helper:
    def __init__(self, root=Path("/"), run=run_command, owner=None):
        self.root = Path(root)
        self.run = run
        self.owner = owner
        self.rule = self.root / RULE
        self.conf = self.root / CONF
        self.state_file = self.root / STATE
        self.autostart_file = self.root / AUTOSTART
        self.started = self.root / STARTED
        self.library = self.root / LIBRARY
        self.hook = self.root / HOOK
        self.hook_link = self.hook.parent / "pre-up.d" / self.hook.name
        self.restart_command = ["systemctl", "restart", "cups.service"]

    def state(self):
        try:
            state = json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            state = None
        return state if isinstance(state, dict) and "enabled" in state else {"enabled": False}

    def save(self, state):
        write_file(self.state_file, json.dumps(state).encode(), 0o644)

    def write_conf(self, share):
        text = render_config(self.conf.read_text(), share)
        if share is not None:
            handle, name = tempfile.mkstemp(dir=self.conf.parent, prefix=".cupsd.conf.")
            try:
                with os.fdopen(handle, "w") as file:
                    file.write(text)
                self.run(["cupsd", "-t", "-c", name])
            finally:
                Path(name).unlink(missing_ok=True)
        write_file(self.conf, text.encode(), 0o640)

    def restart(self):
        self.run(self.restart_command)

    def install(self):
        """Put the root-owned copies in place; the helper last, so its presence means all are there.

        Run it only from a root-owned folder whose files were checked, as the README's setup does."""
        source = Path(__file__).resolve().parent
        if source == self.library.resolve():
            return
        if self.owner is not None:
            write_file(self.rule, polkit_rule(self.owner).encode(), 0o644)
        self.hook_link.parent.mkdir(parents=True, exist_ok=True)
        write_file(self.hook, (source / "nm-hook").read_bytes(), 0o755)
        self.hook_link.unlink(missing_ok=True)
        self.hook_link.symlink_to(f"../{self.hook.name}")
        for name in ("switch", "helper.py"):
            write_file(self.library / name, (source / name).read_bytes(), 0o755)

    def uninstall(self):
        self.stop()
        self.rule.unlink(missing_ok=True)
        self.hook_link.unlink(missing_ok=True)
        self.hook.unlink(missing_ok=True)
        for directory in (self.library, self.state_file.parent):
            shutil.rmtree(directory, ignore_errors=True)

    def enable(self, printer=None):
        share = self.here(printer)
        self.started.touch()
        self.start(share)

    def here(self, printer):
        """The current WiFi and the printer to share on it."""
        share = current_wifi(self.run)
        if share is None:
            raise HelperError("no-wifi")
        return {**share, "printer": choose_printer(self.run, printer)}

    def start(self, share):
        state = self.state()
        if state["enabled"] or state.get("leftover"):
            self.stop()
        try:
            self.write_conf(share)
            self.restart()
            # Recorded first, so a crash here cannot orphan the rule.
            self.save({"enabled": False, "leftover": [share]})
            self.run(["ufw"] + firewall_rule(share))
            self.save({"enabled": True, **share})
        except Exception:
            self.close([share])
            raise

    def autostart_on(self, printer=None):
        """Turn sharing on after each boot, on the WiFi in use right now."""
        share = self.here(printer)
        self.started.touch()
        write_file(self.autostart_file, json.dumps({"uuid": share["uuid"], "printer": share["printer"]}).encode(), 0o644)

    def autostart_off(self, _printer=None):
        self.started.touch()
        self.autostart_file.unlink(missing_ok=True)

    def autostart(self):
        try:
            chosen = json.loads(self.autostart_file.read_text())
            return {"uuid": chosen["uuid"], "printer": chosen["printer"]}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def move(self, old, new):
        """Follow a new address; sharing reads as on throughout, because it is."""
        try:
            self.save({"enabled": True, **new, "leftover": [old]})
            self.write_conf(new)
            self.restart()
            if firewall_rule(new) != firewall_rule(old):
                self.run(["ufw"] + firewall_rule(new))
                self.run(["ufw", "delete"] + firewall_rule(old))
            self.save({"enabled": True, **new})
        except Exception:
            self.close([old, new])
            raise

    def resume(self, printer=None):
        """Start a queue that CUPS stopped after a failed print."""
        self.run(["cupsenable", choose_printer(self.run, printer)])

    def disable(self, _printer=None):
        self.started.touch()
        self.stop()

    def stop(self):
        state = self.state()
        self.close(state.get("leftover", []) + ([state] if state["enabled"] else []))

    def sync(self, event, interface, uuid):
        """Follow a NetworkManager event."""
        if event not in ("pre-up", "up", "dhcp4-change", "reapply"):
            return
        # NetworkManager waits for its hooks, so do not wait for CUPS in turn.
        self.restart_command = ["systemctl", "--no-block", "restart", "cups.service"]
        if not self.started.exists():
            self.settle_boot(event, interface, uuid)
        self.follow(event, interface, uuid)

    def settle_boot(self, event, interface, uuid):
        """After a boot, share only where autostart says to; otherwise start switched off."""
        state = self.state()
        chosen = self.autostart()
        if chosen is None or chosen["uuid"] != uuid:
            if state["enabled"] and interface == state["interface"]:
                self.stop()
        elif event == "up":
            self.started.touch()
            wifi = current_wifi(self.run)
            if not state["enabled"] and wifi is not None and wifi["uuid"] == uuid:
                self.start({**wifi, "printer": chosen["printer"]})

    def follow(self, event, interface, uuid):
        """Keep sharing on the WiFi it was turned on for, and only there."""
        state = self.state()
        if not state["enabled"] or interface != state["interface"]:
            return
        if uuid != state["uuid"]:
            self.stop()
            return
        if event == "pre-up":
            return
        wifi = current_wifi(self.run)
        if wifi is None or wifi["uuid"] != uuid:
            return
        if (wifi["address"], wifi["subnet"]) != (state["address"], state["subnet"]):
            self.move({key: value for key, value in state.items() if key != "leftover"},
                      {**wifi, "printer": state["printer"]})
        elif event == "up" and not self.run(["ss", "-Hltn", "src", f"{state['address']}:631"]).strip():
            # CUPS started before the address existed. Otherwise leave it alone:
            # a restart would print the current job again from the start.
            self.restart()

    def close(self, shares):
        """Undo everything, carrying on past a step that fails; the firewall goes first."""
        errors = []
        state = {"enabled": False}

        def attempt(step):
            try:
                step()
                return True
            except (OSError, CommandError) as error:
                errors.append(error)
                return False

        leftover = [share for share in shares
                    if not attempt(lambda: self.run(["ufw", "delete"] + firewall_rule(share)))]
        if leftover:
            state["leftover"] = leftover
        attempt(lambda: self.write_conf(None))
        attempt(self.restart)
        attempt(lambda: self.save(state))
        if errors:
            raise CommandError("; ".join(str(error) for error in errors))


def owner_name(env):
    """The user who asked for root, through pkexec or sudo."""
    uid = env.get("PKEXEC_UID") or env.get("SUDO_UID", "")
    return pwd.getpwuid(int(uid)).pw_name if uid.isdigit() and int(uid) != 0 else None


def main(args):
    counts = {"enable": (1, 2), "disable": (1, 2), "resume": (1, 2),
              "autostart-on": (1, 2), "autostart-off": (1, 2), "install": (1,), "uninstall": (1,), "sync": (4,)}
    if not args or len(args) not in counts.get(args[0], ()):
        print("usage: helper.py enable|disable|resume|autostart-on|autostart-off [PRINTER] | install | uninstall | sync EVENT INTERFACE UUID", file=sys.stderr)
        return 2
    try:
        with open("/run/omarchy-print-server.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            getattr(Helper(owner=owner_name(os.environ)), args[0].replace("-", "_"))(*args[1:])
    except HelperError as error:
        print(error, file=sys.stderr)
        return 1
    except Exception as error:
        print(f"failed: {' '.join(str(error).split())}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
