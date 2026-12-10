__all__ = ["Jellyfin"]

from base64 import b64encode
from collections.abc import Mapping
from typing import ClassVar, Final

from msgspec import DecodeError
from msgspec.json import decode
from requests import Response

from lumora.services._base import BaseService
from lumora.services._models import Library
from lumora.services.jellyfin.schemas import Folders, Item, Items, ProblemDetails
from lumora.utils import ImageKind, MediaType

LIBRARY_TYPES: Final[dict[str, frozenset[MediaType]]] = {
    "movies": frozenset({MediaType.MOVIE}),
    "tvshows": frozenset({MediaType.SHOW}),
}
ITEM_TYPES: Final[dict[MediaType, str]] = {MediaType.MOVIE: "Movie", MediaType.SHOW: "Series"}


class Jellyfin(BaseService):
    name: ClassVar[str] = "Jellyfin"
    auth_header: ClassVar[tuple[str, str]] = ("Authorization", 'MediaBrowser Token="{token}"')
    image_elements: ClassVar[Mapping[ImageKind, str]] = {
        ImageKind.BACKDROP: "Backdrop",
        ImageKind.LOGO: "Logo",
        ImageKind.POSTER: "Primary",
        ImageKind.THUMB: "Thumb",
        ImageKind.TITLE_CARD: "Primary",
    }
    mime_types: ClassVar[Mapping[str, str]] = {
        "jpg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp",
    }

    def _error_detail(self, response: Response) -> str | None:
        try:
            problem = decode(response.content, type=ProblemDetails)
        except DecodeError:
            return None
        return problem.detail or problem.title or None

    def _list_libraries(self) -> list[Library]:
        folders = self._get_json("/Library/MediaFolders", Folders).items
        return [
            Library(
                id=x.id,
                title=x.name,
                media_types=LIBRARY_TYPES.get(x.collection_type or "", frozenset()),
            )
            for x in folders
        ]

    def _fetch_items(self, library: Library, media_type: MediaType) -> list[Item]:
        return self._get_json(
            "/Items",
            Items,
            parentId=library.id,
            includeItemTypes=ITEM_TYPES[media_type],
            recursive="true",
            hasTmdbId="true",
            fields="ProviderIds",
        ).items

    def _fetch_seasons(self, show_id: str) -> list[Item]:
        return self._get_json(f"/Shows/{show_id}/Seasons", Items).items

    def _fetch_episodes(self, show_id: str, season_id: str) -> list[Item]:
        return self._get_json(f"/Shows/{show_id}/Episodes", Items, seasonId=season_id).items

    def _upload(self, item_id: str, element: str, body: bytes, mime_type: str) -> None:
        # Jellyfin expects the image body base64-encoded, with the real mime type as Content-Type.
        self._request(
            "POST",
            f"/Items/{item_id}/Images/{element}",
            headers={"Content-Type": mime_type},
            data=b64encode(body),
        )
