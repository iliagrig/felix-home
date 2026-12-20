import { type Dispatch, useCallback, useEffect, useReducer, useRef, useState } from "react"
import { t } from "../i18n"
import type { AdminRequest } from "../protocol/admin"
import { type Action, type HubState, initial, reduce } from "./state"

const ADMIN_SUBPROTOCOL = "felix.admin.v1"
const POLICY_VIOLATION = 1008
const LONGEST_WAIT = 30_000

/** "unpaired": the hub refused this browser's cookie, or removed the browser. */
export type Status = "connecting" | "open" | "gone" | "unpaired"

/** What `WebSocket` offers that the page uses; a test gives a fake. */
export interface Socket {
  onopen: ((event: Event) => void) | null
  onmessage: ((event: MessageEvent) => void) | null
  onclose: ((event: CloseEvent) => void) | null
  send(data: string): void
  close(): void
}

export interface Link {
  open(): Socket
  /** Whether the page's hub answers: a socket refused before it opened is then a cookie refused,
   * since a browser never sees the 401. */
  reachable(): Promise<boolean>
}

export const browserLink: Link = {
  open() {
    const scheme = location.protocol === "https:" ? "wss:" : "ws:"
    return new WebSocket(`${scheme}//${location.host}/ws`, ADMIN_SUBPROTOCOL)
  },
  reachable: () =>
    fetch("/", { cache: "no-store" }).then(
      (r) => r.ok,
      () => false,
    ),
}

export interface Hub {
  status: Status
  state: HubState
  dispatch: Dispatch<Action>
  send(request: AdminRequest): void
}

/** The admin channel, reconnecting with backoff while the hub is away. */
export function useHub(link: Link = browserLink): Hub {
  const [state, dispatch] = useReducer(reduce, initial)
  const [status, setStatus] = useState<Status>("connecting")
  const socket = useRef<Socket | null>(null)

  useEffect(() => {
    let stopped = false
    let attempts = 0
    let timer: ReturnType<typeof setTimeout> | undefined
    let current: Socket | null = null

    const retry = () => {
      setStatus("gone")
      const wait = Math.min(LONGEST_WAIT, 1000 * 2 ** attempts) * (0.5 + Math.random() / 2)
      attempts += 1
      timer = setTimeout(connect, wait)
    }

    const connect = () => {
      let opened = false
      current = link.open()
      current.onopen = () => {
        opened = true
        attempts = 0
        socket.current = current
        setStatus("open")
      }
      current.onmessage = (event) => {
        if (typeof event.data === "string") {
          dispatch({ kind: "report", report: JSON.parse(event.data) })
        }
      }
      current.onclose = (event) => {
        socket.current = null
        if (stopped) return
        if (opened) dispatch({ kind: "dropped", why: t.dropped })
        if (event.code === POLICY_VIOLATION) {
          setStatus("unpaired")
        } else if (opened) {
          retry()
        } else {
          link.reachable().then((up) => {
            if (stopped) return
            if (up) setStatus("unpaired")
            else retry()
          })
        }
      }
    }

    connect()
    return () => {
      stopped = true
      clearTimeout(timer)
      current?.close()
    }
  }, [link])

  const send = useCallback((request: AdminRequest) => {
    socket.current?.send(JSON.stringify(request))
  }, [])

  return { status, state, dispatch, send }
}
