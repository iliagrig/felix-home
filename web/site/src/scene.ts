// The hero's house plays its requests by itself, silently, while it's on screen; a click on one
// plays it aloud. Requests are read from the page: docs/architecture/site.md#the-scene.

import { cue } from "./cues"

type Mood = "idle" | "sleep" | "listen" | "think" | "speak"
type Ring = "listen" | "think" | "speak"
type Stage = "hear" | "understand" | "act" | "speak"

interface Turn {
  id: string
  say: string
  answer: string
  by: string
  plugin?: string
  change?: string
}

interface Request {
  item: HTMLLIElement
  button: HTMLButtonElement
  room: string
  lang: string
  name: string
  turns: Turn[]
}

interface Playing {
  auto: boolean
  request?: Request
  controller: AbortController
}

/** What a run throws when it's stopped: a click on another request, the scene scrolled away. */
class Stopped extends Error {}

const MOODS: Mood[] = ["idle", "sleep", "listen", "think", "speak"]
/** After a click's request ends, the house goes back to playing by itself. */
const RESUME_MS = 6000

const hero = document.querySelector<HTMLElement>(".hero")
const stage = hero?.querySelector<HTMLElement>(".stage")
const svg = stage?.querySelector<SVGSVGElement>(".scene")
if (hero && stage && svg) start(hero, stage, svg)

function start(hero: HTMLElement, stage: HTMLElement, scene: SVGSVGElement) {
  const asked = stage.querySelector<HTMLElement>(".bubble.you")
  const answered = stage.querySelector<HTMLElement>(".bubble.felix")
  const live = hero.querySelector<HTMLElement>(".transcript")
  const spot = scene.querySelector<SVGGElement>(".cat-spot")
  const pop = scene.querySelector<SVGGElement>(".cat-pop")
  const cat = scene.querySelector<SVGGElement>(".cat-box")
  const sound = hero.querySelector<HTMLButtonElement>('[data-control="sound"]')
  const pause = hero.querySelector<HTMLButtonElement>('[data-control="pause"]')
  const clock = scene.querySelector(".clock-text")
  const timer = scene.querySelector(".timer-text")
  const timerRing = scene.querySelector<SVGCircleElement>(".timer-ring")
  if (!asked || !answered || !live || !spot || !pop || !cat || !sound || !pause) return

  const reduced = matchMedia("(prefers-reduced-motion: reduce)")
  const room = (id: string) => scene.querySelector<SVGGElement>(`.room.${id}`)
  const plugs = [...scene.querySelectorAll<SVGTextElement>(".step .stage-plug")]
  const idlePlugs = plugs.map((plug) => plug.textContent)
  const requests = [...hero.querySelectorAll<HTMLLIElement>(".requests > li")].flatMap(read)

  // Sound: one context, made on the first click that asks for it.
  let context: AudioContext | undefined
  const loaded = new Map<string, Promise<AudioBuffer | undefined>>()
  const sources = new Set<AudioBufferSourceNode>()
  const cues = new Map<"up" | "down", AudioBuffer>()

  function load(url: string): Promise<AudioBuffer | undefined> {
    const audio = context
    if (!audio) return Promise.resolve(undefined)
    let buffer = loaded.get(url)
    if (!buffer) {
      buffer = fetch(url)
        .then((response) => (response.ok ? response.arrayBuffer() : Promise.reject()))
        .then((data) => audio.decodeAudioData(data))
        .catch(() => undefined)
      loaded.set(url, buffer)
    }
    return buffer
  }

  function sounds(buffer: AudioBuffer, from = 0, seconds?: number) {
    if (!context) return
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)
    source.start(0, from, seconds)
    sources.add(source)
    source.addEventListener("ended", () => sources.delete(source))
  }

  function hush() {
    for (const source of sources) source.stop()
    sources.clear()
  }

  function chime(kind: "up" | "down") {
    if (!context) return
    let buffer = cues.get(kind)
    if (!buffer) {
      buffer = cue(context, kind)
      cues.set(kind, buffer)
    }
    sounds(buffer)
  }

  /** Says a line word by word: aloud when given a recording, else as long as it would take. */
  async function line(
    text: string,
    url: string | undefined,
    show: (text: string) => void,
    signal: AbortSignal,
  ) {
    const buffer = url ? await load(url) : undefined
    if (signal.aborted) throw new Stopped()
    let seconds = 0.3 + text.length * 0.062
    if (buffer) {
      const [from, length] = trim(buffer)
      seconds = length
      sounds(buffer, from, length)
    }
    const words = text.split(" ")
    const total = text.length + words.length
    for (const [i, word] of words.entries()) {
      show(words.slice(0, i + 1).join(" "))
      await sleep((seconds * 1000 * (word.length + 1)) / total, signal)
    }
  }

  // The house.

  function ring(id: string, state?: Ring) {
    const node = room(id)?.querySelector(".node")
    node?.classList.remove("listen", "think", "speak")
    if (state) node?.classList.add(state)
  }

  function flow(id: string, way?: "down" | "up") {
    const wire = scene.querySelector(`.wire.${id}`)
    wire?.classList.remove("down", "up")
    if (way) wire?.classList.add(way)
  }

  function hub(on?: Stage, plugin?: string) {
    for (const step of scene.querySelectorAll<SVGGElement>(".step")) {
      step.classList.toggle("on", step.dataset.stage === on)
      if (step.dataset.stage === on && plugin) {
        const text = step.querySelector(".stage-plug")
        if (text) text.textContent = plugin
      }
    }
  }

  function mood(name: Mood) {
    cat?.classList.remove(...MOODS)
    cat?.classList.add(name)
  }

  async function go(id: string, signal: AbortSignal) {
    if (!spot || !pop || spot.dataset.room === id) return
    pop.classList.add("away")
    await sleep(reduced.matches ? 0 : 260, signal)
    spot.classList.remove(`at-${spot.dataset.room}`)
    spot.classList.add(`at-${id}`)
    spot.dataset.room = id
    pop.classList.remove("away")
    await sleep(reduced.matches ? 0 : 300, signal)
  }

  /** What's said, in the sky over the house: the asker's on the left, Felix's on the right. */
  function speech(bubble: HTMLElement | null, text: string, label?: string) {
    if (!bubble) return
    if (label) bubble.dataset.label = label
    bubble.textContent = text
    bubble.classList.add("shown")
  }

  function quiet() {
    asked?.classList.remove("shown")
    answered?.classList.remove("shown")
  }

  let timerEnd = 0
  let ticking: number | undefined

  function tick() {
    const left = Math.max(0, timerEnd - Date.now())
    const seconds = Math.ceil(left / 1000)
    if (timer)
      timer.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`
    timerRing?.style.setProperty("stroke-dashoffset", String(100 - left / 6000))
    if (!left) window.clearInterval(ticking)
  }

  function change(name?: string) {
    if (name === "light-off") room("kitchen")?.classList.remove("lit")
    if (name === "light-on") room("kitchen")?.classList.add("lit")
    if (name === "music") room("living")?.classList.add("music")
    if (name === "rain") room("study")?.classList.add("rain")
    if (name === "alarm") {
      room("bedroom")?.classList.add("alarm")
      if (clock) clock.textContent = "07:00"
    }
    if (name === "timer") {
      timerEnd = Date.now() + 600_000
      room("kitchen")?.classList.add("timer")
      tick()
      window.clearInterval(ticking)
      ticking = window.setInterval(tick, 1000)
    }
  }

  /** The house as it was: the loop starts over from here. */
  function reset() {
    for (const each of scene.querySelectorAll(".room")) {
      each.classList.add("lit")
      each.classList.remove("music", "timer", "alarm", "rain")
    }
    window.clearInterval(ticking)
    if (clock) clock.textContent = "--:--"
    if (timer) timer.textContent = "--:--"
    timerRing?.style.removeProperty("stroke-dashoffset")
  }

  // A request, as the node and the hub go through it: docs/architecture/site.md#the-scene.
  async function run(request: Request, user: boolean, aloud: boolean, signal: AbortSignal) {
    const { room: id, lang, name, turns } = request
    const file = (name: string) => `/voice/${lang}/${name}.mp3`
    const url = (name: string) => (aloud ? file(name) : undefined)
    if (aloud) for (const name of lines(request)) void load(file(name))
    request.item.classList.add("now")
    if (user) request.button.setAttribute("aria-pressed", "true")
    const call = `${name},`
    try {
      await go(id, signal)
      mood("idle")
      await line(call, url("felix"), (text) => speech(asked, text), signal)
      ring(id, "listen")
      mood("listen")
      if (aloud) chime("up")
      await sleep(350, signal)
      for (const [i, turn] of turns.entries()) {
        const said = (text: string) => (i === 0 ? `${call} ${text}` : text)
        flow(id, "down")
        hub("hear")
        if (i > 0) quiet()
        await line(turn.say, url(`${turn.id}-say`), (text) => speech(asked, said(text)), signal)
        flow(id)
        hub("understand", turn.by === "agent" ? stage?.dataset.agent : stage?.dataset.intents)
        ring(id, "think")
        mood("think")
        await sleep(turn.by === "agent" ? 1100 : 500, signal)
        if (turn.plugin) {
          hub("act", turn.plugin)
          await sleep(350, signal)
          change(turn.change)
          await sleep(450, signal)
        }
        hub("speak")
        flow(id, "up")
        ring(id, "speak")
        mood("speak")
        if (user && live)
          live.textContent = `${asked?.dataset.label}: ${said(turn.say)}. ${name}: ${turn.answer}`
        await line(turn.answer, url(turn.id), (text) => speech(answered, text, name), signal)
        flow(id)
        hub()
        ring(id, "listen")
        mood("listen")
        // The window for a follow-up without the name, shortened: the real one is 8 s.
        await sleep(i < turns.length - 1 ? 700 : 1500, signal)
      }
      quiet()
      ring(id)
      mood("idle")
      if (aloud) chime("down")
      await sleep(500, signal)
    } finally {
      hush()
      quiet()
      flow(id)
      hub()
      plugs.forEach((plug, i) => {
        plug.textContent = idlePlugs[i] ?? ""
      })
      ring(id)
      pop?.classList.remove("away")
      if (cat?.classList.contains("sleep") === false) mood("idle")
      request.item.classList.remove("now")
      request.button.setAttribute("aria-pressed", "false")
    }
  }

  // Who plays: the loop, or a click. One at a time, each waiting for the last to clean up.
  let playing: Playing | undefined
  let task = Promise.resolve()
  let next = 0
  let first = true
  let visible = false
  let resume: number | undefined

  function begin(me: Playing, job: (signal: AbortSignal) => Promise<void>) {
    playing?.controller.abort()
    playing = me
    task = task.then(async () => {
      if (me.controller.signal.aborted) return
      try {
        await job(me.controller.signal)
      } catch (error) {
        if (!(error instanceof Stopped)) console.error(error)
      } finally {
        if (playing === me) {
          playing = undefined
          if (me.request) next = (requests.indexOf(me.request) + 1) % requests.length
          if (!me.auto) resume = window.setTimeout(loop, RESUME_MS)
        }
      }
    })
  }

  function loop() {
    window.clearTimeout(resume)
    const paused = pause?.getAttribute("aria-pressed") === "true"
    if (playing || paused || !visible || document.hidden || !requests.length) return
    begin({ auto: true, controller: new AbortController() }, async (signal) => {
      for (;;) {
        await sleep(first ? 1800 : 1000, signal)
        first = false
        const request = requests[next]
        if (!request) return
        await run(request, false, false, signal)
        next = (next + 1) % requests.length
        if (next === 0) {
          // Back to the start: the cat goes back to its sofa, and the house to how it was.
          await sleep(1500, signal)
          await go("living", signal)
          mood("sleep")
          reset()
        }
      }
    })
  }

  function halt() {
    if (!playing?.auto) return
    playing.controller.abort()
    playing = undefined
  }

  for (const request of requests) {
    request.button.addEventListener("click", () => {
      window.clearTimeout(resume)
      if (playing && !playing.auto && playing.request === request) {
        playing.controller.abort()
        playing = undefined
        resume = window.setTimeout(loop, RESUME_MS)
        return
      }
      const aloud = sound?.getAttribute("aria-pressed") === "true"
      if (aloud) {
        context ??= new AudioContext()
        void context.resume()
      }
      begin({ auto: false, request, controller: new AbortController() }, (signal) =>
        run(request, true, aloud, signal),
      )
    })
  }

  sound.addEventListener("click", () => {
    const on = sound.getAttribute("aria-pressed") !== "true"
    sound.setAttribute("aria-pressed", String(on))
    if (!on) hush()
  })

  pause.addEventListener("click", () => {
    const paused = pause.getAttribute("aria-pressed") !== "true"
    pause.setAttribute("aria-pressed", String(paused))
    if (paused) {
      window.clearTimeout(resume)
      halt()
    } else loop()
  })

  // Plays only while seen: off screen or in a hidden tab, the loop stops where it is.
  new IntersectionObserver(
    ([entry]) => {
      visible = entry?.isIntersecting ?? false
      if (visible) loop()
      else halt()
    },
    { threshold: 0.35 },
  ).observe(stage)
  document.addEventListener("visibilitychange", () => (document.hidden ? halt() : loop()))
}

function read(item: HTMLLIElement): Request[] {
  const button = item.querySelector("button")
  if (!button) return []
  const turns = [...item.querySelectorAll<HTMLElement>(".turn")].map((turn) => ({
    id: turn.dataset.id ?? "",
    say: turn.querySelector(".words")?.textContent ?? "",
    answer: turn.querySelector(".answer")?.textContent ?? "",
    by: turn.dataset.by ?? "intents",
    plugin: turn.dataset.plugin,
    change: turn.dataset.change,
  }))
  const { room = "", lang = "en", name = "" } = item.dataset
  return [{ item, button, room, lang, name, turns }]
}

/** The recordings a request plays, in public/voice/{lang}/: scripts/voice.ts. */
function lines(request: Request): string[] {
  return ["felix", ...request.turns.flatMap((turn) => [`${turn.id}-say`, turn.id])]
}

/** Where the voice starts and how long it lasts, without the silence around it. */
function trim(buffer: AudioBuffer): [number, number] {
  const samples = buffer.getChannelData(0)
  const loud = (i: number) => Math.abs(samples[i] ?? 0) > 0.01
  let from = 0
  let to = samples.length - 1
  while (from < to && !loud(from)) from++
  while (to > from && !loud(to)) to--
  const pad = 0.05 * buffer.sampleRate
  from = Math.max(0, from - pad)
  to = Math.min(samples.length, to + pad)
  return [from / buffer.sampleRate, (to - from) / buffer.sampleRate]
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) return reject(new Stopped())
    const stop = () => {
      window.clearTimeout(timer)
      reject(new Stopped())
    }
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", stop)
      resolve()
    }, ms)
    signal.addEventListener("abort", stop, { once: true })
  })
}
