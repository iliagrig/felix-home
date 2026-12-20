import react from "@vitejs/plugin-react"
import { defineConfig } from "vitest/config"

const HUB = "http://127.0.0.1:8765"

export default defineConfig({
  plugins: [react()],
  build: {
    // Into the hub's package, which serves it: git ignores the folder.
    outDir: "../../packages/hub/src/felix_hub/dashboard",
    emptyOutDir: true,
  },
  server: {
    // `pnpm dev` beside `felix hub`: the page from Vite, the rest from the hub.
    proxy: { "/pair": HUB, "/setup": HUB, "/ws": { target: HUB, ws: true } },
  },
  test: { environment: "jsdom" },
})
