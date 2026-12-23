"""Runs the setup command from the README, with a sudo that stays an ordinary user."""

import hashlib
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


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
        blocks = [b for b in re.findall(r"```bash\n(.*?)```", README, re.DOTALL) if "SETUP" in b]
        self.assertEqual(len(blocks), 1)
        self.command = blocks[0]

    def setup_command(self, command, timeout=20):
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.home}/commands:/usr/bin"}
        return subprocess.run(["bash", "-c", command], env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout)

    def test_checksums_are_those_of_the_root_files(self):
        for name in FILES:
            self.assertIn(f'"{name}": "{digest(BIN / name)}"', self.command)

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
                self.assertIn(f"{name}: FAILED", done.stderr)
                self.assertNotIn("Permission denied", done.stderr)
                self.assertFalse(self.ran.exists())
                (self.bin / name).write_bytes(original)

    def test_only_small_ordinary_files_are_read(self):
        def huge(path):
            with path.open("wb") as file:
                file.truncate(1 << 40)

        for name in FILES:
            for kind, make in (("pipe", os.mkfifo), ("folder", Path.mkdir), ("huge", huge), ("missing", lambda path: None),
                               ("link", lambda path: path.symlink_to(BIN / path.name))):
                with self.subTest(name=name, kind=kind):
                    path = self.bin / name
                    path.unlink()
                    make(path)
                    done = self.setup_command(self.command, timeout=5)
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertEqual(done.stderr, f"{name}: FAILED, nothing was installed\n")
                    if path.is_dir() and not path.is_symlink():
                        path.rmdir()
                    else:
                        path.unlink(missing_ok=True)
                    shutil.copy(BIN / name, self.bin)

    def test_a_read_that_hangs_is_ended(self):
        (self.bin / "helper.py").unlink()
        os.mkfifo(self.bin / "helper.py")
        command = self.command.replace(" | os.O_NONBLOCK", "").replace("alarm(10)", "alarm(1)")
        self.assertNotEqual(command, self.command)
        self.assertNotEqual(self.setup_command(command, timeout=5).returncode, 0)

    def test_verified_files_are_installed(self):
        fake = self.bin / "helper.py"
        fake.write_text(FAKE_HELPER % str(self.ran))
        done = self.setup_command(self.command.replace(digest(BIN / "helper.py"), digest(fake)))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.ran.read_text(), "install")
        self.assertEqual(list(Path("/tmp").glob("print-share-setup-*")), [])

    def test_readme_never_runs_the_plugin_folder_as_root(self):
        self.assertNotRegex(README, r"sudo [^\n]*plugins/[^\n]*\.py")


if __name__ == "__main__":
    unittest.main()
