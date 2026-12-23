"""Runs the setup command from the README, with a sudo that stays an ordinary user."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import BIN

README = (BIN.parent / "README.md").read_text()
FILES = ("helper.py", "switch", "nm-hook")
FAKE_HELPER = "import pathlib, sys\npathlib.Path(%r).write_text(' '.join(sys.argv[1:]))\n"


class SetupTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.ran = self.home / "ran"
        self.bin = self.home / ".config/omarchy/plugins/xdn27.print-share/bin"
        self.bin.mkdir(parents=True)
        for name in FILES:
            shutil.copy(BIN / name, self.bin)
        (self.home / "commands").mkdir()
        sudo = self.home / "commands/sudo"
        sudo.write_text('#!/bin/bash\nexec "$@"\n')
        sudo.chmod(0o755)
        blocks = [b for b in re.findall(r"```bash\n(.*?)```", README, re.DOTALL) if "sha256sum" in b]
        self.assertEqual(len(blocks), 1)
        self.command = blocks[0]

    def setup_command(self, command):
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.home}/commands:/usr/bin", "TMPDIR": str(self.home)}
        return subprocess.run(["bash", "-c", command], env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=20)

    def test_checksums_are_those_of_the_root_files(self):
        sums = subprocess.run(["sha256sum", *FILES], cwd=BIN, capture_output=True, text=True, check=True).stdout
        self.assertIn(sums, self.command)

    def test_changed_files_are_never_run(self):
        for name in FILES:
            with self.subTest(name=name):
                original = (self.bin / name).read_bytes()
                # The helper is what runs, so it must stay unrun whichever file was changed.
                command = self.command
                if name == "helper.py":
                    (self.bin / name).write_text(FAKE_HELPER % str(self.ran))
                else:
                    (self.bin / name).write_bytes(original + b"#")
                done = self.setup_command(command)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(f"{name}: FAILED", done.stdout)
                self.assertNotIn("Permission denied", done.stderr)
                self.assertFalse(self.ran.exists())
                (self.bin / name).write_bytes(original)

    def test_verified_files_are_installed(self):
        fake = self.bin / "helper.py"
        old = subprocess.run(["sha256sum", str(BIN / "helper.py")], capture_output=True, text=True).stdout.split()[0]
        fake.write_text(FAKE_HELPER % str(self.ran))
        new = subprocess.run(["sha256sum", str(fake)], capture_output=True, text=True).stdout.split()[0]
        done = self.setup_command(self.command.replace(old, new))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.ran.read_text(), "install")
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".config", "commands", "ran"])

    def test_readme_never_runs_the_plugin_folder_as_root(self):
        self.assertNotRegex(README, r"sudo [^\n]*plugins/[^\n]*\.py")


if __name__ == "__main__":
    unittest.main()
