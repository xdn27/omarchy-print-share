.pragma library

var ALERTS = ["problem", "disconnected", "paused"]

function parse(text) {
  var value = null
  try { value = JSON.parse(text) } catch (e) {}
  if (!value || !Array.isArray(value.jobs))
    return { enabled: false, printer: "", queue: "", condition: "unavailable", autostart: false, installed: false, jobs: [] }
  return {
    enabled: value.enabled === true,
    printer: String(value.printer || ""),
    queue: String(value.queue || ""),
    condition: String(value.condition || "unavailable"),
    autostart: value.autostart === true,
    installed: value.installed === true,
    jobs: value.jobs
  }
}

// What changed between two readings that the owner should hear about.
function events(previous, next) {
  if (!previous || !previous.enabled) return []
  if (!next.enabled) return [{ kind: "stopped", title: next.printer }]
  var known = previous.jobs.map(function(job) { return job.id })
  var found = next.jobs
    .filter(function(job) { return known.indexOf(job.id) === -1 })
    .map(function(job) { return { kind: "new-job", title: job.title } })
  if (ALERTS.indexOf(next.condition) !== -1 && next.condition !== previous.condition)
    found.push({ kind: next.condition, title: next.printer })
  return found
}

// pkexec exits 126 when the password dialog is dismissed.
function toggleOutcome(exitCode, stderr) {
  if (exitCode === 0) return "ok"
  if (exitCode === 126) return "cancelled"
  var message = String(stderr).trim()
  return message === "no-wifi" || message === "no-printer" ? message : "failed"
}

function escapeMarkup(text) {
  return String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
}
