// Every text on the site, in both languages: `ru` has to match `en` field for field, or `astro check` fails.

export type Lang = "en" | "ru"
export type Room = "bedroom" | "study" | "kitchen" | "living"
export type Stage = "hear" | "understand" | "act" | "speak"
/** What a command changes in the scene: a class on its room. */
export type Change = "light-off" | "light-on" | "music" | "timer" | "alarm" | "rain"

export const REPO = "https://github.com/iliagrig/felix-home"
const DOCS = `${REPO}/blob/main`

/** One phrase and Felix's answer. scripts/voice.ts records them into public/voice/{lang}/:
 * the asker's `say` as {id}-say.mp3, Felix's `answer` as {id}.mp3. */
export interface Turn {
  id: string
  say: string
  answer: string
  /** The fast path matched it in ~2 ms, or the agent took it. */
  by: "intents" | "agent"
  /** The plugin that acted, and what changed: none when the agent answers by itself. */
  act?: { plugin: string; change: Change }
}

/** A request the scene plays: the first turn starts with the name, the rest are follow-ups. */
export interface Request {
  id: string
  room: Room
  turns: Turn[]
}

export const requests: Record<Lang, Request[]> = {
  en: [
    {
      id: "light",
      room: "kitchen",
      turns: [
        {
          id: "light-off",
          say: "turn off the kitchen light",
          answer: "Done, the kitchen light is off.",
          by: "intents",
          act: { plugin: "devices · Tuya", change: "light-off" },
        },
        {
          id: "light-on",
          say: "Actually, turn it back on",
          answer: "It’s back on.",
          by: "agent",
          act: { plugin: "devices · Tuya", change: "light-on" },
        },
      ],
    },
    {
      id: "jazz",
      room: "living",
      turns: [
        {
          id: "jazz",
          say: "play some jazz",
          answer: "Playing jazz in the living room.",
          by: "agent",
          act: { plugin: "music · Spotify", change: "music" },
        },
      ],
    },
    {
      id: "timer",
      room: "kitchen",
      turns: [
        {
          id: "timer",
          say: "set a timer for ten minutes",
          answer: "Timer set for 10 minutes.",
          by: "intents",
          act: { plugin: "timers", change: "timer" },
        },
      ],
    },
    {
      id: "alarm",
      room: "bedroom",
      turns: [
        {
          id: "alarm",
          say: "wake me up tomorrow at 7 am",
          answer: "Alarm set for tomorrow at 7:00 AM.",
          by: "intents",
          act: { plugin: "alarms", change: "alarm" },
        },
      ],
    },
    {
      id: "weather",
      room: "study",
      turns: [
        {
          id: "weather",
          say: "what’s the weather in Vienna?",
          answer: "Vienna: it’s 9°C, overcast, 85% chance of precipitation.",
          by: "intents",
          act: { plugin: "weather", change: "rain" },
        },
      ],
    },
    {
      id: "tolstoy",
      room: "study",
      turns: [
        {
          id: "tolstoy",
          say: "who wrote War and Peace?",
          answer: "Leo Tolstoy wrote War and Peace.",
          by: "agent",
        },
      ],
    },
  ],
  ru: [
    {
      id: "light",
      room: "kitchen",
      turns: [
        {
          id: "light-off",
          say: "выключи свет на кухне",
          answer: "Готово, свет на кухне выключен.",
          by: "intents",
          act: { plugin: "devices · Tuya", change: "light-off" },
        },
        {
          id: "light-on",
          say: "Хотя нет, включи обратно",
          answer: "Свет на кухне снова горит.",
          by: "agent",
          act: { plugin: "devices · Tuya", change: "light-on" },
        },
      ],
    },
    {
      id: "jazz",
      room: "living",
      turns: [
        {
          id: "jazz",
          say: "поставь джаз",
          answer: "Включаю джаз в гостиной.",
          by: "agent",
          act: { plugin: "music · Spotify", change: "music" },
        },
      ],
    },
    {
      id: "timer",
      room: "kitchen",
      turns: [
        {
          id: "timer",
          say: "поставь таймер на десять минут",
          answer: "Засекаю 10 минут.",
          by: "intents",
          act: { plugin: "timers", change: "timer" },
        },
      ],
    },
    {
      id: "alarm",
      room: "bedroom",
      turns: [
        {
          id: "alarm",
          say: "разбуди меня завтра в 7 утра",
          answer: "Будильник на завтра, 07:00.",
          by: "intents",
          act: { plugin: "alarms", change: "alarm" },
        },
      ],
    },
    {
      id: "weather",
      room: "study",
      turns: [
        {
          id: "weather",
          say: "какая погода в Вене?",
          answer: "Вена: сейчас 9 °C, пасмурно, вероятность осадков 85%.",
          by: "intents",
          act: { plugin: "weather", change: "rain" },
        },
      ],
    },
    {
      id: "tolstoy",
      room: "study",
      turns: [
        {
          id: "tolstoy",
          say: "кто написал «Войну и мир»?",
          answer: "Роман «Война и мир» написал Лев Толстой.",
          by: "agent",
        },
      ],
    },
  ],
}

/** The page's requests, but one asked in the other language: Felix answers in the asker's. */
export function heard(lang: Lang): (Request & { lang: Lang })[] {
  const other: Lang = lang === "en" ? "ru" : "en"
  return requests[lang].map((request) =>
    request.id === "tolstoy"
      ? { ...(requests[other].find((r) => r.id === "tolstoy") ?? request), lang: other }
      : { ...request, lang },
  )
}

interface Item {
  name: string
  text: string
}

interface StoryStep extends Item {
  /** What it costs, where there's a number to show. */
  figure?: string
}

interface Plug {
  name: string
  does: string
}

interface Skill {
  name: string
  say: string
  /** The plugin it acts through, if any. */
  via?: string
}

interface StartStep extends Item {
  command: string
  link: string
  href: string
}

export interface Strings {
  title: string
  description: string
  language: string
  /** Felix's name as it's said: the wake word. */
  name: string
  nav: { how: string; plugins: string; start: string }
  hero: {
    title: string
    lead: string
    pick: string
    sound: string
    pause: string
    followUp: string
    you: string
  }
  scene: {
    label: string
    hub: string
    rooms: Record<Room, string>
    stages: Record<Stage, string>
    intents: string
    agent: string
    idle: Record<Stage, string>
  }
  how: { title: string; lead: string; path: Item[]; steps: StoryStep[] }
  plugins: {
    title: string
    lead: string
    hear: Plug[]
    understand: Plug[]
    skills: Skill[]
    speak: Plug[]
    yours: string
    code: string
    write: string
  }
  why: { title: string; points: Item[] }
  start: { title: string; lead: string; steps: StartStep[]; copy: string; copied: string }
}

const en: Strings = {
  title: "Felix Home: a voice assistant you run yourself",
  description:
    "Say “Felix” in any room: it turns off the lights, plays music, sets timers and answers in about a second. Open source, in English and Russian, on a hub you run.",
  language: "English",
  name: "Felix",
  nav: { how: "How it works", plugins: "Plugins", start: "Start" },
  hero: {
    title: "Say “Felix”, and your home answers",
    lead: "A voice assistant you run yourself. It hears you in any room, does what you ask through plugins, and answers there in about a second.",
    pick: "Pick a request to hear it",
    sound: "Sound",
    pause: "Pause",
    followUp: "a follow-up, without the name",
    you: "You",
  },
  scene: {
    label: "A house in cross-section: four rooms with a node each, and the hub in the cellar",
    hub: "Hub",
    rooms: { bedroom: "Bedroom", study: "Study", kitchen: "Kitchen", living: "Living room" },
    stages: { hear: "Hear", understand: "Understand", act: "Act", speak: "Speak" },
    intents: "intents · 2 ms",
    agent: "agent · Claude",
    idle: { hear: "Gladia", understand: "intents, agent", act: "plugins", speak: "ElevenLabs" },
  },
  how: {
    title: "How it works",
    lead: "One path, from the room to the hub and back.",
    path: [
      { name: "Node", text: "its name, the pause" },
      { name: "Hear", text: "speech to text" },
      { name: "Understand", text: "intents, or the agent" },
      { name: "Act", text: "skills, devices, music" },
      { name: "Speak", text: "back to the room" },
    ],
    steps: [
      {
        name: "It waits for its name",
        text: "The node in the room listens for “Felix” by itself. Until it hears it, nothing leaves the room.",
      },
      {
        name: "It hears as you speak",
        text: "Your words stream to the hub and become text on the way. A pause ends the phrase.",
      },
      {
        name: "It understands by meaning",
        text: "Everyday phrases are matched on the hub in milliseconds. The rest goes to an AI agent, which uses the same skills as tools.",
        figure: "~2 ms",
      },
      {
        name: "Plugins do it",
        text: "A timer starts, a lamp goes off, a song plays. Plugins return data; Felix picks the words.",
      },
      {
        name: "It answers in your room",
        text: "The answer streams back while it’s spoken. Then Felix listens a few seconds more for a follow-up.",
        figure: "~1 s",
      },
    ],
  },
  plugins: {
    title: "Everything is a plugin",
    lead: "Each part of the path is a socket. Swap a provider, or add a skill.",
    hear: [
      { name: "livekit", does: "the wake word" },
      { name: "Silero", does: "when you stop" },
      { name: "Gladia", does: "speech to text" },
      { name: "Lingua", does: "which language" },
    ],
    understand: [
      { name: "fastembed", does: "intents, on the hub" },
      { name: "Anthropic", does: "the agent, on Claude" },
    ],
    skills: [
      { name: "clock", say: "What time is it in Tokyo?" },
      { name: "timers", say: "Set a timer for ten minutes" },
      { name: "alarms", say: "Wake me up at 7" },
      { name: "weather", say: "Will it rain on Friday?" },
      { name: "calculator", say: "What’s 15% of 2400?" },
      { name: "devices", say: "Turn off the lights", via: "Tuya" },
      { name: "music", say: "Play some jazz", via: "Spotify" },
    ],
    speak: [{ name: "ElevenLabs", does: "text to speech" }],
    yours: "Yours",
    code: "A skill is a function, and the phrases that call it.",
    write: "Write a plugin",
  },
  why: {
    title: "Why Felix",
    points: [
      {
        name: "Yours",
        text: "Runs on a laptop, a home server or a VPS. You choose the speech and AI providers.",
      },
      { name: "Fast", text: "About a second from your last word to its first sound." },
      {
        name: "Smart",
        text: "What the skills don’t cover, an AI agent answers, for about $0.0001.",
      },
      { name: "Conversational", text: "Ask a follow-up without saying “Felix” again." },
      { name: "Room-aware", text: "A timer rings in the room that set it." },
      {
        name: "Bilingual",
        text: "English and Russian. A new language is added once, for every skill.",
      },
      { name: "Open", text: "AGPL-3.0; the plugin API is Apache-2.0." },
    ],
  },
  start: {
    title: "Start",
    lead: "Needs uv. Voice needs Gladia and ElevenLabs keys in .env, the agent an Anthropic key.",
    copy: "Copy",
    copied: "Copied",
    steps: [
      {
        name: "Get it",
        text: "Text chat works without keys.",
        command: "git clone https://github.com/iliagrig/felix-home && cd felix-home && uv sync",
        link: "Try it",
        href: `${DOCS}/README.md#try-it`,
      },
      {
        name: "Run the hub",
        text: "On your laptop, or in Docker on a server.",
        command: "uv run felix hub",
        link: "Run the hub in Docker",
        href: `${DOCS}/docs/guides/cloud-hub.md`,
      },
      {
        name: "Put a node in a room",
        text: "A Mac with its microphone. Then say “Felix”.",
        command: "uv run felix-node",
        link: "Join a node to a server",
        href: `${DOCS}/docs/guides/cloud-hub.md#join-a-node`,
      },
    ],
  },
}

const ru: Strings = {
  title: "Felix Home: голосовой ассистент, который вы запускаете сами",
  description:
    "Скажите «Феликс» в любой комнате: он выключит свет, поставит музыку, засечёт время и ответит примерно за секунду. Открытый код, русский и английский, на вашем хабе.",
  language: "Русский",
  name: "Феликс",
  nav: { how: "Как устроен", plugins: "Плагины", start: "Начать" },
  hero: {
    title: "Скажите «Феликс», и дом ответит",
    lead: "Голосовой ассистент, который вы запускаете сами. Слышит в любой комнате, делает что просят через плагины и отвечает там же примерно за секунду.",
    pick: "Нажмите на фразу, чтобы услышать",
    sound: "Звук",
    pause: "Пауза",
    followUp: "переспрос, без имени",
    you: "Вы",
  },
  scene: {
    label: "Дом в разрезе: четыре комнаты с узлом в каждой и хаб в подвале",
    hub: "Хаб",
    rooms: { bedroom: "Спальня", study: "Кабинет", kitchen: "Кухня", living: "Гостиная" },
    stages: { hear: "Слышит", understand: "Понимает", act: "Делает", speak: "Говорит" },
    intents: "интенты · 2 мс",
    agent: "агент · Claude",
    idle: { hear: "Gladia", understand: "интенты, агент", act: "плагины", speak: "ElevenLabs" },
  },
  how: {
    title: "Как это устроено",
    lead: "Один путь: из комнаты в хаб и обратно.",
    path: [
      { name: "Узел", text: "имя, пауза" },
      { name: "Слышит", text: "речь в текст" },
      { name: "Понимает", text: "интенты или агент" },
      { name: "Делает", text: "навыки, устройства, музыка" },
      { name: "Говорит", text: "обратно в комнату" },
    ],
    steps: [
      {
        name: "Ждёт своего имени",
        text: "Узел в комнате сам слушает, не прозвучит ли «Феликс». Пока не прозвучит, ничего из комнаты не уходит.",
      },
      {
        name: "Слышит, пока вы говорите",
        text: "Слова идут в хаб потоком и по пути становятся текстом. Пауза заканчивает фразу.",
      },
      {
        name: "Понимает по смыслу",
        text: "Обычные фразы хаб узнаёт за миллисекунды. Остальное берёт ИИ-агент, и навыки у него те же.",
        figure: "~2 мс",
      },
      {
        name: "Делают плагины",
        text: "Запускается таймер, гаснет лампа, играет песня. Плагины возвращают данные, слова подбирает Феликс.",
      },
      {
        name: "Отвечает в вашей комнате",
        text: "Ответ идёт обратно, пока звучит. Потом Феликс ещё несколько секунд слушает, не переспросите ли.",
        figure: "~1 с",
      },
    ],
  },
  plugins: {
    title: "Всё — плагины",
    lead: "Каждая часть пути — разъём. Смените провайдера или добавьте навык.",
    hear: [
      { name: "livekit", does: "имя «Феликс»" },
      { name: "Silero", does: "конец фразы" },
      { name: "Gladia", does: "речь в текст" },
      { name: "Lingua", does: "какой язык" },
    ],
    understand: [
      { name: "fastembed", does: "интенты, на хабе" },
      { name: "Anthropic", does: "агент на Claude" },
    ],
    skills: [
      { name: "clock", say: "Который час в Токио?" },
      { name: "timers", say: "Поставь таймер на десять минут" },
      { name: "alarms", say: "Разбуди меня в 7" },
      { name: "weather", say: "Пойдёт ли завтра снег?" },
      { name: "calculator", say: "Сколько будет 15% от 2400?" },
      { name: "devices", say: "Выключи свет", via: "Tuya" },
      { name: "music", say: "Поставь джаз", via: "Spotify" },
    ],
    speak: [{ name: "ElevenLabs", does: "текст в речь" }],
    yours: "Ваш",
    code: "Навык — это функция и фразы, которые её вызывают.",
    write: "Написать плагин",
  },
  why: {
    title: "Почему Феликс",
    points: [
      {
        name: "Ваш",
        text: "Работает на ноутбуке, домашнем сервере или VPS. Провайдеров речи и ИИ выбираете вы.",
      },
      { name: "Быстрый", text: "Около секунды от вашего последнего слова до его первого звука." },
      { name: "Умный", text: "Чего не умеют навыки, ответит ИИ-агент, примерно за $0.0001." },
      { name: "Помнит разговор", text: "Можно переспросить, не говоря «Феликс» снова." },
      { name: "Знает комнаты", text: "Таймер звенит в той комнате, где его поставили." },
      {
        name: "Двуязычный",
        text: "Русский и английский. Новый язык добавляется один раз, сразу для всех навыков.",
      },
      { name: "Открытый", text: "AGPL-3.0; API плагинов — Apache-2.0." },
    ],
  },
  start: {
    title: "Начать",
    lead: "Нужен uv. Для голоса — ключи Gladia и ElevenLabs в .env, для агента — Anthropic. Инструкции пока на английском.",
    copy: "Копировать",
    copied: "Скопировано",
    steps: [
      {
        name: "Скачайте",
        text: "Текстовый чат работает без ключей.",
        command: "git clone https://github.com/iliagrig/felix-home && cd felix-home && uv sync",
        link: "Попробовать",
        href: `${DOCS}/README.md#try-it`,
      },
      {
        name: "Запустите хаб",
        text: "На ноутбуке или в Docker на сервере.",
        command: "uv run felix hub",
        link: "Хаб в Docker",
        href: `${DOCS}/docs/guides/cloud-hub.md`,
      },
      {
        name: "Поставьте узел в комнату",
        text: "Mac с его микрофоном. И скажите «Феликс».",
        command: "uv run felix-node",
        link: "Подключить узел к серверу",
        href: `${DOCS}/docs/guides/cloud-hub.md#join-a-node`,
      },
    ],
  },
}

export const strings: Record<Lang, Strings> = { en, ru }

export const home: Record<Lang, string> = { en: "/", ru: "/ru/" }
