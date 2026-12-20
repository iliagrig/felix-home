// Every text on the site, in both languages: `ru` has to match `en` field for field, or `astro check` fails.

export type Lang = "en" | "ru"

export const REPO = "https://github.com/iliagrig/felix-home"
const DOCS = `${REPO}/blob/main`

/** A real exchange from `felix chat`; scripts/voice.ts records `answer` into public/voice/{lang}/{id}.mp3. */
export interface Exchange {
  id: string
  say: string
  answer: string
}

export const exchanges: Record<Lang, Exchange[]> = {
  en: [
    { id: "tokyo", say: "What time is it in Tokyo?", answer: "It's 6:52 AM in Tokyo." },
    { id: "timer", say: "Set a timer for ten minutes", answer: "Timer set for 10 minutes." },
    { id: "left", say: "How much time is left?", answer: "10 minutes left." },
    {
      id: "alarm",
      say: "Wake me up tomorrow at 7 am",
      answer: "Alarm set for tomorrow at 7:00 AM.",
    },
    { id: "tolstoy", say: "Who wrote War and Peace?", answer: "Leo Tolstoy wrote War and Peace." },
    {
      id: "weather",
      say: "What's the weather in Vienna?",
      answer: "Vienna: it's 9°C, overcast, 85% chance of precipitation.",
    },
  ],
  ru: [
    { id: "tokyo", say: "Который час в Токио?", answer: "Токио: 06:52." },
    { id: "timer", say: "Поставь таймер на десять минут", answer: "Засекаю 10 минут." },
    { id: "left", say: "Сколько осталось?", answer: "Ещё 10 минут." },
    { id: "alarm", say: "Разбуди меня завтра в 7 утра", answer: "Будильник на завтра, 07:00." },
    {
      id: "tolstoy",
      say: "Кто написал «Войну и мир»?",
      answer: "Роман «Война и мир» написал Лев Толстой.",
    },
    {
      id: "weather",
      say: "Какая погода в Вене?",
      answer: "Вена: сейчас 9 °C, пасмурно, вероятность осадков 85%.",
    },
  ],
}

interface Item {
  name: string
  text: string
}

interface Room {
  name: string
  presence: string
  lit: boolean
}

interface Skill {
  name: string
  say: string
  /** The service it goes through, if any. */
  via?: string
}

interface Step extends Item {
  link: string
  href: string
}

export interface Strings {
  title: string
  description: string
  language: string
  hero: { title: string; lead: string; start: string }
  listen: { title: string; lead: string; play: string }
  why: { title: string; points: Item[] }
  how: { title: string; rooms: Room[]; steps: Item[] }
  does: { title: string; skills: Skill[] }
  start: { title: string; lead: string; steps: Step[] }
}

const en: Strings = {
  title: "Felix Home: a voice assistant you run yourself",
  description:
    "Say “Felix” in any room and ask for a timer, the weather or a song. Open source, in English and Russian, on a hub you run.",
  language: "English",
  hero: {
    title: "A voice assistant you run yourself",
    lead: "Say “Felix” in any room, then ask for a timer, the weather or a song. Felix answers in about a second, in the language you asked in.",
    start: "Get started",
  },
  listen: {
    title: "Hear it answer",
    lead: "Real answers from Felix, in its own voice.",
    play: "Play Felix’s answer",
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
      {
        name: "Open",
        text: "Speech, AI, skills and devices are plugins. AGPL-3.0; the plugin API is Apache-2.0.",
      },
    ],
  },
  how: {
    title: "How it works",
    rooms: [
      { name: "kitchen", presence: "Felix is here", lit: true },
      { name: "bedroom", presence: "Felix is here", lit: true },
      { name: "hall", presence: "asleep", lit: false },
    ],
    steps: [
      {
        name: "Rooms hear",
        text: "A node in each room waits for “Felix” and sends on what you say.",
      },
      {
        name: "The hub understands",
        text: "Speech becomes text. The hub matches everyday phrases in milliseconds; the agent takes the rest.",
      },
      {
        name: "Skills act",
        text: "A timer starts or a lamp comes on, and Felix answers in the room you spoke in.",
      },
    ],
  },
  does: {
    title: "What it does",
    skills: [
      { name: "Time and dates", say: "What time is it in Tokyo?" },
      { name: "Timers", say: "Set a timer for ten minutes" },
      { name: "Alarms", say: "Wake me up at 7" },
      { name: "Weather", say: "Will it rain on Friday?" },
      { name: "Calculator", say: "What’s 15 percent of 2400?" },
      {
        name: "Lights and plugs",
        say: "Turn off the lights in the kitchen",
        via: "Tuya, Smart Life",
      },
      { name: "Music", say: "Play some jazz", via: "Spotify" },
      { name: "Anything else", say: "Who wrote War and Peace?", via: "the agent, on Claude" },
    ],
  },
  start: {
    title: "Start",
    lead: "Three steps.",
    steps: [
      {
        name: "Run the hub",
        text: "In Docker on a server, or on your laptop. Speech needs Gladia and ElevenLabs keys; the agent an Anthropic key.",
        link: "Run the hub in Docker",
        href: `${DOCS}/docs/guides/cloud-hub.md`,
      },
      {
        name: "Put a node in a room",
        text: "A Mac with its microphone today; a Raspberry Pi with a speakerphone is next.",
        link: "Try it on a Mac",
        href: `${DOCS}/README.md#try-it`,
      },
      {
        name: "Say “Felix”",
        text: "And ask. To teach Felix something new, write a plugin.",
        link: "Write a plugin",
        href: `${DOCS}/docs/guides/write-a-plugin.md`,
      },
    ],
  },
}

const ru: Strings = {
  title: "Felix Home: голосовой ассистент, который вы запускаете сами",
  description:
    "Скажите «Феликс» в любой комнате и попросите таймер, погоду или песню. Открытый код, русский и английский, на вашем хабе.",
  language: "Русский",
  hero: {
    title: "Голосовой ассистент, который вы запускаете сами",
    lead: "Скажите «Феликс» в любой комнате и попросите таймер, погоду или песню. Феликс ответит примерно за секунду, на том языке, на котором вы спросили.",
    start: "Начать",
  },
  listen: {
    title: "Послушайте",
    lead: "Настоящие ответы Феликса, его голосом.",
    play: "Послушать ответ Феликса",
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
      {
        name: "Открытый",
        text: "Речь, ИИ, навыки и устройства — плагины. AGPL-3.0; API плагинов — Apache-2.0.",
      },
    ],
  },
  how: {
    title: "Как это устроено",
    rooms: [
      { name: "кухня", presence: "Феликс здесь", lit: true },
      { name: "спальня", presence: "Феликс здесь", lit: true },
      { name: "прихожая", presence: "спит", lit: false },
    ],
    steps: [
      {
        name: "Комнаты слышат",
        text: "Узел в каждой комнате ждёт «Феликс» и передаёт вашу фразу.",
      },
      {
        name: "Хаб понимает",
        text: "Речь становится текстом. Обычные фразы хаб узнаёт за миллисекунды, остальное берёт агент.",
      },
      {
        name: "Навыки действуют",
        text: "Запускается таймер или загорается лампа, и Феликс отвечает в той комнате, где вы говорили.",
      },
    ],
  },
  does: {
    title: "Что он умеет",
    skills: [
      { name: "Время и даты", say: "Который час в Токио?" },
      { name: "Таймеры", say: "Поставь таймер на десять минут" },
      { name: "Будильники", say: "Разбуди меня в 7" },
      { name: "Погода", say: "Пойдёт ли завтра снег?" },
      { name: "Калькулятор", say: "Сколько будет 15 процентов от 2400?" },
      { name: "Свет и розетки", say: "Выключи свет на кухне", via: "Tuya, Smart Life" },
      { name: "Музыка", say: "Поставь джаз", via: "Spotify" },
      { name: "Всё остальное", say: "Кто написал «Войну и мир»?", via: "агент на Claude" },
    ],
  },
  start: {
    title: "Начать",
    lead: "Три шага. Инструкции пока на английском.",
    steps: [
      {
        name: "Запустите хаб",
        text: "В Docker на сервере или на ноутбуке. Для речи нужны ключи Gladia и ElevenLabs, для агента — Anthropic.",
        link: "Хаб в Docker",
        href: `${DOCS}/docs/guides/cloud-hub.md`,
      },
      {
        name: "Поставьте узел в комнату",
        text: "Сегодня это Mac с его микрофоном; следующим будет Raspberry Pi со спикерфоном.",
        link: "Попробовать на Mac",
        href: `${DOCS}/README.md#try-it`,
      },
      {
        name: "Скажите «Феликс»",
        text: "И спросите. Чтобы научить Феликса новому, напишите плагин.",
        link: "Написать плагин",
        href: `${DOCS}/docs/guides/write-a-plugin.md`,
      },
    ],
  },
}

export const strings: Record<Lang, Strings> = { en, ru }

export const home: Record<Lang, string> = { en: "/", ru: "/ru/" }
