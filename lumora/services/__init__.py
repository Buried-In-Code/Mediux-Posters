__all__ = [
    "BaseService",
    "Collection",
    "Episode",
    "Jellyfin",
    "Library",
    "Media",
    "Movie",
    "Plex",
    "Season",
    "ServiceName",
    "Show",
    "create_service",
]

from enum import StrEnum

from lumora.errors import ServiceError
from lumora.services._base import BaseService
from lumora.services._models import Collection, Episode, Library, Media, Movie, Season, Show
from lumora.services.jellyfin import Jellyfin
from lumora.services.plex import Plex
from lumora.settings import Settings


class ServiceName(StrEnum):
    JELLYFIN = "jellyfin"
    PLEX = "plex"

    def __str__(self) -> str:
        return self.value


def create_service(name: ServiceName, settings: Settings) -> BaseService:
    config = getattr(settings.services, name.value)
    if not config.base_url or not config.token:
        raise ServiceError(
            f"Set 'services.{name}.base-url' and 'services.{name}.token' to use {name}"
        )
    if name is ServiceName.PLEX:
        return Plex(
            base_url=config.base_url,
            token=config.token,
            kometa_integration=settings.kometa_integration,
        )
    return Jellyfin(base_url=config.base_url, token=config.token)
