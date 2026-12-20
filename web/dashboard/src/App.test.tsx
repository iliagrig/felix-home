import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { Suspense } from "react"
import { afterEach, expect, test, vi } from "vitest"
import { App } from "./App"
import type { Paired } from "./hub/pair"
import type { Link, Socket } from "./hub/useHub"
import type { AdminReport, AdminRequest, BrowserInfo } from "./protocol/admin"

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

class FakeSocket implements Socket {
  onopen: Socket["onopen"] = null
  onmessage: Socket["onmessage"] = null
  onclose: Socket["onclose"] = null
  sent: AdminRequest[] = []

  send(data: string) {
    this.sent.push(JSON.parse(data))
  }

  close() {}

  open() {
    act(() => this.onopen?.(new Event("open")))
  }

  report(...reports: AdminReport[]) {
    for (const report of reports) {
      act(() => this.onmessage?.(new MessageEvent("message", { data: JSON.stringify(report) })))
    }
  }

  async drop(code = 1006) {
    await act(async () => this.onclose?.(new CloseEvent("close", { code })))
  }
}

/** A hub the page reaches, or not, and each socket the page opened. */
function fakeHub(reachable = true) {
  const sockets: FakeSocket[] = []
  const link: Link = {
    open() {
      const socket = new FakeSocket()
      sockets.push(socket)
      return socket
    },
    reachable: async () => reachable,
  }
  /** The `index`th socket the page opened. */
  const socket = (index: number) => {
    const opened = sockets[index]
    if (!opened) throw new Error(`the page opened ${sockets.length} sockets`)
    return opened
  }
  return { link, sockets, socket }
}

async function show(link: Link, paired: Paired = "none") {
  const pairing = Promise.resolve(paired)
  await act(async () => {
    render(
      <Suspense>
        <App pairing={pairing} link={link} />
      </Suspense>,
    )
  })
}

const SAFARI: BrowserInfo = {
  id: 1,
  name: "Safari on macOS",
  paired: "2026-12-20T13:00:00Z",
  seen: null,
  you: true,
}
const PHONE: BrowserInfo = { ...SAFARI, id: 2, name: "Chrome on Android", you: false }

async function home(): Promise<FakeSocket> {
  const { link, socket: opened } = fakeHub()
  await show(link)
  const socket = opened(0)
  socket.open()
  socket.report(
    {
      type: "nodes",
      nodes: [
        { name: "kitchen", online: false, since: "2026-12-20T13:05:00Z" },
        { name: "mac", online: true, since: "2026-12-20T13:00:00Z" },
      ],
    },
    {
      type: "setups",
      setups: [
        { plugin: "tuya", node: "mac", status: "9 devices", online: true },
        { plugin: "spotify", node: null, status: null, online: true },
      ],
    },
    { type: "browsers", browsers: [SAFARI, PHONE] },
  )
  return socket
}

/** The flow the page just started. */
function started(socket: FakeSocket): string {
  const start = socket.sent.at(-1)
  if (start?.type !== "setup_start") throw new Error(`the page sent ${start?.type}`)
  return start.flow
}

test("the home lists the rooms, plugins and browsers the hub reports", async () => {
  await home()
  expect(screen.getByText("mac").nextSibling?.textContent).toBe("Felix is here")
  expect(screen.getByText("kitchen").nextSibling?.textContent).toMatch(/^asleep since /)
  expect(screen.getByText("9 devices")).toBeTruthy()
  expect(screen.getByText("not set up")).toBeTruthy()
  expect(screen.getByText("this one").parentElement?.textContent).toBe("Safari on macOSthis one")
  expect(screen.queryByRole("status")).toBeNull()
})

test("a plugin's flow is walked in a dialog, answer by answer", async () => {
  const socket = await home()
  fireEvent.click(screen.getByRole("button", { name: "Set up" }))
  expect(socket.sent.at(-1)).toMatchObject({ type: "setup_start", plugin: "spotify", node: null })
  const flow = started(socket)
  const writeText = vi.fn(async () => {})
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true })
  socket.report({
    type: "setup_step",
    flow,
    step: {
      kind: "form",
      text: "Paste the code",
      values: [{ label: "Redirect URI", value: "http://127.0.0.1:8765/setup/callback" }],
      link: null,
      fields: [{ name: "code", label: "Code", hint: null, secret: false, choices: [] }],
    },
  })
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Copy" })))
  expect(writeText).toHaveBeenCalledWith("http://127.0.0.1:8765/setup/callback")
  expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy()
  fireEvent.change(screen.getByLabelText("Code"), { target: { value: " ab12cd " } })
  fireEvent.click(screen.getByRole("button", { name: "Continue" }))
  expect(socket.sent.at(-1)).toEqual({ type: "setup_answer", flow, values: { code: "ab12cd" } })
  expect(screen.getByText("Waiting for Felix…")).toBeTruthy()
  socket.report({
    type: "setup_end",
    flow,
    step: { kind: "done", text: "Linked", table: [["Lamp", "Kitchen"]] },
  })
  expect(screen.getByText("Lamp")).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "Done" }))
  expect(screen.queryByRole("dialog")).toBeNull()
})

test("a wait shows its QR and a login, never a script's link", async () => {
  const socket = await home()
  fireEvent.click(screen.getByRole("button", { name: "Set up again" }))
  const flow = started(socket)
  const wait = { kind: "wait", qr: null, within: 300, login: true } as const
  socket.report({
    type: "setup_step",
    flow,
    step: { ...wait, text: "Log in", link: "https://accounts.example/authorize" },
  })
  expect(screen.getByText(/Log in within 5 minutes/)).toBeTruthy()
  const login = screen.getByRole("link", { name: "Log in" })
  expect(login.getAttribute("href")).toBe("https://accounts.example/authorize")
  socket.report({
    type: "setup_step",
    flow,
    step: { ...wait, text: "Scan", qr: "tuyaSmart--qrLogin?token=1", link: "javascript:alert(1)" },
  })
  expect(screen.getByRole("img", { name: "Scan" })).toBeTruthy()
  expect(screen.queryByRole("link")).toBeNull()
})

test("cancelling a flow tells the hub", async () => {
  const socket = await home()
  fireEvent.click(screen.getByRole("button", { name: "Set up" }))
  const flow = started(socket)
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
  expect(socket.sent.at(-1)).toEqual({ type: "setup_cancel", flow })
  expect(screen.queryByRole("dialog")).toBeNull()
})

test("another browser is added by a QR, and the dialog says when it paired", async () => {
  const socket = await home()
  fireEvent.click(screen.getByRole("button", { name: "Add a browser" }))
  expect(socket.sent.at(-1)).toEqual({ type: "pair_start" })
  socket.report({ type: "pairing", code: "4F9A-2KQX", within: 600 })
  expect(screen.getByText(`${location.origin}/#pair=4F9A-2KQX`)).toBeTruthy()
  expect(screen.getByText(/within 10 minutes/)).toBeTruthy()
  const tablet = { ...PHONE, id: 3, name: "Firefox on Linux" }
  socket.report({ type: "browsers", browsers: [SAFARI, PHONE, tablet] })
  expect(screen.getByText("Firefox on Linux paired.")).toBeTruthy()
})

test("a browser is removed once the person confirms", async () => {
  const socket = await home()
  const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true)
  const remove = screen.getByRole("button", { name: "Remove: Chrome on Android" })
  fireEvent.click(remove)
  fireEvent.click(remove)
  expect(confirm).toHaveBeenCalledWith("Remove Chrome on Android? It will need pairing again.")
  expect(socket.sent.filter((r) => r.type === "browser_remove")).toEqual([
    { type: "browser_remove", id: 2 },
  ])
})

test.each([
  ["none", "This browser isn't paired with Felix yet."],
  ["gone", "This link was used or expired."],
] as const)("a browser the hub refuses, paired %s, is told how to pair", async (paired, said) => {
  const { link, socket } = fakeHub(true)
  await show(link, paired)
  await socket(0).drop()
  expect(screen.getByText(said)).toBeTruthy()
  expect(screen.getByText("felix dashboard")).toBeTruthy()
})

test("a removed browser is told how to pair again", async () => {
  const socket = await home()
  await socket.drop(1008)
  expect(screen.getByText("This browser isn't paired with Felix yet.")).toBeTruthy()
})

test("while the hub is gone, the page says so and tries again", async () => {
  vi.useFakeTimers()
  const { link, sockets, socket } = fakeHub(false)
  await show(link)
  await socket(0).drop()
  expect(screen.getByRole("status").textContent).toBe("Felix isn't answering: reconnecting…")
  act(() => vi.advanceTimersByTime(1000))
  expect(sockets).toHaveLength(2)
  socket(1).open()
  expect(screen.queryByRole("status")).toBeNull()
})

test("a flow under way fails when the connection drops", async () => {
  const socket = await home()
  fireEvent.click(screen.getByRole("button", { name: "Set up" }))
  await socket.drop()
  expect(screen.getByText("The connection to Felix dropped: start again.")).toBeTruthy()
})
