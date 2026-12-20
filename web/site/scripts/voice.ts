// Records the scene's lines, once: `pnpm voice` (or `pnpm voice --again`). The asker speaks in
// one voice, Felix in its own. Reads ELEVENLABS_API_KEY from the repo's .env; the MP3s it writes
// are committed, so a build needs no key.

import { existsSync, mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs"
import { type Lang, requests, strings } from "../src/content.ts"

// Felix speaks as the hub does: plugins/tts/elevenlabs.
const FELIX = "JBFqnCBsd6RMkjVDRZzb"
// The asker: young, warm, unlike Felix (docs/architecture/site.md#decisions).
const ASKER = "cgSgspJ2msm6clMCkdW9"
const MODEL = "eleven_v4_turbo"
// ~25 KB a line, and Safari plays it.
const FORMAT = "mp3_44100_64"

const site = new URL("..", import.meta.url)
const env = new URL("../../.env", site)
if (existsSync(env)) process.loadEnvFile(env)
const key = process.env.ELEVENLABS_API_KEY
if (!key) throw new Error("voice: set ELEVENLABS_API_KEY in the repo's .env")
const again = process.argv.includes("--again")

for (const lang of Object.keys(requests) as Lang[]) {
  const folder = new URL(`public/voice/${lang}/`, site)
  mkdirSync(folder, { recursive: true })
  const lines = new Map([["felix", { voice: ASKER, text: `${strings[lang].name},` }]])
  for (const turn of requests[lang].flatMap((request) => request.turns)) {
    lines.set(`${turn.id}-say`, { voice: ASKER, text: turn.say })
    lines.set(turn.id, { voice: FELIX, text: turn.answer })
  }
  for (const name of readdirSync(folder)) {
    if (!lines.has(name.replace(/\.mp3$/, ""))) rmSync(new URL(name, folder))
  }
  for (const [id, { voice, text }] of lines) {
    const file = new URL(`${id}.mp3`, folder)
    if (existsSync(file) && !again) continue
    const response = await fetch(
      `https://api.elevenlabs.io/v1/text-to-speech/${voice}?output_format=${FORMAT}`,
      {
        method: "POST",
        headers: { "xi-api-key": key, "content-type": "application/json" },
        body: JSON.stringify({ text, model_id: MODEL, language_code: lang }),
      },
    )
    if (!response.ok)
      throw new Error(`voice: ${lang}/${id}: ${response.status} ${await response.text()}`)
    writeFileSync(file, Buffer.from(await response.arrayBuffer()))
    console.log(`${lang}/${id}.mp3  ${text}`)
  }
}
