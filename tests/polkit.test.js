const test = require("node:test")
const assert = require("node:assert/strict")
const { execFileSync, spawnSync } = require("node:child_process")
const path = require("node:path")
const vm = require("node:vm")

const LIBRARY = "/usr/local/lib/omarchy-print-server"
const text = execFileSync("python3", ["-c",
  "from support import load; print(load('helper').polkit_rule('alice'))"], { cwd: __dirname, encoding: "utf8" })
let rule
vm.runInNewContext(text, { polkit: { addRule: (f) => { rule = f }, Result: { YES: "yes" } } })

function ask(over = {}) {
  const o = { id: "org.freedesktop.policykit.exec", program: `${LIBRARY}/switch`, target: "root",
    user: "alice", active: true, local: true, ...over }
  const details = { program: o.program, user: o.target }
  return rule({ id: o.id, lookup: (key) => details[key] }, { user: o.user, active: o.active, local: o.local })
}

test("only the owner's switch needs no password", () => {
  assert.equal(ask(), "yes")
  for (const over of [{ user: "someone" }, { active: false }, { local: false }, { target: "other" },
    { id: "org.freedesktop.systemd1.manage-units" }, { program: "/usr/bin/python3" },
    { program: `${LIBRARY}/helper.py` }]) assert.notEqual(ask(over), "yes", JSON.stringify(over))
})

test("the switch refuses everything but the everyday actions", () => {
  for (const args of [[], ["autostart-on"], ["autostart-off"], ["install"], ["uninstall"], ["sync", "up", "wlan0", "x"],
    ["enable", "P", "extra"], ["enable P"]])
    assert.equal(spawnSync(path.join(__dirname, "../bin/switch"), args).status, 2, args.join(" "))
})
