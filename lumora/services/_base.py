__all__ = ["DEFAULT_TIMEOUT", "BaseService"]

import logging
import mimetypes
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any, ClassVar, Final, Self, TypeVar

from msgspec import DecodeError
from msgspec.json import decode
from requests import Response, Session
from requests.exceptions import RequestException, Timeout

from lumora import USER_AGENT
from lumora.errors import AuthenticationError, ServiceError
from lumora.services._models import Collection, Episode, Item, Library, Media, Movie, Season, Show
from lumora.utils import ImageKind, MediaType

LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT: Final[timedelta] = timedelta(seconds=60)
MEDIA_CLASSES: Final[dict[MediaType, type[Media]]] = {
    MediaType.COLLECTION: Collection,
    MediaType.MOVIE: Movie,
    MediaType.SHOW: Show,
}
T = TypeVar("T")
M = TypeVar("M", bound=Media)


class BaseService(ABC):
    name: ClassVar[str]
    auth_header: ClassVar[tuple[str, str]]
    image_elements: ClassVar[Mapping[ImageKind, str]]

    def __init__(self, base_url: str, token: str, timeout: timedelta = DEFAULT_TIMEOUT) -> None:
        header, template = self.auth_header
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout.total_seconds()
        self._session = Session()
        self._session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
                header: template.format(token=token),
            }
        )
        self._libraries: list[Library] | None = None
        self._media: dict[tuple[str, MediaType], list[Media]] = {}

    def close(self) -> None:
        self._session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Response:
        try:
            response = self._session.request(
                method,
                f"{self.base_url}{path}",
                timeout=self.timeout,
                allow_redirects=False,
                **kwargs,
            )
        except Timeout as err:
            raise ServiceError(f"{self.name} took too long to respond") from err
        except RequestException as err:
            raise ServiceError(f"Unable to connect to {self.name} at '{self.base_url}'") from err
        if not 200 <= response.status_code < 300:
            raise self._error(response=response)
        return response

    def _error(self, response: Response) -> ServiceError:
        status = response.status_code
        message = f"{status} {response.reason}"
        if detail := self._error_detail(response=response):
            message = f"{message}: {detail}"
        if status in (401, 403):
            return AuthenticationError(f"{self.name} rejected the token ({message})")
        return ServiceError(f"{self.name} returned {message}")

    def _error_detail(self, response: Response) -> str | None:  # noqa: ARG002
        return None

    def _get_json(self, path: str, type_: type[T], **params: str | int) -> T:
        response = self._request("GET", path, params=params)
        try:
            return decode(response.content, type=type_, strict=False)
        except DecodeError as err:
            raise ServiceError(f"Unexpected response from {self.name} for '{path}': {err}") from err

    @abstractmethod
    def _list_libraries(self) -> list[Library]: ...

    @abstractmethod
    def _fetch_items(self, library: Library, media_type: MediaType) -> Iterable[Item]: ...

    @abstractmethod
    def _fetch_seasons(self, show_id: str) -> Iterable[Item]: ...

    @abstractmethod
    def _fetch_episodes(self, show_id: str, season_id: str) -> Iterable[Item]: ...

    def _fetch_collection_movies(self, collection_id: str) -> Iterable[Item]:  # noqa: ARG002
        return []

    @abstractmethod
    def _upload(self, item_id: str, element: str, body: bytes, mime_type: str) -> None: ...

    @property
    def image_kinds(self) -> frozenset[ImageKind]:
        return frozenset(self.image_elements)

    def _get_libraries(self) -> list[Library]:
        if self._libraries is None:
            self._libraries = self._list_libraries()
        return self._libraries

    def _to_media(self, cls: type[M], items: Iterable[Item]) -> list[M]:
        output = []
        for item in items:
            if (tmdb_id := item.tmdb_id) is None:
                LOGGER.debug("[%s] Skipping '%s': no TMDB id", self.name, item.title)
                continue
            output.append(cls(id=item.id, title=item.title, tmdb_id=tmdb_id, year=item.year))
        return output

    def _get_media(self, library: Library, media_type: MediaType) -> list[Media]:
        key = (library.id, media_type)
        if key not in self._media:
            items = self._fetch_items(library=library, media_type=media_type)
            self._media[key] = self._to_media(MEDIA_CLASSES[media_type], items)
        return self._media[key]

    def validate(self) -> bool:
        try:
            self._get_libraries()
        except ServiceError as err:
            LOGGER.warning("[%s] %s", self.name, err)
            return False
        return True

    def iter_media(
        self, media_type: MediaType, skip_libraries: Iterable[str] = ()
    ) -> Iterator[Media]:
        skipped = frozenset(skip_libraries)
        for library in self._get_libraries():
            if media_type in library.media_types and library.title not in skipped:
                yield from self._get_media(library=library, media_type=media_type)

    def list_seasons(self, show_id: str) -> list[Season]:
        items = self._fetch_seasons(show_id=show_id)
        return [Season(id=x.id, number=x.number) for x in items if x.number is not None]

    def list_episodes(self, show_id: str, season_id: str) -> list[Episode]:
        items = self._fetch_episodes(show_id=show_id, season_id=season_id)
        return [Episode(id=x.id, number=x.number) for x in items if x.number is not None]

    def list_collection_movies(self, collection_id: str) -> list[Movie]:
        return self._to_media(Movie, self._fetch_collection_movies(collection_id=collection_id))

    def upload_image(self, item_id: str, image: Path, kind: ImageKind) -> None:
        if (element := self.image_elements.get(kind)) is None:
            raise ServiceError(f"{self.name} does not support '{kind}' images")
        try:
            body = image.read_bytes()
        except OSError as err:
            raise ServiceError(f"Unable to read '{image}': {err}") from err
        mime_type = mimetypes.guess_type(image)[0] or "image/jpeg"
        self._upload(item_id=item_id, element=element, body=body, mime_type=mime_type)

    def list(self, media_type: MediaType, skip_libraries: Iterable[str] = ()) -> list[Media]:
        return list(self.iter_media(media_type=media_type, skip_libraries=skip_libraries))

    def get(self, media_type: MediaType, tmdb_id: int) -> Media | None:
        items = self.iter_media(media_type=media_type)
        return next((x for x in items if x.tmdb_id == tmdb_id), None)
