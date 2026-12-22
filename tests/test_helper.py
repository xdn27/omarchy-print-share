import json
import tempfile
import unittest

from support import BIN, ORIGINAL, UUID, FakeSystem, load, make_root

helper = load("helper")
SHARE = {"uuid": UUID, "interface": "wlan0", "address": "192.168.1.13",
         "subnet": "192.168.1.0/24", "printer": "Canon_G1730"}
RULE = ["allow", "in", "on", "wlan0", "from", "192.168.1.0/24", "to", "any", "port", "631", "proto", "tcp"]
BLOCK = """# BEGIN omarchy-print-server
Listen 192.168.1.13:631
<Location /printers/Canon_G1730>
  Order allow,deny
  Allow localhost
  Allow 192.168.1.0/24
</Location>
<Location /jobs>
  Order allow,deny
  Allow localhost
  Allow 192.168.1.0/24
</Location>
<Location /icons>
  Order allow,deny
  Allow localhost
  Allow 192.168.1.0/24
</Location>
# END omarchy-print-server
"""


class RenderTest(unittest.TestCase):
    def test_render_block(self):
        text = helper.render_config(ORIGINAL, SHARE)
        self.assertIn(BLOCK, text)
        self.assertIn(ORIGINAL, text)

    def test_render_idempotent(self):
        for original in (ORIGINAL, ORIGINAL.rstrip("\n"), ""):
            once = helper.render_config(original, SHARE)
            self.assertEqual(helper.render_config(once, SHARE), once)
            self.assertEqual(helper.render_config(once, None), original)

    def test_firewall_rule(self):
        self.assertEqual(helper.firewall_rule(SHARE), RULE)


class HelperTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = make_root(directory.name)
        self.conf = self.root / "etc/cups/cupsd.conf"
        self.system = FakeSystem(helper.CommandError)
        self.helper = helper.Helper(self.root, self.system)

    def state(self):
        return json.loads((self.root / "var/lib/omarchy-print-server/state.json").read_text())

    def test_current_wifi(self):
        self.assertEqual(helper.current_wifi(self.system),
                         {k: v for k, v in SHARE.items() if k != "printer"})
        self.system.uuid = None
        self.assertIsNone(helper.current_wifi(self.system))

    def test_enable_order(self):
        self.helper.enable()
        check, restart, rule = self.system.changes
        self.assertEqual(check[:3], ["cupsd", "-t", "-c"])
        self.assertEqual(restart, ["systemctl", "restart", "cups.service"])
        self.assertEqual(rule, ["ufw"] + RULE)
        self.assertEqual(self.state(), {"enabled": True, **SHARE})
        self.assertIn(BLOCK, self.conf.read_text())
        self.assertEqual(self.conf.stat().st_mode & 0o777, 0o640)
        self.assertTrue((self.root / "usr/local/lib/omarchy-print-server/helper.py").exists())
        self.assertEqual([p.name for p in self.conf.parent.iterdir()], ["cupsd.conf"])

    def test_enable_rolls_back(self):
        for broken in (["cupsd", "-t"], ["systemctl", "restart"], ["ufw", "allow"]):
            with self.subTest(broken=broken):
                self.system.fail_on = [broken]
                with self.assertRaises(helper.CommandError):
                    self.helper.enable()
                self.assertEqual(self.conf.read_text(), ORIGINAL)
                self.assertFalse(self.state()["enabled"])
                self.assertEqual(self.system.rules, [])

    def test_disable(self):
        self.helper.enable()
        self.system.changes.clear()
        self.helper.disable()
        self.assertEqual(self.system.changes, [["ufw", "delete"] + RULE, ["systemctl", "restart", "cups.service"]])
        self.assertEqual(self.conf.read_text(), ORIGINAL)
        self.assertFalse(self.state()["enabled"])
        self.helper.disable()
        self.assertEqual(self.conf.read_text(), ORIGINAL)

    def test_firewall_rule_that_would_not_go_is_removed_next_time(self):
        self.helper.enable()
        self.system.fail_on = [["ufw", "delete"]]
        with self.assertRaises(helper.CommandError):
            self.helper.disable()
        self.assertEqual(self.conf.read_text(), ORIGINAL)
        self.assertFalse(self.state()["enabled"])
        self.helper.disable()
        self.assertEqual(self.system.rules, [])

    def test_enable_twice_leaves_one_rule(self):
        self.helper.enable()
        self.system.address = "10.0.0.5"
        self.helper.enable()
        self.assertEqual(len(self.system.rules), 1)
        self.assertIn("10.0.0.0/24", self.system.rules[0])

    def test_resume(self):
        self.helper.resume()
        self.assertEqual(self.system.changes, [["cupsenable", "Canon_G1730"]])

    def test_owner_default_that_root_cannot_see(self):
        self.system.default = None
        self.helper.enable("Canon_G1730")
        self.assertEqual(self.state()["printer"], "Canon_G1730")
        self.helper.disable()
        self.system.changes.clear()
        self.helper.resume("Canon_G1730")
        self.assertEqual(self.system.changes, [["cupsenable", "Canon_G1730"]])

    def test_named_printer_must_exist(self):
        for name in ("Missing", "", "x>\nListen"):
            with self.subTest(name=name), self.assertRaisesRegex(helper.HelperError, "^no-printer$"):
                self.helper.enable(name)
        self.assertEqual(self.system.changes, [])

    def test_owner_commands_refresh_the_installed_copy(self):
        self.helper.owner = "alice"
        installed = self.root / "usr/local/lib/omarchy-print-server/helper.py"
        rule = self.root / "etc/polkit-1/rules.d/49-omarchy-print-server.rules"
        self.helper.enable()
        for command in (self.helper.enable, self.helper.disable, self.helper.resume,
                        self.helper.autostart_on, self.helper.autostart_off):
            with self.subTest(command=command.__name__):
                installed.write_text("old")
                rule.write_text("old")
                command()
                self.assertEqual(installed.read_bytes(), (BIN / "helper.py").read_bytes())
                self.assertEqual((installed.parent / "switch").read_bytes(), (BIN / "switch").read_bytes())
                self.assertEqual(rule.read_text(), helper.polkit_rule("alice"))
                self.assertEqual(installed.stat().st_mode & 0o777, 0o755)

    def test_no_password_rule_without_an_owner(self):
        self.helper.enable()
        self.assertFalse((self.root / "etc/polkit-1/rules.d/49-omarchy-print-server.rules").exists())

    def test_rejects_bad_printer_name(self):
        self.system.default = "x>\nListen"
        with self.assertRaises(helper.HelperError):
            self.helper.enable()
        self.assertEqual(self.system.changes, [])
        self.assertEqual(self.conf.read_text(), ORIGINAL)

    def test_reports_missing_wifi_or_printer(self):
        self.system.default = None
        with self.assertRaisesRegex(helper.HelperError, "^no-printer$"):
            self.helper.enable()
        self.system.uuid = None
        with self.assertRaisesRegex(helper.HelperError, "^no-wifi$"):
            self.helper.enable()


if __name__ == "__main__":
    unittest.main()
