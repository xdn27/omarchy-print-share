import tempfile
import unittest

from support import BIN, ORIGINAL, UUID, FakeSystem, load, make_root

helper = load("helper")
OTHER = "11111111-2222-3333-4444-555555555555"


class SyncTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = make_root(directory.name)
        self.conf = self.root / "etc/cups/cupsd.conf"
        self.system = FakeSystem(helper.CommandError)
        self.helper = helper.Helper(self.root, self.system)
        self.helper.enable()
        self.system.changes.clear()

    def test_other_wifi_disables(self):
        for event in ("pre-up", "up"):
            with self.subTest(event=event):
                self.helper.enable()
                self.helper.sync(event, "wlan0", OTHER)
                self.assertFalse(self.helper.state()["enabled"])
                self.assertEqual(self.system.rules, [])
                self.assertEqual(self.conf.read_text(), ORIGINAL)

    def test_same_wifi_new_address(self):
        self.system.address = "192.168.1.44"
        self.helper.sync("dhcp4-change", "wlan0", UUID)
        self.assertTrue(self.helper.state()["enabled"])
        self.assertEqual(self.helper.state()["address"], "192.168.1.44")
        self.assertIn("Listen 192.168.1.44:631\n", self.conf.read_text())
        self.assertNotIn("192.168.1.13", self.conf.read_text())
        self.assertEqual(len(self.system.rules), 1)

    def test_new_subnet_moves_rule(self):
        self.system.address = "10.0.0.5"
        self.helper.sync("up", "wlan0", UUID)
        self.assertEqual(len(self.system.rules), 1)
        self.assertIn("10.0.0.0/24", self.system.rules[0])

    def test_failed_move_turns_sharing_off(self):
        self.system.address = "10.0.0.5"
        self.system.fail_on = [["ufw", "allow"]]
        with self.assertRaises(helper.CommandError):
            self.helper.sync("up", "wlan0", UUID)
        self.assertFalse(self.helper.state()["enabled"])
        self.assertEqual(self.system.rules, [])
        self.assertEqual(self.conf.read_text(), ORIGINAL)

    def test_sharing_never_looks_off_during_a_move(self):
        for address in ("192.168.1.44", "10.0.0.5"):
            seen = []
            self.system.on_change = lambda: seen.append(self.helper.state()["enabled"])
            self.system.address = address
            self.helper.sync("up", "wlan0", UUID)
            self.assertTrue(seen and all(seen), seen)

    def test_interrupted_move_leaves_no_rule_behind(self):
        self.system.address = "10.0.0.5"
        self.system.fail_on = [["ufw", "delete"], ["ufw", "delete"]]
        with self.assertRaises(helper.CommandError):
            self.helper.sync("up", "wlan0", UUID)
        self.assertFalse(self.helper.state()["enabled"])
        self.helper.disable()
        self.assertEqual(self.system.rules, [])

    def test_reconnecting_does_not_disturb_a_print(self):
        self.helper.sync("up", "wlan0", UUID)
        self.assertEqual(self.system.changes, [])

    def test_same_wifi_up_restarts_cups_that_missed_the_address(self):
        self.system.listening = False
        self.helper.sync("up", "wlan0", UUID)
        self.assertEqual(self.system.changes, [["systemctl", "--no-block", "restart", "cups.service"]])

    def reboot(self):
        (self.root / "run/omarchy-print-server.started").unlink(missing_ok=True)
        self.system.changes.clear()

    def test_boot_without_autostart_stays_off(self):
        self.reboot()
        self.helper.sync("pre-up", "wlan0", UUID)
        self.assertFalse(self.helper.state()["enabled"])
        self.assertEqual(self.system.rules, [])
        self.helper.sync("up", "wlan0", UUID)
        self.assertFalse(self.helper.state()["enabled"])

    def test_boot_with_autostart_turns_on(self):
        self.helper.autostart_on()
        for on_before in (True, False):
            with self.subTest(on_before=on_before):
                if not on_before:
                    self.helper.disable()
                self.reboot()
                self.system.default = None  # as root really sees it
                self.helper.sync("pre-up", "wlan0", UUID)
                self.helper.sync("up", "wlan0", UUID)
                self.assertTrue(self.helper.state()["enabled"])
                self.assertEqual(self.helper.state()["printer"], "Canon_G1730")
                self.assertEqual(len(self.system.rules), 1)
                self.assertNotIn(["systemctl", "restart", "cups.service"], self.system.changes)

    def test_turning_off_lasts_until_the_next_boot(self):
        self.helper.autostart_on()
        self.reboot()
        self.helper.sync("up", "wlan0", UUID)
        self.helper.disable()
        self.helper.sync("up", "wlan0", UUID)
        self.assertFalse(self.helper.state()["enabled"])

    def test_boot_on_another_wifi_waits_for_the_chosen_one(self):
        self.helper.autostart_on()
        self.reboot()
        for event in ("pre-up", "up"):
            self.helper.sync(event, "wlan0", OTHER)
            self.assertFalse(self.helper.state()["enabled"])
            self.assertEqual(self.system.rules, [])
        self.helper.sync("up", "wlan0", UUID)
        self.assertTrue(self.helper.state()["enabled"])

    def test_autostart_off(self):
        self.helper.autostart_on()
        self.helper.autostart_off()
        self.helper.autostart_off()
        self.assertTrue(self.helper.state()["enabled"])
        self.reboot()
        self.helper.sync("up", "wlan0", UUID)
        self.assertFalse(self.helper.state()["enabled"])

    def test_autostart_needs_wifi(self):
        self.system.uuid = None
        with self.assertRaisesRegex(helper.HelperError, "^no-wifi$"):
            self.helper.autostart_on()

    def test_ignored_events(self):
        self.helper.sync("down", "wlan0", OTHER)
        self.helper.sync("up", "docker0", OTHER)
        self.helper.sync("pre-up", "wlan0", UUID)
        self.helper.sync("dhcp4-change", "wlan0", UUID)
        self.assertEqual(self.system.changes, [])
        self.helper.disable()
        self.system.changes.clear()
        self.helper.sync("up", "wlan0", OTHER)
        self.assertEqual(self.system.changes, [])

    def test_uninstall_removes_everything(self):
        self.helper.owner = "alice"
        self.helper.install()
        hook = self.root / "etc/NetworkManager/dispatcher.d/90-omarchy-print-server"
        link = hook.parent / "pre-up.d" / hook.name
        self.assertEqual(hook.read_text(), (BIN / "nm-hook").read_text())
        self.assertEqual(hook.stat().st_mode & 0o777, 0o755)
        self.assertEqual(link.resolve(), hook.resolve())
        self.helper.enable()
        rule = self.root / "etc/polkit-1/rules.d/49-omarchy-print-server.rules"
        self.assertTrue(rule.exists())
        self.helper.uninstall()
        self.assertEqual(self.system.rules, [])
        self.assertEqual(self.conf.read_text(), ORIGINAL)
        for path in (rule, hook, link, self.helper.library, self.helper.state_file.parent):
            self.assertFalse(path.exists() or path.is_symlink(), path)


if __name__ == "__main__":
    unittest.main()
