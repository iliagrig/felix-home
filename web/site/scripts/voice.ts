// Records Felix's answers for the Listen section, once: `pnpm voice` (or `pnpm voice --again`).
// Reads ELEVENLABS_API_KEY from the repo's .env; the MP3s it writes are committed, so a build needs no key.

import { existsSync, mkdirSync, writeFileSync } from "node:fs"
import { exchanges, type Lang } from "../src/content.ts"

// The voice and model Felix speaks with: plugins/tts/elevenlabs.
const VOICE = "JBFqnCBsd6RMkjVDRZzb"
const MODEL = "eleven_v4_turbo"
// ~25 KB an answer, and Safari plays it: docs/architecture/site.md#decisions.
const FORMAT = "mp3_44100_64"

const site = new URL("..", import.meta.url)
const env = new URL("../../.env", site)
if (existsSync(env)) process.loadEnvFile(env)
const key = process.env.ELEVENLABS_API_KEY
if (!key) throw new Error("voice: set ELEVENLABS_API_KEY in the repo's .env")
const again = process.argv.includes("--again")

for (const [lang, list] of Object.entries(exchanges) as [Lang, typeof exchanges.en][]) {
  const folder = new URL(`public/voice/${lang}/`, site)
  mkdirSync(folder, { recursive: true })
  for (const { id, answer } of list) {
    const file = new URL(`${id}.mp3`, folder)
    if (existsSync(file) && !again) continue
    const response = await fetch(
      `https://api.elevenlabs.io/v1/text-to-speech/${VOICE}?output_format=${FORMAT}`,
      {
        method: "POST",
        headers: { "xi-api-key": key, "content-type": "application/json" },
        body: JSON.stringify({ text: answer, model_id: MODEL, language_code: lang }),
      },
    )
    if (!response.ok)
      throw new Error(`voice: ${lang}/${id}: ${response.status} ${await response.text()}`)
    writeFileSync(file, Buffer.from(await response.arrayBuffer()))
    console.log(`${lang}/${id}.mp3  ${answer}`)
  }
}
