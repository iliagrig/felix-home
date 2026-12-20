// The hero's house plays its requests by itself while it's on screen; a click plays the one
// clicked. Requests are read from the page: docs/architecture/site.md#the-scene.

import { Bubble } from "./chat"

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

interface Scenario {
  item: HTMLLIElement
  button: HTMLButtonElement
  room: string
  name: string
  turns: Turn[]
}

interface Playing {
  auto: boolean
  request?: Scenario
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
  const you = stage.querySelector<HTMLElement>(".bubble.you")
  const felix = stage.querySelector<HTMLElement>(".bubble.felix")
  const live = hero.querySelector<HTMLElement>(".transcript")
  const spot = scene.querySelector<SVGGElement>(".cat-spot")
  const pop = scene.querySelector<SVGGElement>(".cat-pop")
  const cat = scene.querySelector<SVGGElement>(".cat-box")
  const pause = hero.querySelector<HTMLButtonElement>('[data-control="pause"]')
  const clock = scene.querySelector(".clock-text")
  const timer = scene.querySelector(".timer-text")
  const timerRing = scene.querySelector<SVGCircleElement>(".timer-ring")
  if (!you || !felix || !live || !spot || !pop || !cat || !pause) return

  const reduced = matchMedia("(prefers-reduced-motion: reduce)")
  const asked = new Bubble(you, reduced)
  const answered = new Bubble(felix, reduced)
  const room = (id: string) => scene.querySelector<SVGGElement>(`.room.${id}`)
  const plugs = [...scene.querySelectorAll<SVGTextElement>(".step .stage-plug")]
  const idlePlugs = plugs.map((plug) => plug.textContent)
  const requests = [...hero.querySelectorAll<HTMLLIElement>(".requests > li")].flatMap(read)

  /** Says a line into a bubble word by word, about as fast as it would be spoken. */
  async function line(bubble: Bubble, text: string, signal: AbortSignal) {
    const seconds = 0.3 + text.length * 0.062
    const words = text.split(" ")
    const total = text.length + words.length
    for (const word of words) {
      bubble.word(word)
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

  /** The exchange is over: both bubbles float off, the asker's first. */
  async function quiet() {
    const gone = asked.close()
    await new Promise((resolve) => window.setTimeout(resolve, reduced.matches ? 0 : 90))
    await Promise.all([gone, answered.close()])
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
  async function run(request: Scenario, user: boolean, signal: AbortSignal) {
    const { room: id, name, turns } = request
    request.item.classList.add("now")
    if (user) request.button.setAttribute("aria-pressed", "true")
    const call = `${name},`
    try {
      await go(id, signal)
      mood("idle")
      asked.open()
      asked.wave(true)
      await line(asked, call, signal)
      ring(id, "listen")
      mood("listen")
      await sleep(350, signal)
      for (const [i, turn] of turns.entries()) {
        if (i > 0) {
          await quiet()
          asked.open()
          asked.wave(true)
        }
        flow(id, "down")
        hub("hear")
        await line(asked, turn.say, signal)
        asked.wave(false)
        flow(id)
        hub("understand", turn.by === "agent" ? stage?.dataset.agent : stage?.dataset.intents)
        ring(id, "think")
        mood("think")
        answered.open(name)
        answered.dots(true)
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
          live.textContent = `${you?.querySelector(".who")?.textContent}: ${i === 0 ? `${call} ` : ""}${turn.say}. ${name}: ${turn.answer}`
        await line(answered, turn.answer, signal)
        flow(id)
        hub()
        ring(id, "listen")
        mood("listen")
        // The window for a follow-up without the name, shortened: the real one is 8 s.
        await sleep(i < turns.length - 1 ? 900 : 1200 + turn.answer.length * 25, signal)
      }
      await quiet()
      ring(id)
      mood("idle")
      await sleep(500, signal)
    } finally {
      request.item.classList.remove("now")
      request.button.setAttribute("aria-pressed", "false")
      flow(id)
      hub()
      plugs.forEach((plug, i) => {
        plug.textContent = idlePlugs[i] ?? ""
      })
      ring(id)
      pop?.classList.remove("away")
      if (cat?.classList.contains("sleep") === false) mood("idle")
      await quiet()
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
        await run(request, false, signal)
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
      begin({ auto: false, request, controller: new AbortController() }, (signal) =>
        run(request, true, signal),
      )
    })
  }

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

function read(item: HTMLLIElement): Scenario[] {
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
  const { room = "", name = "" } = item.dataset
  return [{ item, button, room, name, turns }]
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
