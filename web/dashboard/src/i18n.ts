const en = {
  hub: "Home",
  unpaired: "This browser isn't paired with Felix yet.",
  howToPair: "On the hub's machine, run",
  thenOpen: "and open the link it prints.",
}

export type Strings = typeof en

const ru: Strings = {
  hub: "Дом",
  unpaired: "Этот браузер ещё не связан с Felix.",
  howToPair: "На машине хаба запустите",
  thenOpen: "и откройте ссылку, которую она напечатает.",
}

export function strings(language: string): Strings {
  return language.toLowerCase().startsWith("ru") ? ru : en
}

export const t = strings(navigator.language)
