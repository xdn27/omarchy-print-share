import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import load

status = load("status")


def attribute(tag, name, value):
    return (bytes([tag]) + len(name).to_bytes(2, "big") + name.encode()
            + len(value).to_bytes(2, "big") + value)


def job(number, title, state=3):
    return (b"\x02" + attribute(0x21, "job-id", number.to_bytes(4, "big"))
            + attribute(0x42, "job-name", title.encode())
            + attribute(0x23, "job-state", state.to_bytes(4, "big")))


HEADER = b"\x02\x00\x00\x00\x00\x00\x00\x01"


class IppTest(unittest.TestCase):
    def test_decode_two_jobs(self):
        groups = status.decode_response(HEADER + job(7, "photo.jpg", 5) + job(8, "homework.pdf") + b"\x03")
        self.assertEqual(groups, [
            (2, {"job-id": [7], "job-name": ["photo.jpg"], "job-state": [5]}),
            (2, {"job-id": [8], "job-name": ["homework.pdf"], "job-state": [3]})])

    def test_decode_repeated_values(self):
        data = HEADER + b"\x04" + attribute(0x44, "r", b"a") + attribute(0x44, "", b"b") + b"\x03"
        self.assertEqual(status.decode_response(data), [(4, {"r": ["a", "b"]})])

    def test_truncated_response(self):
        whole = HEADER + job(7, "photo.jpg") + b"\x03"
        for length in range(len(whole)):
            with self.subTest(length=length), self.assertRaises(ValueError):
                status.decode_response(whole[:length])

    def test_refused_request(self):
        with self.assertRaises(ValueError):
            status.decode_response(b"\x02\x00\x04\x06\x00\x00\x00\x01\x03")

    def test_encode_round_trip(self):
        data = status.encode_request(0x000A, "ipp://localhost/printers/P", "alice", [(0x21, "limit", 50)])
        self.assertEqual(data[:8], b"\x02\x00\x00\x0a\x00\x00\x00\x01")
        self.assertEqual(status.decode_response(HEADER + data[8:]), [(1, {
            "attributes-charset": ["utf-8"], "attributes-natural-language": ["en"],
            "printer-uri": ["ipp://localhost/printers/P"], "requesting-user-name": ["alice"], "limit": [50]})])


class StatusTest(unittest.TestCase):
    def test_clean_title(self):
        self.assertEqual(status.clean_title("a\x1b\n\u202eb", 7), "ab")
        self.assertEqual(status.clean_title("x" * 10000, 7), "x" * 79 + "…")
        self.assertEqual(status.clean_title(" \n ", 7), "#7")

    def test_usb_presence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertFalse(status.usb_printer_present(root))
            for name, value in (("1-1:1.0", "09"), ("1-2:1.0", "07")):
                (root / name).mkdir()
                (root / name / "bInterfaceClass").write_text(value + "\n")
                self.assertEqual(status.usb_printer_present(root), value == "07")

    def test_uses_usb(self):
        self.assertTrue(status.uses_usb("cnijbe2://Canon/?port=usb&serial=000000"))
        self.assertTrue(status.uses_usb("usb://HP/LaserJet"))
        self.assertFalse(status.uses_usb("ipp://printer.local/ipp/print"))

    def test_condition_order(self):
        stopped = {"printer-state": [5], "printer-state-reasons": ["paused"]}
        empty = {"printer-state": [4], "printer-state-reasons": ["media-empty-error"]}
        busy = {"printer-state": [4], "printer-state-reasons": ["none"]}
        idle = {"printer-state": [3], "printer-state-reasons": ["none"]}
        self.assertEqual(status.condition(stopped, False), "disconnected")
        self.assertEqual(status.condition(stopped, True), "paused")
        self.assertEqual(status.condition(empty, True), "problem")
        self.assertEqual(status.condition(busy, True), "printing")
        self.assertEqual(status.condition(idle, True), "ready")

    def test_unavailable_when_cups_answers_nonsense(self):
        output = io.StringIO()
        with (mock.patch.object(status, "is_installed", return_value=True),
              mock.patch.object(status, "AUTOSTART", Path("/nonexistent")),
              mock.patch.object(status, "read_state", return_value={"enabled": True, "printer": "Canon_G1730"}),
              mock.patch.object(status, "post", return_value=HEADER + b"\x02\x21"),
              contextlib.redirect_stdout(output)):
            status.main([])
        self.assertEqual(json.loads(output.getvalue()),
                         {"enabled": True, "printer": "Canon G1730", "queue": "Canon_G1730", "condition": "unavailable",
                          "autostart": False, "installed": True, "jobs": []})

    def test_installed_only_when_the_root_copies_are_current(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pairs = [(root / "a", root / "a2"), (root / "b", root / "b2")]
            for name, text in (("a", "1"), ("b", "2"), ("a2", "1")):
                (root / name).write_text(text)
            self.assertFalse(status.is_installed(pairs))
            (root / "b2").write_text("old")
            self.assertFalse(status.is_installed(pairs))
            (root / "b2").write_text("2")
            self.assertTrue(status.is_installed(pairs))

    def test_cancel_accepts_only_digits(self):
        with mock.patch.object(status.subprocess, "run") as run:
            self.assertEqual(status.main(["cancel", "-a"]), 2)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
