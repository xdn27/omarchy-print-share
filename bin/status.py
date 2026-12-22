#!/usr/bin/python3 -I
"""Print what the bar widget shows, as one JSON object. `status.py cancel ID` cancels a job."""

import getpass
import http.client
import json
import re
import socket
import subprocess
import sys
import unicodedata
from pathlib import Path

STATE = Path("/var/lib/omarchy-print-server/state.json")
AUTOSTART = STATE.with_name("autostart.json")
SOCKET = "/run/cups/cups.sock"
USB = Path("/sys/bus/usb/devices")
TIMEOUT = 3
MAX_RESPONSE = 1024 * 1024
# The plugin's files, and the root-owned copies made from them.
BIN = Path(__file__).resolve().parent
LIBRARY = Path("/usr/local/lib/omarchy-print-server")
COPIES = [(BIN / "helper.py", LIBRARY / "helper.py"), (BIN / "switch", LIBRARY / "switch"),
          (BIN / "nm-hook", Path("/etc/NetworkManager/dispatcher.d/90-omarchy-print-server"))]
MAX_JOBS = 50
MAX_TITLE = 80

GET_JOBS = 0x000A
GET_PRINTER_ATTRIBUTES = 0x000B
JOB_GROUP = 2
PRINTER_GROUP = 4
END_GROUP = 3
INTEGER, ENUM, NAME, KEYWORD, URI, CHARSET, LANGUAGE = 0x21, 0x23, 0x42, 0x44, 0x45, 0x47, 0x48
PROBLEMS = ("media-empty", "media-needed", "media-jam", "marker-supply-empty", "cover-open", "door-open", "offline")


class CupsConnection(http.client.HTTPConnection):
    """Uses the CUPS socket, which also starts CUPS when it is not running."""

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(TIMEOUT)
        self.sock.connect(SOCKET)


def post(path, body):
    connection = CupsConnection("localhost", timeout=TIMEOUT)
    try:
        connection.request("POST", path, body, {"Content-Type": "application/ipp"})
        response = connection.getresponse()
        data = response.read(MAX_RESPONSE + 1)
    finally:
        connection.close()
    if response.status != 200 or len(data) > MAX_RESPONSE:
        raise ValueError("unexpected answer from CUPS")
    return data


def encode_request(op, uri, user, attrs):
    out = bytearray(b"\x02\x00" + op.to_bytes(2, "big") + b"\x00\x00\x00\x01\x01")
    common = [(CHARSET, "attributes-charset", "utf-8"), (LANGUAGE, "attributes-natural-language", "en"),
              (URI, "printer-uri", uri), (NAME, "requesting-user-name", user)]
    for tag, name, value in common + attrs:
        data = value.to_bytes(4, "big") if isinstance(value, int) else value.encode()
        out += bytes([tag]) + len(name).to_bytes(2, "big") + name.encode() + len(data).to_bytes(2, "big") + data
    return bytes(out) + bytes([END_GROUP])


def decode_response(data):
    position = 0

    def take(length):
        nonlocal position
        if position + length > len(data):
            raise ValueError("truncated IPP response")
        position += length
        return data[position - length:position]

    if int.from_bytes(take(8)[2:4], "big") >= 0x0100:
        raise ValueError("CUPS refused the request")
    groups = []
    name = None
    while (tag := take(1)[0]) != END_GROUP:
        if tag < 0x10:
            groups.append((tag, {}))
            name = None
            continue
        name = take(int.from_bytes(take(2), "big")).decode("utf-8", "replace") or name
        value = take(int.from_bytes(take(2), "big"))
        if not groups or name is None:
            raise ValueError("malformed IPP response")
        if tag in (INTEGER, ENUM):
            value = int.from_bytes(value, "big", signed=True)
        else:
            value = value.decode("utf-8", "replace")
        groups[-1][1].setdefault(name, []).append(value)
    return groups


def clean_title(value, job_id):
    # Categories starting with C are control, bidirectional and unassigned characters.
    title = "".join(c for c in value if not unicodedata.category(c).startswith("C")).strip()
    if len(title) > MAX_TITLE:
        title = title[:MAX_TITLE - 1] + "…"
    return title or f"#{job_id}"


def uses_usb(uri):
    return uri.startswith("usb://") or "port=usb" in uri


def usb_printer_present(sys_root):
    for path in sys_root.glob("*/bInterfaceClass"):
        try:
            if path.read_text().strip() == "07":
                return True
        except OSError:
            continue
    return False


def condition(attrs, connected):
    state = attrs.get("printer-state", [0])[0]
    if not connected:
        return "disconnected"
    if state == 5:
        return "paused"
    if any(str(r).startswith(PROBLEMS) for r in attrs.get("printer-state-reasons", [])):
        return "problem"
    return "printing" if state == 4 else "ready"


def is_installed(pairs):
    """Whether the root-owned copies are there and match this version of the plugin."""
    try:
        return all(source.read_bytes() == copy.read_bytes() for source, copy in pairs)
    except OSError:
        return False


def read_state():
    try:
        state = json.loads(STATE.read_text())
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def printer_name(state):
    if state.get("enabled"):
        return state.get("printer")
    done = subprocess.run(["/usr/bin/lpstat", "-d"], env={"LC_ALL": "C"}, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=TIMEOUT)
    match = re.search(r"destination: ([A-Za-z0-9_.-]+)$", done.stdout.strip())
    return match[1] if match else None


def query(printer):
    path = f"/printers/{printer}"
    uri, user = f"ipp://localhost{path}", getpass.getuser()
    groups = decode_response(post(path, encode_request(GET_PRINTER_ATTRIBUTES, uri, user, [])))
    attrs = next((values for tag, values in groups if tag == PRINTER_GROUP), {})
    wanted = [(INTEGER, "limit", MAX_JOBS), (KEYWORD, "requested-attributes", "job-id"),
              (KEYWORD, "", "job-name"), (KEYWORD, "", "job-state")]
    jobs = []
    for tag, values in decode_response(post(path, encode_request(GET_JOBS, uri, user, wanted))):
        if tag == JOB_GROUP and "job-id" in values:
            number = values["job-id"][0]
            jobs.append({"id": number, "title": clean_title(values.get("job-name", [""])[0], number),
                         "state": "printing" if values.get("job-state") == [5] else "waiting"})
    connected = not uses_usb(str(attrs.get("device-uri", [""])[0])) or usb_printer_present(USB)
    return condition(attrs, connected), jobs[:MAX_JOBS]


def main(args):
    if args and not (len(args) == 2 and args[0] == "cancel" and re.fullmatch(r"[0-9]{1,9}", args[1])):
        print("usage: status.py [cancel ID]", file=sys.stderr)
        return 2
    state = read_state()
    result = {"enabled": state.get("enabled") is True, "printer": "", "queue": "", "condition": "unavailable",
              "autostart": AUTOSTART.exists(), "installed": is_installed(COPIES), "jobs": []}
    try:
        printer = printer_name(state)
        if args:
            return subprocess.run(["/usr/bin/cancel", f"{printer}-{args[1]}"], stdin=subprocess.DEVNULL,
                                  timeout=TIMEOUT).returncode
        if printer:
            result["printer"], result["queue"] = printer.replace("_", " "), printer
            result["condition"], result["jobs"] = query(printer)
        else:
            result["condition"] = "no-printer"
    except (OSError, ValueError, http.client.HTTPException, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        if args:
            return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
