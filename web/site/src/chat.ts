// A speech bubble over the house: it springs out of its tail, its words surface one by one, it
// grows to fit them, and it floats off when the exchange ends. The Web Animations API, no library:
// docs/architecture/site.md#decisions.

const SPRING = "cubic-bezier(0.2, 0.9, 0.3, 1.2)"
const SETTLE = "cubic-bezier(0.2, 0.8, 0.3, 1)"

export class Bubble {
  private readonly box: HTMLElement
  private readonly said: HTMLElement
  private readonly who: HTMLElement
  private sizing?: Animation
  private leaving?: Animation

  constructor(
    private readonly bubble: HTMLElement,
    private readonly reduced: MediaQueryList,
  ) {
    this.box = bubble.querySelector<HTMLElement>(".box") ?? bubble
    this.said = bubble.querySelector<HTMLElement>(".said") ?? bubble
    this.who = bubble.querySelector<HTMLElement>(".who") ?? bubble
  }

  /** Empty, with `label` over it, springing out of its tail. */
  open(label?: string) {
    this.leaving?.cancel()
    this.sizing?.cancel()
    this.said.style.removeProperty("width")
    this.said.replaceChildren()
    if (label) this.who.textContent = label
    this.bubble.classList.add("shown")
    if (this.reduced.matches) return
    this.bubble.animate(
      [
        { opacity: 0, transform: "scale(0.3)" },
        { opacity: 1, transform: "scale(1)" },
      ],
      { duration: 480, easing: SPRING },
    )
  }

  /** The next word surfaces out of a blur, and the bubble grows to take it. */
  word(text: string) {
    const word = document.createElement("span")
    word.className = "word"
    word.textContent = text
    this.resize(() => {
      this.said.querySelector(".dots")?.remove()
      const after = this.said.querySelector(".wave")
      this.said.insertBefore(word, after)
      this.said.insertBefore(document.createTextNode(" "), after)
    })
    if (this.reduced.matches) return
    word.animate(
      [
        { opacity: 0, transform: "translateY(0.55em) scale(0.9)", filter: "blur(6px)" },
        { opacity: 1, transform: "none", filter: "blur(0)" },
      ],
      { duration: 380, easing: SETTLE },
    )
  }

  /** The asker's voice, as bars after the last word, while they speak. */
  wave(on: boolean) {
    this.mark("wave", 4, on)
  }

  /** Felix typing, as three dots, while it thinks. */
  dots(on: boolean) {
    this.mark("dots", 3, on)
  }

  /** Floats up and fades; resolves once gone. */
  async close() {
    if (!this.bubble.classList.contains("shown")) return
    if (!this.reduced.matches) {
      this.leaving = this.bubble.animate(
        [
          { opacity: 1, transform: "none" },
          { opacity: 0, transform: "translateY(-18px) scale(0.92)" },
        ],
        { duration: 340, easing: "cubic-bezier(0.5, 0, 0.75, 0)", fill: "forwards" },
      )
      await this.leaving.finished.catch(() => undefined)
    }
    this.bubble.classList.remove("shown")
    this.leaving?.cancel()
    this.sizing?.cancel()
    this.said.style.removeProperty("width")
    this.said.replaceChildren()
  }

  private mark(name: string, bars: number, on: boolean) {
    const there = this.said.querySelector(`.${name}`)
    if (on === Boolean(there)) return
    this.resize(() => {
      if (there) {
        there.remove()
        return
      }
      const mark = document.createElement("span")
      mark.className = name
      for (let i = 0; i < bars; i++) mark.append(document.createElement("i"))
      this.said.append(mark)
    })
  }

  /** Changes the content, then eases the box from its old size to the new one. */
  private resize(change: () => void) {
    const width = this.box.offsetWidth
    const height = this.box.offsetHeight
    this.sizing?.cancel()
    this.said.style.removeProperty("width")
    change()
    if (this.reduced.matches || !width) return
    const to = { width: `${this.box.offsetWidth}px`, height: `${this.box.offsetHeight}px` }
    if (to.width === `${width}px` && to.height === `${height}px`) return
    // The words take their final lines at once, or they'd rewrap on every frame as the box grows.
    this.said.style.width = `${Math.ceil(Number.parseFloat(getComputedStyle(this.said).width))}px`
    const sizing = this.box.animate([{ width: `${width}px`, height: `${height}px` }, to], {
      duration: 260,
      easing: SETTLE,
    })
    this.sizing = sizing
    sizing.finished.then(
      () => this.sizing === sizing && this.said.style.removeProperty("width"),
      () => undefined,
    )
  }
}
