__all__ = ["Plex"]

import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import ClassVar, Final

from msgspec import DecodeError
from msgspec.json import decode
from requests import Response

from lumora.errors import ServiceError
from lumora.services._base import DEFAULT_TIMEOUT, BaseService
from lumora.services._models import Library
from lumora.services.plex.schemas import Envelope, ErrorEnvelope, Item
from lumora.utils import ImageKind, MediaType

LOGGER = logging.getLogger(__name__)

OVERLAY_LABEL: Final[str] = "Overlay"
LIBRARY_TYPES: Final[dict[str, frozenset[MediaType]]] = {
    "movie": frozenset({MediaType.COLLECTION, MediaType.MOVIE}),
    "show": frozenset({MediaType.SHOW}),
}


class Plex(BaseService):
    name: ClassVar[str] = "Plex"
    auth_header: ClassVar[tuple[str, str]] = ("X-Plex-Token", "{token}")
    image_elements: ClassVar[Mapping[ImageKind, str]] = {
        ImageKind.ALBUM: "squareArts",
        ImageKind.BACKDROP: "arts",
        ImageKind.LOGO: "clearLogos",
        ImageKind.POSTER: "posters",
        ImageKind.TITLE_CARD: "posters",
    }

    def __init__(
        self,
        base_url: str,
        token: str,
        timeout: timedelta = DEFAULT_TIMEOUT,
        *,
        kometa_integration: bool = False,
    ) -> None:
        super().__init__(base_url=base_url, token=token, timeout=timeout)
        self.kometa_integration = kometa_integration
        self._overlay_cleared: set[str] = set()

    def _error_detail(self, response: Response) -> str | None:
        try:
            errors = decode(response.content, type=ErrorEnvelope).errors
        except DecodeError:
            return None
        return errors[0].message if errors and errors[0].message else None

    def _metadata(self, path: str, **params: str | int) -> list[Item]:
        return self._get_json(path, Envelope, **params).media_container.metadata

    def _list_libraries(self) -> list[Library]:
        sections = self._get_json("/library/sections", Envelope).media_container.directory
        return [
            Library(
                id=str(x.key), title=x.title, media_types=LIBRARY_TYPES.get(x.type, frozenset())
            )
            for x in sections
        ]

    def _fetch_items(self, library: Library, media_type: MediaType) -> list[Item]:
        if media_type is not MediaType.COLLECTION:
            return self._metadata(f"/library/sections/{library.id}/all", includeGuids=1)
        stubs = self._metadata(f"/library/sections/{library.id}/collections")
        return [
            detail
            for stub in stubs
            for detail in self._metadata(f"/library/metadata/{stub.id}", includeGuids=1)
        ]

    def _fetch_seasons(self, show_id: str) -> list[Item]:
        return self._metadata(f"/library/metadata/{show_id}/children")

    def _fetch_episodes(self, show_id: str, season_id: str) -> list[Item]:  # noqa: ARG002
        return self._metadata(f"/library/metadata/{season_id}/children")

    def _fetch_collection_movies(self, collection_id: str) -> list[Item]:
        return self._metadata(f"/library/metadata/{collection_id}/children", includeGuids=1)

    def _upload(self, item_id: str, element: str, body: bytes, mime_type: str) -> None:
        self._request(
            "POST",
            f"/library/metadata/{item_id}/{element}",
            headers={"Content-Type": mime_type},
            data=body,
        )
        if self.kometa_integration:
            self._clear_overlay(item_id=item_id)

    def _clear_overlay(self, item_id: str) -> None:
        if item_id in self._overlay_cleared:
            return
        try:
            self._request(
                "PUT", f"/library/metadata/{item_id}", params={"label[].tag.tag-": OVERLAY_LABEL}
            )
        except ServiceError as err:
            LOGGER.warning(
                "[Plex] Unable to remove the '%s' label from %s: %s", OVERLAY_LABEL, item_id, err
            )
        else:
            self._overlay_cleared.add(item_id)
