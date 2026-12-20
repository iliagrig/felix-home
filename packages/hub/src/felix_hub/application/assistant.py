import asyncio
import json
import logging
from collections.abc import AsyncIterable, AsyncIterator, Callable
from functools import partial

from felix_hub.application.agent import (
    Agent,
    AgentEvent,
    Done,
    TextDelta,
    ToolFinished,
    ToolStarted,
)
from felix_hub.application.commands import CommandRegistry, Scheduler, TurnContext
from felix_hub.application.conversation import Conversations
from felix_hub.application.home import Registry
from felix_hub.application.intents import IntentMatcher
from felix_hub.application.music import HubMusic
from felix_hub.application.replies import Replies
from felix_protocol import Actor, Failed
from felix_sdk import LanguageDetector

log = logging.getLogger(__name__)


class Answer:
    """What Felix says, as it's written: a pack's message comes in one piece.

    Read it once, `async for piece in answer`; `said` keeps what has been read, and `then` gets it
    once all of it has.
    """

    def __init__(
        self,
        text: str | AsyncIterable[str],
        language: str,
        *,
        then: Callable[[str], object] = lambda _: None,
        ignored: Callable[[], bool] = lambda: False,
    ) -> None:
        self.language = language
        """Of the pack the text comes from, so speech says it in that language."""
        self.whole = isinstance(text, str)
        """Written at once, as a pack's message is: spoken in one go."""
        self.said = ""
        self._pieces = _whole(text) if isinstance(text, str) else aiter(text)
        self._then = then
        self._ignored = ignored

    @property
    def ignored(self) -> bool:
        """A follow-up the agent judged not for Felix: the text is empty. Known once it ends."""
        return self._ignored()

    async def __aiter__(self) -> AsyncIterator[str]:
        async for piece in self._pieces:
            self.said += piece
            yield piece
        self._then(self.said)

    async def text(self) -> str:
        """All of it, once written."""
        async for _ in self:
            pass
        return self.said


async def _whole(text: str) -> AsyncIterator[str]:
    yield text


async def _silence() -> AsyncIterator[str]:
    nothing: tuple[str, ...] = ()
    for piece in nothing:
        yield piece


class Assistant:
    """Answers one phrase: find the command, run it, put the outcome into words.

    A phrase the fast path misses goes to the agent, if there is one, with the node's conversation;
    so does a follow-up. Each answer joins that conversation once it has all been read.
    """

    def __init__(  # noqa: PLR0913 - the fast path's four parts, then the optional ones
        self,
        matcher: IntentMatcher,
        commands: CommandRegistry,
        replies: Replies,
        jobs: Scheduler,
        *,
        detector: LanguageDetector | None = None,
        agent: Agent | None = None,
        conversations: Conversations | None = None,
        home: Registry | None = None,
        music: HubMusic | None = None,
    ) -> None:
        self._matcher = matcher
        self._commands = commands
        self._replies = replies
        self._jobs = jobs
        self._detector = detector
        self._agent = agent
        self._conversations = conversations or Conversations()
        self._home = home or Registry()
        self._music = music or HubMusic()

    @property
    def languages(self) -> frozenset[str]:
        """Those it answers in: the ones with a language pack."""
        return self._replies.languages

    @property
    def judges_follow_ups(self) -> bool:
        """Only the agent can tell whether a follow-up is for Felix."""
        return self._agent is not None

    async def answer(
        self, text: str, *, actor: Actor, heard_in: str | None = None, follow_up: bool = False
    ) -> Answer:
        """`heard_in`: the language STT heard, the turn's if the text's own is unclear.

        `follow_up`: said without the name, right after an answer. It skips the fast path, which
        can't tell whom it's for; without an agent, it goes unanswered.
        """
        among = self._replies.languages
        language = self._replies.pack_for(
            await language_of(text, heard_in=heard_in, detector=self._detector, among=among)
        )
        remember = partial(self._conversations.add, actor.node, text, language)
        intent = None if follow_up else await self._matcher.match(text, language)
        if intent is None and self._agent is not None:
            events = self._agent.run(
                text,
                language=language,
                actor=actor,
                earlier=self._conversations.of(actor.node),
                follow_up=follow_up,
            )
            ignored = asyncio.Event()
            written = self._agent_answer(events, language, actor, ignored)
            return Answer(written, language, then=remember, ignored=ignored.is_set)
        if follow_up:
            return Answer(_silence(), language, ignored=lambda: True)
        if intent is None:
            return Answer(self._replies.not_understood(language), language, then=remember)
        plugin, _, _ = intent.command.partition(".")
        jobs = self._jobs.of(plugin, actor, language)
        context = TurnContext(
            actor, jobs, self._replies.zone, self._home.of(actor), self._music.of(actor)
        )
        outcome = await self._commands.invoke(intent.command, intent.args, context)
        return Answer(self._replies.outcome(outcome, language), language, then=remember)

    async def _agent_answer(
        self,
        events: AsyncIterator[AgentEvent],
        language: str,
        actor: Actor,
        ignored: asyncio.Event,
    ) -> AsyncIterator[str]:
        """The agent's text as it's written. If it fails: the text so far, else `failed`."""
        said = False
        async for event in events:
            match event:
                case TextDelta(text=piece):
                    said = said or bool(piece.strip())
                    yield piece
                case ToolStarted(call=call):
                    args = json.dumps(call.args, ensure_ascii=False)
                    log.info("%s: agent runs %s %s", actor.node, call.name, args)
                case ToolFinished(call=call, outcome=Failed(code=code)):
                    log.info("%s: agent's %s failed: %s", actor.node, call.name, code)
                case Done(ignored=True):
                    ignored.set()
                case Done(error=str(error)):
                    log.warning("%s: agent failed: %s", actor.node, error)
                    if not said:
                        yield self._replies.failed(language)


async def language_of(
    text: str, *, heard_in: str | None, detector: LanguageDetector | None, among: frozenset[str]
) -> str | None:
    """The text's, else the one heard; None leaves the turn to the default.

    See docs/architecture/dialog.md#language-of-a-turn.
    """
    detected = None
    if detector is not None and len(among) > 1:
        try:
            detected = await detector.detect(text, among)
        except Exception:
            log.exception("language detection failed")
    return detected or heard_in
