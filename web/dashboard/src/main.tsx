import "@felix/brand/brand.css"
import "@felix/brand/house.css"
import "./styles.css"
import { StrictMode, Suspense } from "react"
import { createRoot } from "react-dom/client"
import { App } from "./App"
import { type Paired, pair, pairingCode } from "./hub/pair"
import { language } from "./i18n"

const root = document.getElementById("root")
if (root) {
  document.documentElement.lang = language
  // Once, outside React: a code spends once, and StrictMode runs effects twice.
  const code = pairingCode(location.hash)
  if (code) history.replaceState(null, "", location.pathname + location.search)
  const pairing: Promise<Paired> = code ? pair(code) : Promise.resolve("none")
  // A link pasted into this tab changes only the fragment: load again to spend its code.
  addEventListener("hashchange", () => pairingCode(location.hash) && location.reload())
  createRoot(root).render(
    <StrictMode>
      <Suspense>
        <App pairing={pairing} />
      </Suspense>
    </StrictMode>,
  )
}
