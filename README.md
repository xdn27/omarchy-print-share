# Print Share

An Omarchy bar widget that lets phones on your WiFi print through this computer, using the Print menu they already have. There is no app to install on the phone.

![Print Share](preview.png)

- **One switch** shares your default printer with the WiFi you are on, and stops sharing it.
- **The queue** is on the card: see what is printing and cancel it.
- **Notifications** when a print arrives, the printer needs attention, or sharing stops.
- **Start automatically** (optional) turns sharing on after each boot, only on the WiFi where you chose it.
- **Resume printing** restarts a queue that CUPS stopped after a failed print.
- English and Indonesian; follows the Omarchy language setting live.

## Requirements

- Omarchy with the Quickshell-based shell (plugin `schemaVersion` 1)
- CUPS, Avahi, ufw, NetworkManager, polkit and `/usr/bin/python3`
- A default printer that already prints from this computer and is marked as shared in CUPS. If phones do not find it, run `sudo lpadmin -p PRINTER -o printer-is-shared=true`

No other packages, and nothing is downloaded.

## Install

```bash
omarchy plugin add https://github.com/xdn27/omarchy-print-share.git --enable
```

## Set up

Sharing needs a small part that runs as root. Copy this command **from this page on GitHub**, not from the downloaded files, and run it once in a terminal:

```bash
sudo /usr/bin/python3 -I - "$HOME/.config/omarchy/plugins/xdn27.print-share/bin" <<'SETUP'
import hashlib, os, signal, stat, subprocess, sys, tempfile

SUMS = {
    "helper.py": "53bac8ac7ddab7953158c36a2af217e316d983d4f9da2fa9a8a82220ff8f590d",
    "switch": "bd84000a1172389ebf4ea7ac060318617e2f302d460ae0cfcb93de71c18b34df",
    "nm-hook": "d978c040ceae39b87a068bda439ba1077fa0ba60e5b36c220c96cbd59004db23",
}
LIMIT = 64 * 1024

def read(path):
    with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise OSError("not an ordinary file")
        return file.read(LIMIT + 1)

files = {}
signal.alarm(10)  # Ends the setup if a read hangs.
for name, expected in SUMS.items():
    try:
        files[name] = read(os.path.join(sys.argv[1], name))
    except OSError:
        files[name] = b""
    if len(files[name]) > LIMIT or hashlib.sha256(files[name]).hexdigest() != expected:
        sys.exit(f"{name}: FAILED, nothing was installed")
signal.alarm(0)

with tempfile.TemporaryDirectory(prefix="print-share-setup-", dir="/tmp") as stage:
    for name, data in files.items():
        with open(os.path.join(stage, name), "wb") as file:
            file.write(data)
    done = subprocess.run(["/usr/bin/python3", "-I", os.path.join(stage, "helper.py"), "install"])
sys.exit(done.returncode)
SETUP
```

It reads the three root files into memory, accepting only small ordinary files, and compares them with the checksums above. Only if all match does it write what it read to a folder only root can open, and install from there. It prints nothing when it succeeds. If one says `FAILED`, nothing is installed: run `omarchy plugin update xdn27.print-share` and try again with the command from this page.

The widget never runs files from the plugin folder as root. When an update changes the root part, the widget asks you to run the setup again.

## Use

1. Click the printer icon in the bar and turn it on. Your password is asked for only when you change **Start automatically**.
2. On a phone on the same WiFi, open a photo or document, choose Print, and pick the printer.

Good to know:

- Moving to another WiFi turns sharing off.
- While sharing, the computer does not sleep from being idle. Closing the lid still follows your own settings.
- It shares over IPv4 only.

## Security

Turn it on only on a WiFi where you trust the people.

- Port 631 is opened in ufw only on the WiFi interface and only for its subnet. CUPS listens only on that address, besides localhost.
- Only the shared printer, its jobs and icons are reachable. The CUPS home and admin pages are refused.
- Anyone on that WiFi can print. CUPS trusts the user name a phone sends, so they could also cancel someone else's print.
- The root part is installed only by the setup command, from content whose checksums were verified first. The widget runs only those installed, root-owned programs as root.
- After the setup, a polkit rule lets your account, while logged in at this computer, run one root-owned program without a password. It can only turn sharing on or off and resume the queue. Any program running as you could do the same.

### What it changes on the system

Everything is created only after you run the setup command or turn sharing on:

- one block marked `omarchy-print-server` in `/etc/cups/cupsd.conf`, checked with `cupsd -t` and taken out again when sharing is off
- one ufw rule for port 631, only while sharing
- `/usr/local/lib/omarchy-print-server/` and `/var/lib/omarchy-print-server/`
- `/etc/polkit-1/rules.d/49-omarchy-print-server.rules`
- `/etc/NetworkManager/dispatcher.d/90-omarchy-print-server` and its link in `pre-up.d/`

## Update

```bash
omarchy plugin update xdn27.print-share
```

## Remove

Run the first command before removing the plugin. It turns sharing off and removes everything listed above. Skip it if you never ran the setup.

```bash
sudo /usr/local/lib/omarchy-print-server/helper.py uninstall
omarchy plugin remove xdn27.print-share
```

## Tests

```bash
./run-tests
```

They use fake commands and never touch the real CUPS, ufw or `/etc`.

## License

MIT
