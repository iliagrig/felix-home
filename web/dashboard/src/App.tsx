import { Cat } from "./cat/Cat"
import { t } from "./i18n"

export function App() {
  return (
    <main>
      <header>
        <Cat mood="sleep" size={56} />
        <h1>
          Felix <span>· {t.hub}</span>
        </h1>
      </header>
      <section className="card">
        <p>{t.unpaired}</p>
        <p className="muted">
          {t.howToPair} <code>felix dashboard</code> {t.thenOpen}
        </p>
      </section>
    </main>
  )
}
