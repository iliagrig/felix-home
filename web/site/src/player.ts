// ▶ plays an answer; the row lights up and the cat speaks while it does. One answer at a time.

const audio = new Audio()
const speaker = document.querySelector<HTMLElement>(".answers .speaker")
let playing: HTMLButtonElement | null = null

function mood(name: "idle" | "think" | "speak") {
  speaker?.classList.remove("idle", "think", "speak")
  speaker?.classList.add(name)
}

function stop() {
  audio.pause()
  playing?.setAttribute("aria-pressed", "false")
  playing?.closest(".exchange")?.classList.remove("playing")
  playing = null
  mood("idle")
}

for (const button of document.querySelectorAll<HTMLButtonElement>(".exchange .play")) {
  button.addEventListener("click", () => {
    const again = playing === button
    stop()
    if (again || !button.dataset.src) return
    playing = button
    button.setAttribute("aria-pressed", "true")
    button.closest(".exchange")?.classList.add("playing")
    mood("think")
    audio.src = button.dataset.src
    audio.play().catch(stop)
  })
}

audio.addEventListener("playing", () => mood("speak"))
audio.addEventListener("ended", stop)
audio.addEventListener("error", stop)
