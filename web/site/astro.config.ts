import { defineConfig } from "astro/config"

export default defineConfig({
  site: "https://felixhome.iliagrig.com",
  trailingSlash: "always",
  devToolbar: { enabled: false },
  // Every script and style in its own file: the CSP in vercel.json allows no inline ones.
  build: { inlineStylesheets: "never" },
  vite: { build: { assetsInlineLimit: 0 } },
})
