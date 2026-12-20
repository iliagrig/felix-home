const en = {
  hub: "Home",
  connecting: "Connecting to Felix…",
  gone: "Felix isn't answering: reconnecting…",
  dropped: "The connection to Felix dropped: start again.",
  unpaired: "This browser isn't paired with Felix yet.",
  pairGone: "This link was used or expired.",
  pairFailed: "Felix couldn't pair this browser: open the link again.",
  howToPair: "On the hub's machine, run {cmd} and open the link it prints.",
  rooms: "Rooms",
  noRooms: "No rooms yet: {cmd} adds one.",
  online: "online",
  asleep: "asleep",
  asleepSince: "asleep since {time}",
  plugins: "Plugins",
  noPlugins: "Nothing to set up: no enabled plugin has a setup flow.",
  onHub: "on the hub",
  onNode: "on {node}",
  notSetUp: "not set up",
  offline: "offline",
  setUp: "Set up",
  setUpAgain: "Set up again",
  browsers: "Browsers",
  thisOne: "this one",
  paired: "paired {time}",
  remove: "Remove",
  removeOther: "Remove {name}? It will need pairing again.",
  removeThis: "Remove this browser? Only felix dashboard brings it back.",
  addBrowser: "Add a browser",
  inviteHow:
    "Scan it with the phone's camera, or open the link in the other browser, within {within}:",
  joined: "{name} paired.",
  close: "Close",
  settingUp: "Setting up {plugin}",
  waiting: "Waiting for Felix…",
  next: "Continue",
  cancel: "Cancel",
  choose: "Choose…",
  open: "Open",
  copy: "Copy",
  copied: "Copied",
  logIn: "Log in",
  paste: "Or paste the address your browser ended on:",
  send: "Send",
  done: "Done",
  tryAgain: "Try again",
}

export type Strings = typeof en

const ru: Strings = {
  hub: "Дом",
  connecting: "Подключаюсь к Felix…",
  gone: "Felix не отвечает: переподключаюсь…",
  dropped: "Связь с Felix прервалась: начните заново.",
  unpaired: "Этот браузер ещё не связан с Felix.",
  pairGone: "Эта ссылка уже использована или устарела.",
  pairFailed: "Felix не смог связать этот браузер: откройте ссылку ещё раз.",
  howToPair: "На машине хаба запустите {cmd} и откройте ссылку, которую она напечатает.",
  rooms: "Комнаты",
  noRooms: "Комнат пока нет: {cmd} добавит первую.",
  online: "в сети",
  asleep: "спит",
  asleepSince: "спит с {time}",
  plugins: "Плагины",
  noPlugins: "Настраивать нечего: ни у одного включённого плагина нет настройки.",
  onHub: "на хабе",
  onNode: "на {node}",
  notSetUp: "не настроен",
  offline: "не в сети",
  setUp: "Настроить",
  setUpAgain: "Настроить заново",
  browsers: "Браузеры",
  thisOne: "этот",
  paired: "связан {time}",
  remove: "Убрать",
  removeOther: "Убрать {name}? Его придётся связать заново.",
  removeThis: "Убрать этот браузер? Вернёт его только felix dashboard.",
  addBrowser: "Добавить браузер",
  inviteHow:
    "Отсканируйте камерой телефона или откройте ссылку в другом браузере в течение {within}:",
  joined: "{name}: связан.",
  close: "Закрыть",
  settingUp: "Настройка {plugin}",
  waiting: "Жду Felix…",
  next: "Далее",
  cancel: "Отмена",
  choose: "Выберите…",
  open: "Открыть",
  copy: "Скопировать",
  copied: "Скопировано",
  logIn: "Войти",
  paste: "Или вставьте адрес, на котором остановился браузер:",
  send: "Отправить",
  done: "Готово",
  tryAgain: "Ещё раз",
}

export function strings(language: string): Strings {
  return language.toLowerCase().startsWith("ru") ? ru : en
}

export const language = navigator.language.toLowerCase().startsWith("ru") ? "ru" : "en"
export const t = strings(language)

/** `text` with each `{name}` replaced. */
export function fill(text: string, values: Record<string, string>): string {
  return text.replace(/\{(\w+)\}/g, (whole, name: string) => values[name] ?? whole)
}

/** Seconds as the language says them: «10 minutes», «10 минут». */
export function duration(seconds: number, lang: string = language): string {
  const [amount, unit] = seconds >= 60 ? [Math.round(seconds / 60), "minute"] : [seconds, "second"]
  return new Intl.NumberFormat(lang, { style: "unit", unit, unitDisplay: "long" }).format(amount)
}
