import { Cat } from "../cat/Cat"
import type { Hub } from "../hub/useHub"
import { fill, language, t } from "../i18n"
import type { BrowserInfo, NodeInfo, SetupInfo } from "../protocol/admin"
import { SetupDialog } from "../setup/SetupDialog"
import { when } from "../time"
import { WithCode } from "../ui/WithCode"
import { InviteDialog } from "./InviteDialog"

let flows = 0

export function Home({ hub }: { hub: Hub }) {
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
      {state.nodes && <Rooms nodes={state.nodes} />}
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

function Rooms({ nodes }: { nodes: NodeInfo[] }) {
  return (
    <section className="card">
      <h2>{t.rooms}</h2>
      {nodes.length === 0 ? (
        <p className="muted">
          <WithCode text={t.noRooms} code="felix invite" />
        </p>
      ) : (
        <ul className="rows">
          {nodes.map((node) => (
            <li key={node.name}>
              <Cat mood={node.online ? "idle" : "sleep"} size={30} />
              <span className="name">{node.name}</span>
              <span className={node.online ? "state on" : "state"}>{presence(node)}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function presence(node: NodeInfo): string {
  if (node.online) return t.online
  return node.since ? fill(t.asleepSince, { time: when(node.since, language) }) : t.asleep
}

function Plugins({
  setups,
  onStart,
}: {
  setups: SetupInfo[]
  onStart: (setup: SetupInfo) => void
}) {
  return (
    <section className="card">
      <h2>{t.plugins}</h2>
      {setups.length === 0 ? (
        <p className="muted">{t.noPlugins}</p>
      ) : (
        <ul className="rows">
          {setups.map((setup) => (
            <li key={`${setup.plugin} ${setup.node ?? ""}`}>
              <span className="name">{setup.plugin}</span>
              <span className="muted">
                {setup.node ? fill(t.onNode, { node: setup.node }) : t.onHub}
              </span>
              <span className={setup.status && setup.online ? "state on" : "state"}>
                {setup.online ? (setup.status ?? t.notSetUp) : t.offline}
              </span>
              <button type="button" disabled={!setup.online} onClick={() => onStart(setup)}>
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
    <section className="card">
      <h2>{t.browsers}</h2>
      <ul className="rows">
        {browsers.map((browser) => (
          <li key={browser.id}>
            <span className="name">
              {browser.name}
              {browser.you && <span className="tag">{t.thisOne}</span>}
            </span>
            <span className="muted">
              {fill(t.paired, { time: when(browser.paired, language) })}
            </span>
            <button
              type="button"
              className="ghost"
              aria-label={`${t.remove}: ${browser.name}`}
              onClick={() => remove(browser)}
            >
              {t.remove}
            </button>
          </li>
        ))}
      </ul>
      <div className="actions">
        <button type="button" onClick={onAdd}>
          {t.addBrowser}
        </button>
      </div>
    </section>
  )
}
