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

## Use

1. Click the printer icon in the bar and turn it on. Your password is asked for the first time, after an update to the root part, and when you change **Start automatically**.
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
- After the first password, a polkit rule lets your account, while logged in at this computer, run one root-owned program without a password. It can only turn sharing on or off and resume the queue. Any program running as you could do the same.

### What it changes on the system

Everything is created only after you enter your password:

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

Run the first command before removing the plugin. It turns sharing off and removes everything listed above.

```bash
sudo ~/.config/omarchy/plugins/xdn27.print-share/bin/helper.py uninstall
omarchy plugin remove xdn27.print-share
```

## Tests

```bash
./run-tests
```

They use fake commands and never touch the real CUPS, ufw or `/etc`.

## License

MIT
