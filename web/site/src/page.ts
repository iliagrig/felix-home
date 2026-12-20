// The hero's cat perks up as the pointer nears; the lights in "How it works" come on as it's seen;
// a language picked here is remembered by public/lang.js.

const cat = document.querySelector<HTMLElement>(".hero-cat")
if (cat) {
  let near = false
  const hear = (now: boolean) => {
    if (now === near) return
    near = now
    cat.classList.toggle("listen", near)
    cat.classList.toggle("idle", !near)
  }
  addEventListener(
    "pointermove",
    (event) => {
      if (event.pointerType !== "mouse") return
      const box = cat.getBoundingClientRect()
      const x = event.clientX - (box.left + box.width / 2)
      const y = event.clientY - (box.top + box.height / 2)
      hear(Math.hypot(x, y) < box.width * 1.4)
    },
    { passive: true },
  )
  // A finger doesn't hover: a tap on the house is as near as it gets.
  cat.closest<HTMLElement>(".cottage")?.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "mouse") return
    hear(true)
    setTimeout(() => hear(false), 2500)
  })
}

const house = document.querySelector<HTMLElement>(".how .house")
const lit = [...(house?.querySelectorAll<HTMLElement>(".room.lit") ?? [])]
if (house && "IntersectionObserver" in window) {
  // Below the fold, dark until seen, so the lights come on in front of the reader.
  let first = true
  const seen = new IntersectionObserver(
    ([entry]) => {
      const visible = entry?.isIntersecting ?? true
      if (first && !visible) for (const room of lit) room.classList.remove("lit")
      if (!first && visible) for (const room of lit) room.classList.add("lit")
      if (visible) seen.disconnect()
      first = false
    },
    { threshold: 0.5 },
  )
  seen.observe(house)
}

for (const link of document.querySelectorAll<HTMLAnchorElement>("a[data-lang]")) {
  link.addEventListener("click", () => {
    try {
      localStorage.setItem("lang", link.dataset.lang ?? "")
    } catch {
      // Storage off: the language just isn't remembered.
    }
  })
}
