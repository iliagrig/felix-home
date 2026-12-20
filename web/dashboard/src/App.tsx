import { use } from "react"
import { Home } from "./home/Home"
import { House } from "./home/House"
import type { Paired } from "./hub/pair"
import { type Link, useHub } from "./hub/useHub"
import { t } from "./i18n"
import { WithCode } from "./ui/WithCode"

/** `pairing`: the code in the page's address, spent before the hub's channel opens. */
export function App({ pairing, link }: { pairing: Promise<Paired>; link?: Link }) {
  const paired = use(pairing)
  const hub = useHub(link)
  const waiting = hub.status === "connecting" || hub.status === "gone"
  return (
    <main>
      <header className="top">
        <span className="wordmark">Felix</span>
        {waiting && (
          <p className="signal" role="status">
            {hub.status === "gone" ? t.gone : t.connecting}
          </p>
        )}
      </header>
      {hub.status === "unpaired" ? (
        <House nodes={[]} dark>
          <p className="strong">
            {paired === "gone" ? t.pairGone : paired === "failed" ? t.pairFailed : t.unpaired}
          </p>
          <p>
            <WithCode text={t.howToPair} code="felix dashboard" />
          </p>
        </House>
      ) : (
        <Home hub={hub} />
      )}
    </main>
  )
}
