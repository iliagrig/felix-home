import { expect, test } from "vitest"
import { strings } from "./i18n"

test("a Russian browser reads Russian, any other English", () => {
  expect(strings("ru-RU").hub).toBe("Дом")
  expect(strings("de-AT").hub).toBe("Home")
})
