"""Music: play, pause, skip and turn it up on the speaker of the node that asked, through the
music service linked. See docs/architecture/music.md."""

from pydantic import BaseModel

from felix_sdk import (
    Context,
    MusicError,
    MusicFailed,
    MusicPaused,
    MusicPlaying,
    MusicRequest,
    MusicVolume,
    NothingPlaying,
    NowPlaying,
    Playing,
    Plugin,
    Skip,
    Volume,
)

plugin = Plugin("music")


class Turn(BaseModel):
    volume: Volume


class Move(BaseModel):
    by: Skip = 1


@plugin.command(
    examples=[
        "play some music",
        "play music",
        "resume the music",
        "continue playing",
        "включи музыку",
        "поставь музыку",
        "продолжи",
        "сними с паузы",  # noqa: RUF001 - Russian
    ]
)
async def resume(ctx: Context) -> MusicPlaying | MusicFailed:
    """Resume the music on the speaker of the node that asked; nothing to resume: the account's
    liked songs."""
    try:
        return _playing(await ctx.music.play())
    except MusicError as error:
        return MusicFailed(failure=error.failure)


# No examples: «включи X» is a lamp's to the matcher, and «Металлику» Metallica only to the agent.
@plugin.command()
async def play(args: MusicRequest, ctx: Context) -> MusicPlaying | MusicFailed:
    """Play a track, artist, album or playlist by its name, the best match, on the speaker of the
    node that asked."""
    try:
        return _playing(await ctx.music.play(args))
    except MusicError as error:
        return MusicFailed(failure=error.failure)


@plugin.command(
    examples=[
        "pause",
        "pause the music",
        "stop the music",
        "пауза",
        "поставь на паузу",
        "поставь музыку на паузу",
        "выключи музыку",
        "останови музыку",
    ]
)
async def pause(ctx: Context) -> MusicPaused | MusicFailed:
    """Pause the music on the speaker of the node that asked."""
    try:
        await ctx.music.pause()
    except MusicError as error:
        return MusicFailed(failure=error.failure)
    return MusicPaused()


@plugin.command(
    examples=[
        "next song",
        "skip this song",
        "previous track",
        "go back to the last song",
        "дальше",
        "следующий трек",
        "следующая песня",
        "предыдущий трек",
        "переключи песню",
        "пропусти песню",
    ]
)
async def skip(args: Move, ctx: Context) -> MusicPlaying | MusicFailed:
    """Skip to the next track, or back to the previous one."""
    try:
        return _playing(await ctx.music.skip(args.by))
    except MusicError as error:
        return MusicFailed(failure=error.failure)


@plugin.command(
    examples=[
        # Levels are heard as X: «громкость 30 процентов» as «громкость X процентов».
        "louder",
        "turn it down",
        "turn the music down",
        "make the music louder",
        "turn the music up",
        "set the volume to 40 percent",
        "volume up",
        "громче",
        "тише",
        "сделай погромче",
        "сделай музыку тише",
        "сделай музыку погромче",
        "музыку потише",
        "сделай музыку потише",
        "убавь музыку",
        "прибавь музыку",
        "громкость 30 процентов",
        "музыку на полную",
    ]
)
async def volume(args: Turn, ctx: Context) -> MusicVolume | MusicFailed:
    """Set the music's volume on the speaker of the node that asked: to a level, or a step."""
    try:
        return MusicVolume(level=await ctx.music.volume(args.volume))
    except MusicError as error:
        return MusicFailed(failure=error.failure)


@plugin.command(
    examples=[
        "what's playing",
        "what song is this",
        "who sings this",
        "что играет",
        "что за песня",
        "что это за песня",
        "кто поёт",
    ]
)
async def playing(ctx: Context) -> NowPlaying | NothingPlaying | MusicFailed:
    """What the speaker of the node that asked plays or holds paused: its title, artists and
    album."""
    try:
        now = await ctx.music.playing()
    except MusicError as error:
        return MusicFailed(failure=error.failure)
    if now is None:
        return NothingPlaying()
    return NowPlaying(title=now.title, artists=now.artists, album=now.album, paused=now.paused)


def _playing(now: Playing) -> MusicPlaying:
    return MusicPlaying(title=now.title, artists=now.artists)
