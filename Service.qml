import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons as Commons
import "Model.js" as Model
import "ServiceLink.js" as ServiceLink

Scope {
  id: root

  property var shell: null
  readonly property string pluginDir: decodeURIComponent(String(Qt.resolvedUrl(".")).replace(/^file:\/\//, ""))

  property var status: Model.parse("")
  // The last reading CUPS answered, which the next one is compared with.
  property var baseline: null
  property int openCards: 0
  property string error: ""
  readonly property bool busy: toggle.running
  // A reading that overlaps a toggle may describe the time before it.
  property bool readingIsStale: false

  function refresh() {
    if (!reader.running) reader.running = true
  }

  function setEnabled(on) { runHelper(on ? "enable" : "disable") }
  function setAutostart(on) { runHelper(on ? "autostart-on" : "autostart-off") }
  function resume() { runHelper("resume") }

  function runHelper(action) {
    if (toggle.running) return
    // Until the owner has run the setup, only turning things off is offered.
    if (!root.status.installed && action !== "disable" && action !== "autostart-off") return
    root.error = ""
    // Only root-owned programs run as root, never the plugin's own files: any
    // program running as the owner could have changed those.
    var library = "/usr/local/lib/omarchy-print-server/"
    // The switch asks for no password.
    var program = library + (action.indexOf("autostart") === 0 ? "helper.py" : "switch")
    toggle.command = ["pkexec"].concat(program, [action], root.status.queue === "" ? [] : [root.status.queue])
    toggle.running = true
  }

  function cancel(jobId) {
    if (canceller.running) return
    canceller.command = ["/usr/bin/python3", "-I", root.pluginDir + "bin/status.py", "cancel", String(jobId)]
    canceller.running = true
  }

  function cardOpened() {
    root.openCards++
    refresh()
  }

  function cardClosed() {
    root.openCards = Math.max(0, root.openCards - 1)
  }

  function send(headline, body) {
    Quickshell.execDetached(["omarchy-notification-send", "-g", "󰐪", headline, body])
  }

  function read(text) {
    if (root.readingIsStale) {
      root.readingIsStale = false
      Qt.callLater(root.refresh)
      return
    }
    var next = Model.parse(text)
    // The owner turning it off is not news, and neither is the restart it causes.
    if (!root.busy) {
      Model.events(root.baseline, next).forEach(function(event) {
        root.send(strings.t("notify." + event.kind),
                  strings.t("notify." + event.kind + ".body").replace("%1", function() { return Model.escapeMarkup(event.title) }))
      })
      if (next.condition !== "unavailable" || !next.enabled) root.baseline = next
    }
    root.status = next
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Process {
    id: reader
    command: ["/usr/bin/python3", "-I", root.pluginDir + "bin/status.py"]
    stdout: StdioCollector { onStreamFinished: root.read(text) }
  }

  Process {
    id: toggle
    stderr: StdioCollector { id: toggleErrors }
    onExited: function(exitCode) {
      var outcome = Model.toggleOutcome(exitCode, toggleErrors.text)
      root.baseline = null
      root.readingIsStale = reader.running
      if (outcome !== "ok" && outcome !== "cancelled") {
        console.warn("print share:", toggleErrors.text.trim())
        root.error = outcome
        // The password dialog has closed the card by now.
        root.send(strings.t("title"), strings.t("error." + outcome))
      }
      Qt.callLater(root.refresh)
    }
  }

  Process {
    id: canceller
    onExited: root.refresh()
  }

  // Omarchy only locks when idle, but logind can be set to suspend.
  Process {
    running: root.status.enabled
    command: ["systemd-inhibit", "--what=idle", "--who=Print Share", "--why=Sharing printer", "sleep", "infinity"]
  }

  Timer {
    // Slower while off: only waiting for autostart to reach its WiFi.
    interval: root.status.enabled || root.openCards > 0 ? 5000 : 30000
    repeat: true
    running: root.status.enabled || root.openCards > 0 || root.status.autostart
    onTriggered: root.refresh()
  }

  Component.onCompleted: {
    ServiceLink.register(root)
    refresh()
  }
  Component.onDestruction: ServiceLink.unregister(root)
}
