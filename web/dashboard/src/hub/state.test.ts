import { expect, test } from "vitest"
import type { BrowserInfo, SetupDone, SetupForm } from "../protocol/admin"
import { type Flow, type HubState, initial, reduce } from "./state"

const SAFARI: BrowserInfo = {
  id: 1,
  name: "Safari on macOS",
  paired: "2026-12-20T13:00:00Z",
  seen: null,
  you: true,
}
const PHONE: BrowserInfo = { ...SAFARI, id: 2, name: "Chrome on Android", you: false }
const FLOW: Flow = { id: "1", plugin: "tuya", node: "mac", step: null }
const DONE: SetupDone = { kind: "done", text: "Linked", table: [] }

test("each listing replaces its own", () => {
  const nodes = [{ name: "mac", online: true, since: null }]
  const state = reduce(initial, { kind: "report", report: { type: "nodes", nodes } })
  expect(state.nodes).toEqual(nodes)
  expect(state.setups).toBeNull()
})

test("a step reaches only its own flow", () => {
  const started = reduce(initial, { kind: "start", flow: FLOW })
  const elsewhere = reduce(started, {
    kind: "report",
    report: { type: "setup_end", flow: "2", step: DONE },
  })
  expect(elsewhere.flow?.step).toBeNull()
  const ended = reduce(started, {
    kind: "report",
    report: { type: "setup_end", flow: "1", step: DONE },
  })
  expect(ended.flow?.step).toEqual(DONE)
})

test("an answer waits for the next step", () => {
  const field = { name: "code", label: "Code", hint: null, secret: false, choices: [] }
  const form: SetupForm = { kind: "form", text: null, values: [], link: null, fields: [field] }
  const asked: HubState = { ...initial, flow: { ...FLOW, step: form } }
  expect(reduce(asked, { kind: "answered" }).flow?.step).toBeNull()
})

test("a new browser closes the invite and is named", () => {
  const listed = reduce(initial, {
    kind: "report",
    report: { type: "browsers", browsers: [SAFARI] },
  })
  const inviting = reduce(listed, {
    kind: "report",
    report: { type: "pairing", code: "4F9A-2KQX", within: 600 },
  })
  expect(inviting.invite).toEqual({ code: "4F9A-2KQX", within: 600, before: [1] })
  const seenAgain = reduce(inviting, {
    kind: "report",
    report: { type: "browsers", browsers: [{ ...SAFARI, seen: "2026-12-20T14:00:00Z" }] },
  })
  expect(seenAgain.invite).not.toBeNull()
  const joined = reduce(inviting, {
    kind: "report",
    report: { type: "browsers", browsers: [SAFARI, PHONE] },
  })
  expect([joined.invite, joined.joined]).toEqual([null, "Chrome on Android"])
})

test("a dropped connection fails the flow under way, not one that ended", () => {
  const running = reduce(initial, { kind: "start", flow: FLOW })
  expect(reduce(running, { kind: "dropped", why: "dropped" }).flow?.step).toEqual({
    kind: "failed",
    text: "dropped",
  })
  const ended: HubState = { ...initial, flow: { ...FLOW, step: DONE } }
  expect(reduce(ended, { kind: "dropped", why: "dropped" }).flow?.step).toEqual(DONE)
})
