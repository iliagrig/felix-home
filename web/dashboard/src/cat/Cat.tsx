import markup from "@felix/brand/cat.svg?raw"
import "@felix/brand/cat.css"

export type Mood = "idle" | "sleep" | "listen" | "think" | "speak" | "confused"

/** Felix, the ginger cat. Its CSS animates each mood. */
export function Cat({ mood, size = 64 }: { mood: Mood; size?: number }) {
  return (
    <span
      className={`cat-box ${mood}`}
      style={{ width: size, height: size * 0.95 }}
      // biome-ignore lint/security/noDangerouslySetInnerHtml: our own asset, bundled at build
      dangerouslySetInnerHTML={{ __html: markup }}
    />
  )
}
