"""Spotify: plays on the home account's Spotify Connect speakers, one for each node. See
docs/architecture/music.md#spotify."""

from pydantic import BaseModel, Field

from felix_music_spotify import link as linking
from felix_music_spotify.service import Spotify
from felix_music_spotify.web_api import LINKED, Store, WebApi, client
from felix_sdk import MusicService, Plugin, Setup, SetupDone, state_dir


class SpotifyConfig(BaseModel):
    speakers: dict[str, str] = Field(
        default_factory=dict,
        description="The Spotify Connect device each node plays on, by the node's name:"
        ' { mac = "MBP-ILIA" }; a node without one plays on the device playing now',
    )
    duck: float = Field(
        default=0.2,
        ge=0,
        le=1,
        description="The speaker's volume while Felix talks, of its own; 0 pauses",
    )


plugin = Plugin("spotify", config=SpotifyConfig)


@plugin.provider
def music_service(config: SpotifyConfig) -> MusicService:
    """Starts unlinked too: each call then fails as not linked, until `felix setup spotify`."""
    api = WebApi(Store(state_dir("spotify") / LINKED), client())
    return Spotify(api, config.speakers, duck=config.duck)


@plugin.setup
async def link(setup: Setup) -> SetupDone:
    return await linking.link(setup)


@plugin.setup_status
def status() -> str | None:
    return linking.status()
