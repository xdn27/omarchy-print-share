const test = require("node:test")
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const vm = require("node:vm")

const dir = path.join(__dirname, "..")
const read = (file) => fs.readFileSync(path.join(dir, file), "utf8")
const context = {}
vm.runInNewContext(read("Model.js").replace(/^\.pragma library$/m, ""), context)
const plain = (value) => JSON.parse(JSON.stringify(value))
const call = (name, ...args) => plain(context[name](...args))

const status = (over) => ({ enabled: true, printer: "P", queue: "P_1", condition: "ready", autostart: false, installed: false, jobs: [], ...over })
const job = (id, title) => ({ id, title, state: "waiting" })

test("nothing is announced on the first reading", () => {
  assert.deepEqual(call("events", null, status({ condition: "problem", jobs: [job(1, "a")] })), [])
})

test("each unseen job is announced once", () => {
  const next = status({ jobs: [job(1, "a"), job(2, "b"), job(3, "c")] })
  assert.deepEqual(call("events", status({ jobs: [job(1, "a")] }), next),
    [{ kind: "new-job", title: "b" }, { kind: "new-job", title: "c" }])
  assert.deepEqual(call("events", next, next), [])
})

test("a problem is announced when it starts", () => {
  for (const condition of ["problem", "disconnected", "paused"]) {
    assert.deepEqual(call("events", status(), status({ condition })), [{ kind: condition, title: "P" }])
    assert.deepEqual(call("events", status({ condition }), status({ condition })), [])
  }
})

test("sharing that stops by itself is announced", () => {
  assert.deepEqual(call("events", status(), status({ enabled: false })), [{ kind: "stopped", title: "P" }])
})

test("nothing else is announced while sharing is off", () => {
  const off = { enabled: false }
  assert.deepEqual(call("events", status(off), status({ ...off, condition: "disconnected", jobs: [job(1, "a")] })), [])
})

test("toggle outcomes", () => {
  assert.equal(context.toggleOutcome(0, ""), "ok")
  assert.equal(context.toggleOutcome(126, "Error executing command"), "cancelled")
  assert.equal(context.toggleOutcome(127, "Not authorized"), "failed")
  assert.equal(context.toggleOutcome(1, "no-wifi\n"), "no-wifi")
  assert.equal(context.toggleOutcome(1, "no-printer\n"), "no-printer")
  assert.equal(context.toggleOutcome(1, "failed: ufw: boom"), "failed")
})

test("bad status text gives safe defaults", () => {
  for (const text of ["", "{", "null", "[]", '{"jobs": 3}']) {
    const parsed = call("parse", text)
    assert.equal(parsed.condition, "unavailable")
    assert.equal(parsed.enabled, false)
    assert.deepEqual(parsed.jobs, [])
  }
  assert.deepEqual(call("parse", JSON.stringify(status({ jobs: [job(7, "x")] }))), status({ jobs: [job(7, "x")] }))
})

test("markup in a title is neutralized for notifications", () => {
  assert.equal(context.escapeMarkup('<img src="x">&'), "&lt;img src=\"x\"&gt;&amp;")
})

test("languages have the same strings, and every string used exists", () => {
  const en = JSON.parse(read("i18n/en.json"))
  assert.deepEqual(Object.keys(JSON.parse(read("i18n/id.json"))).sort(), Object.keys(en).sort())
  const source = read("BarWidget.qml") + read("Service.qml")
  for (const [, key] of source.matchAll(/strings\.tn?\("([^"]+)"[,)]/g)) assert.ok(key in en, key)
  for (const c of ["ready", "printing", "disconnected", "problem", "paused", "no-printer", "unavailable"]) assert.ok("condition." + c in en)
  for (const e of ["no-wifi", "no-printer", "failed", "setup"]) assert.ok("error." + e in en)
  for (const n of ["new-job", "problem", "paused", "disconnected", "stopped"]) assert.ok("notify." + n in en && "notify." + n + ".body" in en)
})
