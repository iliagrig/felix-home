// "How it works": the step in the middle of the screen lights its part of the path beside it.

const path = document.querySelector<HTMLElement>(".path")
const story = document.querySelector<HTMLElement>(".story")
const steps = [...(story?.querySelectorAll<HTMLElement>(":scope > li") ?? [])]
const stations = [...(path?.querySelectorAll<HTMLElement>(".station") ?? [])]

if (path && story && steps.length && "IntersectionObserver" in window) {
  const at = (now: number) => {
    path.dataset.at = String(now)
    stations.forEach((station, i) => {
      station.classList.toggle("passed", i < now)
      station.classList.toggle("now", i === now)
    })
    steps.forEach((step, i) => {
      step.classList.toggle("now", i === now)
    })
  }
  story.classList.add("tracked")
  at(0)
  const seen = new IntersectionObserver(
    (entries) => {
      for (const entry of entries)
        if (entry.isIntersecting) at(steps.indexOf(entry.target as HTMLElement))
    },
    { rootMargin: "-45% 0px -50% 0px" },
  )
  for (const step of steps) seen.observe(step)
}
