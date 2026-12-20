"""Every role's setup flows, for admin interfaces: the hub's own, run here, and nodes', relayed.

See docs/architecture/setup.md.
"""

import itertools
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import parse_qsl, urlsplit

from felix_protocol import (
    SetupAnswer,
    SetupCancel,
    SetupEnd,
    SetupFailed,
    Setups,
    SetupStart,
    SetupStep,
    SetupWait,
)
from felix_runtime.setup import SetupRunner

log = logging.getLogger(__name__)


class Admin(Protocol):
    """An interface connected over the admin channel."""

    def post(self, message: Setups | SetupStep | SetupEnd) -> None:
        """Sends it in order, in the background."""
        ...


class NodeLink(Protocol):
    """A node's connection, as far as setup goes."""

    def post_setup(self, message: SetupStart | SetupAnswer | SetupCancel) -> None:
        """Sends it in the background; a lost link drops it."""
        ...


@dataclass(frozen=True)
class _Relayed:
    admin: Admin
    flow: str
    """As the admin named it."""
    node: str | None
    link: NodeLink | None
    """The node's, as it was when the flow started; None on the hub."""


class SetupRelay:
    def __init__(self, local: SetupRunner | None = None) -> None:
        """`local` runs the hub's own flows."""
        self._local = local
        self._nodes: dict[str, tuple[Setups, NodeLink | None]] = {}
        """Each node's last listing, and its link while it's connected."""
        self._flows: dict[str, _Relayed] = {}
        """By the hub's own id for each flow: admins' ids may clash on a node's link."""
        self._ids = (str(number) for number in itertools.count(1))
        self._logins: dict[str, str] = {}
        """The hub's flow id for each `state` a login step's link carries, while it waits."""

    def listing(self) -> Setups:
        listed = list(self._local.setups().setups) if self._local else []
        for setups, link in self._nodes.values():
            online = link is not None
            listed += [info.model_copy(update={"online": online}) for info in setups.setups]
        return Setups(setups=tuple(listed))

    def reported(self, node: str, setups: Setups, link: NodeLink) -> None:
        self._nodes[node] = (
            Setups(setups=tuple(info.model_copy(update={"node": node}) for info in setups.setups)),
            link,
        )

    def from_node(self, node: str, link: NodeLink, message: SetupStep | SetupEnd) -> None:
        relayed = self._flows.get(message.flow)
        if relayed is None or relayed.node != node or relayed.link is not link:
            log.info("%s: %s for flow %s, which it doesn't run", node, message.type, message.flow)
            return
        self._forward(message.flow, relayed, message)

    def gone(self, node: str, link: NodeLink) -> None:
        """The node's link dropped: its flows fail, and it lists as offline."""
        if (known := self._nodes.get(node)) is not None and known[1] is link:
            self._nodes[node] = (known[0], None)
        for flow, relayed in list(self._flows.items()):
            if relayed.link is link:
                gone = SetupEnd(flow=flow, step=SetupFailed(text=f"{node} is offline"))
                self._forward(flow, relayed, gone)

    def start(self, admin: Admin, start: SetupStart) -> None:
        flow = next(self._ids)
        if start.node is None:
            self._flows[flow] = relayed = _Relayed(admin, start.flow, None, None)
            if self._local is None:
                failed = SetupFailed(text=f"Nothing to set up for {start.plugin} on the hub")
                self._forward(flow, relayed, SetupEnd(flow=flow, step=failed))
                return

            async def send(message: SetupStep | SetupEnd) -> None:
                if (now := self._flows.get(flow)) is not None:
                    self._forward(flow, now, message)

            self._local.start(start.model_copy(update={"flow": flow}), send)
            return
        link = self._nodes.get(start.node, (None, None))[1]
        self._flows[flow] = relayed = _Relayed(admin, start.flow, start.node, link)
        if link is None:
            failed = SetupFailed(text=f"{start.node} is offline")
            self._forward(flow, relayed, SetupEnd(flow=flow, step=failed))
            return
        link.post_setup(start.model_copy(update={"flow": flow}))

    def answer(self, admin: Admin, answer: SetupAnswer) -> None:
        if (flow := self._ours(admin, answer.flow)) is None:
            return
        relayed = self._flows[flow]
        renamed = answer.model_copy(update={"flow": flow})
        if relayed.link is not None:
            relayed.link.post_setup(renamed)
        elif self._local is not None:
            self._local.answer(renamed)

    def callback(self, query: Mapping[str, str]) -> bool:
        """A browser came back from a login: its query goes to the flow whose `state` it
        carries. False if none waits for it."""
        flow = self._logins.pop(query.get("state", ""), None)
        if flow is None or (relayed := self._flows.get(flow)) is None:
            return False
        answer = SetupAnswer(flow=flow, values=dict(query))
        if relayed.link is not None:
            relayed.link.post_setup(answer)
        elif self._local is not None:
            self._local.answer(answer)
        return True

    def cancel(self, admin: Admin, flow: str) -> None:
        if (ours := self._ours(admin, flow)) is not None:
            self._stop(ours)

    def left(self, admin: Admin) -> None:
        """The admin's connection closed: its flows stop."""
        for flow, relayed in list(self._flows.items()):
            if relayed.admin is admin:
                self._stop(flow)

    def _stop(self, flow: str) -> None:
        relayed = self._flows.pop(flow)
        self._forget_logins(flow)
        if relayed.link is not None:
            relayed.link.post_setup(SetupCancel(flow=flow))
        elif self._local is not None:
            self._local.cancel(flow)

    def _ours(self, admin: Admin, flow: str) -> str | None:
        """The hub's id for the admin's flow."""
        for ours, relayed in self._flows.items():
            if relayed.admin is admin and relayed.flow == flow:
                return ours
        log.info("setup: an admin's flow %s isn't running", flow)
        return None

    def _forward(self, flow: str, relayed: _Relayed, message: SetupStep | SetupEnd) -> None:
        self._forget_logins(flow)  # a step or an end follows the login
        match message:
            case SetupEnd():
                self._flows.pop(flow, None)
            case SetupStep(step=SetupWait(login=True, link=str(link))) if state := _state(link):
                self._logins[state] = flow
        relayed.admin.post(message.model_copy(update={"flow": relayed.flow}))

    def _forget_logins(self, flow: str) -> None:
        for state in [state for state, waiting in self._logins.items() if waiting == flow]:
            del self._logins[state]


def _state(link: str) -> str | None:
    return dict(parse_qsl(urlsplit(link).query)).get("state")
