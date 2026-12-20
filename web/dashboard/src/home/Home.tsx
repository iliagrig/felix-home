import type { Hub } from "../hub/useHub"
import { fill, language, t } from "../i18n"
import type { BrowserInfo, SetupInfo } from "../protocol/admin"
import { SetupDialog } from "../setup/SetupDialog"
import { when } from "../time"
import { WithCode } from "../ui/WithCode"
import { House } from "./House"
import { InviteDialog } from "./InviteDialog"

let flows = 0

export function Home({ hub }: { hub: Hub }) {
  const dark = hub.status !== "open"
  const { state, send, dispatch } = hub
  const start = (setup: Pick<SetupInfo, "plugin" | "node">) => {
    // A counter, not crypto.randomUUID(): plain http on a home network isn't a secure context.
    flows += 1
    const flow = { id: String(flows), plugin: setup.plugin, node: setup.node, step: null }
    dispatch({ kind: "start", flow })
    send({ type: "setup_start", flow: flow.id, plugin: setup.plugin, node: setup.node })
  }
  return (
    <>
      <House nodes={state.nodes ?? []} dark={dark}>
        {state.nodes && (
          <p>
            <WithCode text={t.noRooms} code="felix invite" />
          </p>
        )}
      </House>
      {state.setups && <Plugins setups={state.setups} onStart={start} />}
      {state.browsers && (
        <Browsers
          browsers={state.browsers}
          onRemove={(id) => send({ type: "browser_remove", id })}
          onAdd={() => send({ type: "pair_start" })}
        />
      )}
      {state.flow && (
        <SetupDialog
          flow={state.flow}
          send={send}
          onAnswered={() => dispatch({ kind: "answered" })}
          onClose={() => dispatch({ kind: "close_flow" })}
          onRetry={() => state.flow && start(state.flow)}
        />
      )}
      {(state.invite || state.joined) && (
        <InviteDialog
          invite={state.invite}
          joined={state.joined}
          onClose={() => dispatch({ kind: "close_invite" })}
        />
      )}
    </>
  )
}

function Plugins({
  setups,
  onStart,
}: {
  setups: SetupInfo[]
  onStart: (setup: SetupInfo) => void
}) {
  return (
    <section className="shelf">
      <h2>{t.plugins}</h2>
      {setups.length === 0 ? (
        <p className="quiet">{t.noPlugins}</p>
      ) : (
        <ul className="list">
          {setups.map((setup) => (
            <li key={`${setup.plugin} ${setup.node ?? ""}`}>
              <span className="what">
                {setup.plugin}
                <small>{setup.node ? fill(t.onNode, { node: setup.node }) : t.onHub}</small>
              </span>
              <span className={setup.status && setup.online ? "status set" : "status"}>
                {setup.online ? (setup.status ?? t.notSetUp) : t.offline}
              </span>
              <button
                type="button"
                className={setup.status ? "ghost" : undefined}
                disabled={!setup.online}
                onClick={() => onStart(setup)}
              >
                {setup.status ? t.setUpAgain : t.setUp}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Browsers({
  browsers,
  onRemove,
  onAdd,
}: {
  browsers: BrowserInfo[]
  onRemove: (id: number) => void
  onAdd: () => void
}) {
  const remove = (browser: BrowserInfo) => {
    const asked = browser.you ? t.removeThis : fill(t.removeOther, { name: browser.name })
    if (confirm(asked)) onRemove(browser.id)
  }
  return (
    <section className="shelf">
      <h2>{t.browsers}</h2>
      <ul className="list">
        {browsers.map((browser) => (
          <li key={browser.id}>
            <span className="what">
              <span>
                {browser.name}
                {browser.you && <span className="tag">{t.thisOne}</span>}
              </span>
              <small>{fill(t.paired, { time: when(browser.paired, language) })}</small>
            </span>
            <button
              type="button"
              className="quiet"
              aria-label={`${t.remove}: ${browser.name}`}
              onClick={() => remove(browser)}
            >
              {t.remove}
            </button>
          </li>
        ))}
      </ul>
      <button type="button" className="add" onClick={onAdd}>
        {t.addBrowser}
      </button>
    </section>
  )
}
