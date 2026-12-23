"""Runs the real Service.qml in a separate offscreen Quickshell, with fake commands."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SHELL = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy")) / "shell"

STATUS = '''import os, pathlib, time
text = pathlib.Path(os.environ["FAKE"], "status.json").read_text()
time.sleep(0.6)
print(text)
'''
PKEXEC = '''#!/bin/bash
echo "$*" > "$FAKE/asked"
sleep 0.2
[[ -f $FAKE/after.json ]] && cp "$FAKE/after.json" "$FAKE/status.json"
cat "$FAKE/stderr" >&2
exit "$(<"$FAKE/code")"
'''
NOTIFY = '''#!/bin/bash
printf '%s\\n' "$*" >> "$FAKE/notified"
'''
QML = '''import QtQuick
import Quickshell
ShellRoot {
  id: root
  property var service
  property int step: 0
  Timer {
    interval: 1000; repeat: true; running: true
    onTriggered: {
      // However long it takes, act only after the first reading.
      if (root.step === 2 && root.service.status.queue === "") return
      root.step++
      if (root.step === 1) {
        var component = Qt.createComponent("%s")
        if (component.status !== Component.Ready) { console.log("RESULT " + component.errorString()); Qt.quit(); return }
        root.service = component.createObject(root)
      }
      // A reading that starts just before the toggle, and so ends out of date.
      if (root.step === 3) { root.service.refresh(); root.service.setEnabled(%s) }
      if (root.step === 5) { root.service.cardOpened() }
      if (root.step === 7) {
        console.log("RESULT " + JSON.stringify({ enabled: root.service.status.enabled, error: root.service.error }))
        Qt.quit()
      }
    }
  }
}
'''
ON = {"enabled": True, "printer": "P 1", "queue": "P_1", "condition": "ready", "jobs": []}


@unittest.skipUnless(shutil.which("quickshell") and SHELL.is_dir(), "needs the Omarchy shell")
class ServiceTest(unittest.TestCase):
    def toggle(self, code, stderr="", after=None, installed=True, on=False):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory)
            plugin, config, commands = fake / "plugin", fake / "config", fake / "commands"
            for path in (plugin / "bin", config, commands):
                path.mkdir(parents=True)
            for name in ("Service.qml", "Model.js", "ServiceLink.js"):
                shutil.copy(PLUGIN / name, plugin)
            shutil.copytree(PLUGIN / "i18n", plugin / "i18n")
            (plugin / "bin/status.py").write_text(STATUS.replace('os.environ["FAKE"]', repr(directory)))
            for name, text in (("pkexec", PKEXEC), ("omarchy-notification-send", NOTIFY),
                               ("systemd-inhibit", "#!/bin/bash\nexec sleep 20\n")):
                (commands / name).write_text(text)
                (commands / name).chmod(0o755)
            for item in SHELL.iterdir():
                if item.name != "shell.qml":
                    (config / item.name).symlink_to(item)
            (config / "shell.qml").write_text(QML % ((plugin / "Service.qml").as_uri(), json.dumps(on)))
            (fake / "status.json").write_text(json.dumps({**ON, "installed": installed}))
            (fake / "stderr").write_text(stderr)
            (fake / "code").write_text(str(code))
            if after:
                (fake / "after.json").write_text(json.dumps(after))
            env = {**os.environ, "FAKE": directory, "PATH": f"{commands}:{os.environ['PATH']}",
                   "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software",
                   "QT_QPA_PLATFORMTHEME": "", "QT_STYLE_OVERRIDE": ""}
            done = subprocess.run(["quickshell", "-p", str(config), "--no-color"], env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=30)
            output = done.stdout + done.stderr
            self.assertIn("RESULT {", output, output)
            asked = fake / "asked"
            if on and not installed:
                self.assertFalse(asked.exists())
            else:
                action = "enable" if on else "disable"
                self.assertEqual(asked.read_text(), f"/usr/local/lib/omarchy-print-server/switch {action} P_1\n")
            result = json.loads(output.split("RESULT ", 1)[1].splitlines()[0])
            notified = fake / "notified"
            return result, notified.read_text() if notified.exists() else ""

    def test_turning_off_is_not_announced(self):
        self.assertEqual(self.toggle(0, after={**ON, "enabled": False}), ({"enabled": False, "error": ""}, ""))

    def test_without_setup_nothing_runs_as_root(self):
        self.toggle(0, installed=False, on=True)

    def test_turning_on_uses_the_root_owned_switch(self):
        self.toggle(0, on=True)

    def test_an_outdated_root_part_can_still_be_turned_off(self):
        self.toggle(0, after={**ON, "enabled": False}, installed=False)

    def test_cancelled_password_changes_nothing(self):
        self.assertEqual(self.toggle(126), ({"enabled": True, "error": ""}, ""))

    def test_error_is_still_on_the_card_when_it_is_reopened(self):
        result, notified = self.toggle(1, "no-wifi\n")
        self.assertEqual(result, {"enabled": True, "error": "no-wifi"})
        self.assertEqual(len(notified.splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
