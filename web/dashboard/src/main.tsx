import "@fontsource-variable/nunito"
import "./styles.css"
import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { App } from "./App"

const root = document.getElementById("root")
if (root) {
  document.documentElement.lang = navigator.language.toLowerCase().startsWith("ru") ? "ru" : "en"
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}
