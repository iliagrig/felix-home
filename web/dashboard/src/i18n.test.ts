import { expect, test } from "vitest"
import { duration, fill, strings } from "./i18n"

test("a Russian browser reads Russian, any other English", () => {
  expect(strings("ru-RU").rooms).toBe("Комнаты")
  expect(strings("de-AT").rooms).toBe("Rooms")
})

test("both languages have every string, with the same placeholders", () => {
  const holes = (text: string) => text.match(/\{\w+\}/g)?.sort() ?? []
  const [en, ru] = [strings("en"), strings("ru")]
  for (const key of Object.keys(en) as (keyof typeof en)[]) {
    expect(holes(ru[key]), key).toEqual(holes(en[key]))
  }
})

test("a string's placeholders are filled, unknown ones kept", () => {
  expect(fill("on {node}, {nope}", { node: "mac" })).toBe("on mac, {nope}")
})

test("a duration reads as the language says it", () => {
  expect(duration(600, "en")).toBe("10 minutes")
  expect(duration(600, "ru")).toBe("10 минут")
  expect(duration(45, "en")).toBe("45 seconds")
})
