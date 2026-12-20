import { expect, test, vi } from "vitest"
import { pair, pairingCode } from "./pair"

test("the code comes from the page's fragment", () => {
  expect(pairingCode("#pair=7KQ2-M9XD")).toBe("7KQ2-M9XD")
  expect(pairingCode("")).toBeNull()
  expect(pairingCode("#other=1")).toBeNull()
})

test("the code goes in a header, never in the address", async () => {
  const fetcher = vi.fn(async () => new Response(null, { status: 204 }))
  expect(await pair("7KQ2-M9XD", fetcher)).toBe("paired")
  expect(fetcher).toHaveBeenCalledWith("/pair", {
    headers: { "X-Felix-Pair": "7KQ2-M9XD" },
    cache: "no-store",
    credentials: "same-origin",
  })
})

test.each([
  [401, "gone"],
  [503, "failed"],
] as const)("a %i means the code is %s", async (status, paired) => {
  expect(await pair("7KQ2-M9XD", async () => new Response("", { status }))).toBe(paired)
})

test("a hub that doesn't answer fails the pairing", async () => {
  expect(
    await pair("7KQ2-M9XD", async () => {
      throw new TypeError("Failed to fetch")
    }),
  ).toBe("failed")
})
