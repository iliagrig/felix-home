import { use } from "react"
import { Cat, type Mood } from "./cat/Cat"
import { Home } from "./home/Home"
import type { Paired } from "./hub/pair"
import { type Link, type Status, useHub } from "./hub/useHub"
import { t } from "./i18n"
import { WithCode } from "./ui/WithCode"

const MOODS: Record<Status, Mood> = {
  connecting: "think",
  open: "idle",
  gone: "confused",
  unpaired: "sleep",
}

/** `pairing`: the code in the page's address, spent before the hub's channel opens. */
export function App({ pairing, link }: { pairing: Promise<Paired>; link?: Link }) {
  const paired = use(pairing)
  const hub = useHub(link)
  return (
    <main>
      <header>
        <Cat mood={MOODS[hub.status]} size={56} />
        <h1>
          Felix <span>· {t.hub}</span>
        </h1>
      </header>
      {hub.status === "unpaired" ? (
        <Unpaired paired={paired} />
      ) : (
        <>
          {hub.status !== "open" && (
            <p className="banner" role="status">
              {hub.status === "gone" ? t.gone : t.connecting}
            </p>
          )}
          <Home hub={hub} />
        </>
      )}
    </main>
  )
}

function Unpaired({ paired }: { paired: Paired }) {
  return (
    <section className="card">
      <p>{paired === "gone" ? t.pairGone : paired === "failed" ? t.pairFailed : t.unpaired}</p>
      <p className="muted">
        <WithCode text={t.howToPair} code="felix dashboard" />
      </p>
    </section>
  )
}
