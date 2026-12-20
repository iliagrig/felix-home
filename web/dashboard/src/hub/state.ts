import type {
  AdminReport,
  BrowserInfo,
  NodeInfo,
  SetupEndKind,
  SetupInfo,
  SetupStepKind,
} from "../protocol/admin"

/** The one flow the page runs at a time; `step` is null until the hub sends the next. */
export interface Flow {
  id: string
  plugin: string
  node: string | null
  step: SetupStepKind | SetupEndKind | null
}

/** A code for another browser, open until it pairs or the dialog closes. */
export interface Invite {
  code: string
  within: number
  /** The browsers paired before: a new one closes the dialog. */
  before: number[]
}

export interface HubState {
  setups: SetupInfo[] | null
  nodes: NodeInfo[] | null
  browsers: BrowserInfo[] | null
  flow: Flow | null
  invite: Invite | null
  /** A browser that paired through the invite, to say so. */
  joined: string | null
}

export const initial: HubState = {
  setups: null,
  nodes: null,
  browsers: null,
  flow: null,
  invite: null,
  joined: null,
}

export type Action =
  | { kind: "report"; report: AdminReport }
  | { kind: "start"; flow: Flow }
  | { kind: "answered" }
  | { kind: "close_flow" }
  | { kind: "close_invite" }
  | { kind: "dropped"; why: string }

export function reduce(state: HubState, action: Action): HubState {
  switch (action.kind) {
    case "report":
      return report(state, action.report)
    case "start":
      return { ...state, flow: action.flow }
    case "answered":
      return state.flow ? { ...state, flow: { ...state.flow, step: null } } : state
    case "close_flow":
      return { ...state, flow: null }
    case "close_invite":
      return { ...state, invite: null, joined: null }
    case "dropped":
      // The hub cancels an admin's flows when it leaves: say so instead of waiting forever.
      return {
        ...state,
        invite: null,
        flow:
          state.flow && state.flow.step?.kind !== "done" && state.flow.step?.kind !== "failed"
            ? { ...state.flow, step: { kind: "failed", text: action.why } }
            : state.flow,
      }
  }
}

function report(state: HubState, report: AdminReport): HubState {
  switch (report.type) {
    case "setups":
      return { ...state, setups: report.setups }
    case "nodes":
      return { ...state, nodes: report.nodes }
    case "browsers": {
      const invite = state.invite
      const fresh = invite && report.browsers.find((b) => !invite.before.includes(b.id))
      return fresh
        ? { ...state, browsers: report.browsers, invite: null, joined: fresh.name }
        : { ...state, browsers: report.browsers }
    }
    case "pairing": {
      const before = (state.browsers ?? []).map((b) => b.id)
      return {
        ...state,
        invite: { code: report.code, within: report.within, before },
        joined: null,
      }
    }
    case "setup_step":
    case "setup_end":
      return state.flow?.id === report.flow
        ? { ...state, flow: { ...state.flow, step: report.step } }
        : state
  }
}
