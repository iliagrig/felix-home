import { expect, test } from "vitest"
import { when } from "./time"

const NOW = new Date("2026-12-20T15:00:00Z")

test("a moment today shows its time in the browser's zone", () => {
  expect(when("2026-12-20T13:05:00Z", "en-GB", NOW, "Europe/Vienna")).toBe("14:05")
})

test("another day shows the day too", () => {
  expect(when("2026-12-18T13:05:00Z", "ru", NOW, "Europe/Vienna")).toBe("18 дек., 14:05")
})

test("a 12-hour clock has no leading zero", () => {
  expect(when("2026-12-20T07:05:00Z", "en-US", NOW, "UTC")).toBe("7:05 AM")
})
