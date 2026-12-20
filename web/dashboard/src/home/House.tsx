import type { CSSProperties, ReactNode } from "react"
import { Cat } from "../cat/Cat"
import { fill, language, t } from "../i18n"
import type { NodeInfo } from "../protocol/admin"
import { when } from "../time"

/** Felix's rooms in cross-section: a lamp on where a node is online, dark where its cat
 * sleeps. `dark`: the hub isn't answering, so no room is known to be lit. `children` fill the
 * one empty room a house without nodes has. */
export function House({
  nodes,
  dark = false,
  children,
}: {
  nodes: NodeInfo[]
  dark?: boolean
  children?: ReactNode
}) {
  return (
    <section className="house" aria-label={t.rooms}>
      <div className="roof" aria-hidden="true" />
      <ul className="rooms">
        {nodes.map((node, index) => (
          <Room key={node.name} node={node} lit={node.online && !dark} dark={dark} index={index} />
        ))}
        {nodes.length === 0 && (
          <li className="room">
            <span className="lamp" aria-hidden="true" />
            <div className="room-text">{children}</div>
            <Cat mood="sleep" size={76} />
          </li>
        )}
      </ul>
    </section>
  )
}

function Room({
  node,
  lit,
  dark,
  index,
}: {
  node: NodeInfo
  lit: boolean
  dark: boolean
  index: number
}) {
  return (
    <li className={lit ? "room lit" : "room"} style={{ "--i": index } as CSSProperties}>
      <span className="lamp" aria-hidden="true" />
      <div className="room-text">
        <h3>{node.name}</h3>
        {!dark && <p>{presence(node)}</p>}
      </div>
      <Cat mood={lit ? "idle" : "sleep"} size={76} />
    </li>
  )
}

function presence(node: NodeInfo): string {
  if (node.online) return t.here
  return node.since ? fill(t.asleepSince, { time: when(node.since, language) }) : t.asleep
}
