import importlib.util
import json
import sys
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "bin"
sys.dont_write_bytecode = True


def load(name):
    spec = importlib.util.spec_from_file_location(name, BIN / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
ORIGINAL = "LogLevel warn\nListen localhost:631\n<Location />\n  Order allow,deny\n</Location>\n"


class FakeSystem:
    """Stands in for the commands the helper runs, and records the ones that change things."""

    def __init__(self, error):
        self.error = error
        self.changes = []
        self.rules = []
        self.fail_on = []
        self.uuid = UUID
        self.address = "192.168.1.13"
        self.prefix = 24
        self.default = "Canon_G1730"
        self.listening = True
        self.on_change = lambda: None

    def __call__(self, args):
        if args[0] == "nmcli":
            wifi = f"{self.uuid}:802-11-wireless:wlan0\n" if self.uuid else ""
            return wifi + "99999999-8888-7777-6666-555555555555:bridge:docker0\n"
        if args[0] == "ip":
            return json.dumps([{"ifname": "wlan0", "addr_info": [
                {"family": "inet", "local": self.address, "prefixlen": self.prefix, "scope": "global"}]}])
        if args == ["lpstat", "-e"]:
            return "Canon_G1730\nOther\n"
        if args[0] == "lpstat":
            return f"system default destination: {self.default}\n" if self.default else "no system default destination\n"
        if args[0] == "ss":
            return "LISTEN 0 4096 192.168.1.13:631 0.0.0.0:*\n" if self.listening else ""
        self.on_change()
        self.changes.append(args)
        if args[:2] in self.fail_on:
            self.fail_on.remove(args[:2])
            raise self.error("boom")
        if args[:2] == ["ufw", "allow"]:
            self.rules.append(args[1:])
        if args[:2] == ["ufw", "delete"] and args[2:] in self.rules:
            self.rules.remove(args[2:])
        return ""


def make_root(directory):
    root = Path(directory)
    (root / "etc/cups").mkdir(parents=True)
    (root / "run").mkdir()
    conf = root / "etc/cups/cupsd.conf"
    conf.write_text(ORIGINAL)
    conf.chmod(0o640)
    return root
