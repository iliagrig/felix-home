/** felix_protocol's PAIR_PATH and PAIR_HEADER. */
const PAIR_PATH = "/pair"
const PAIR_HEADER = "X-Felix-Pair"

export type Paired = "none" | "paired" | "gone" | "failed"

/** The code `felix dashboard` put in the page's address: `/#pair=7KQ2-M9XD`. */
export function pairingCode(hash: string): string | null {
  return new URLSearchParams(hash.replace(/^#/, "")).get("pair")
}

/** Spends `code` on the cookie that opens the admin channel. */
export async function pair(code: string, fetcher: typeof fetch = fetch): Promise<Paired> {
  try {
    const response = await fetcher(PAIR_PATH, {
      headers: { [PAIR_HEADER]: code },
      cache: "no-store",
      credentials: "same-origin",
    })
    if (response.status === 204) return "paired"
    return response.status === 401 ? "gone" : "failed"
  } catch {
    return "failed"
  }
}
