import os
import uuid
from collections.abc import Collection, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Self

import pytest
from msgspec import convert

from lumora.errors import ServiceError
from lumora.mediux import CollectionSet, Image, MovieDetails, MovieSet, SetSummary, ShowSet
from lumora.services import Episode, Library, Media, Season
from lumora.sync import MediaSet
from lumora.utils import ImageKind, MediaType

TIMESTAMP = "2026-01-01T00:00:00.000Z"


def modes(*env: str) -> list:
    missing = [x for x in env if not os.getenv(x)]
    return [
        "mocked",
        pytest.param(
            "online",
            marks=pytest.mark.skipif(bool(missing), reason=f"Set {', '.join(missing)} to run"),
        ),
    ]


def image(tag: str, extension: str = "jpg", file_size: int = 1) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, tag)),
        "extension": extension,
        "language": "en",
        "width": 1,
        "height": 1,
        "fileSize": file_size,
        "createdAt": TIMESTAMP,
        "updatedAt": TIMESTAMP,
    }


def image_id(tag: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, tag))


def _summary(set_id: int, creator: str) -> dict[str, Any]:
    return {
        "id": set_id,
        "title": f"Set {set_id}",
        "creator": {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, creator)), "username": creator},
        "language": "en",
        "downloadCount": 0,
        "createdAt": TIMESTAMP,
        "updatedAt": (datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=set_id)).isoformat(),
    }


def _title(tmdb_id: int, images: dict[str, dict[str, Any]]) -> dict[str, Any]:
    empty = dict.fromkeys(("poster", "backdrop", "logo", "squareArt", "thumb"))
    return {"id": tmdb_id, "title": f"Title {tmdb_id}", "year": 2000, **empty, **images}


def movie_set(set_id: int, creator: str, tmdb_id: int, **images: dict[str, Any]) -> MovieSet:
    body = {
        **_summary(set_id, creator),
        "kind": "movieSet",
        "description": None,
        "group": None,
        "edition": None,
        "movie": _title(tmdb_id, images),
    }
    return convert(body, MovieSet)


def collection_set(
    set_id: int,
    creator: str,
    tmdb_id: int,
    movies: dict[int, dict[str, dict[str, Any]]],
    **images: dict[str, Any],
) -> CollectionSet:
    collection = _title(tmdb_id, images)
    collection.pop("thumb")
    collection["movies"] = [_title(k, v) for k, v in movies.items()]
    body = {
        **_summary(set_id, creator),
        "kind": "collectionSet",
        "description": None,
        "group": None,
        "edition": None,
        "collection": collection,
    }
    return convert(body, CollectionSet)


def show_set(
    set_id: int,
    creator: str,
    tmdb_id: int,
    seasons: dict[int, dict[str, Any]] | None = None,
    **images: dict[str, Any],
) -> ShowSet:
    show = _title(tmdb_id, images)
    show["seasons"] = [
        {
            "id": number,
            "seasonNumber": number,
            "poster": season.get("poster"),
            "backdrop": None,
            "episodes": [
                {"id": n, "episodeNumber": n, "title": f"E{n}", "titlecard": card}
                for n, card in season.get("episodes", {}).items()
            ],
        }
        for number, season in (seasons or {}).items()
    ]
    body = {**_summary(set_id, creator), "kind": "showSet", "description": None, "group": None}
    return convert({**body, "show": show}, ShowSet)


class FakeMediux:
    def __init__(self) -> None:
        self.sets: dict[tuple[MediaType, int], MediaSet] = {}
        self.listings: dict[tuple[MediaType, int], list[int]] = {}
        self.collections: dict[int, int] = {}
        self.fetched: list[int] = []
        self.downloads: list[tuple[str, bool]] = []
        self.broken_images: set[str] = set()

    def add(self, media_set: MediaSet) -> MediaSet:
        set_type = {ShowSet: MediaType.SHOW, MovieSet: MediaType.MOVIE}.get(
            type(media_set), MediaType.COLLECTION
        )
        tmdb_id = getattr(media_set, set_type.value).id
        self.sets[set_type, media_set.id] = media_set
        self.listings.setdefault((set_type, tmdb_id), []).append(media_set.id)
        return media_set

    def _list(
        self, set_type: MediaType, tmdb_id: int, excluded: Collection[str]
    ) -> list[SetSummary]:
        summaries = [self.sets[set_type, x] for x in self.listings.get((set_type, tmdb_id), [])]
        return [
            convert(_summary(x.id, x.creator.username), SetSummary)
            for x in summaries
            if x.creator.username.casefold() not in excluded
        ]

    def list_show_sets(
        self, tmdb_id: int, exclude_usernames: Collection[str] = ()
    ) -> list[SetSummary]:
        return self._list(MediaType.SHOW, tmdb_id, exclude_usernames)

    def list_movie_sets(
        self, tmdb_id: int, exclude_usernames: Collection[str] = ()
    ) -> list[SetSummary]:
        return self._list(MediaType.MOVIE, tmdb_id, exclude_usernames)

    def list_collection_sets(
        self, tmdb_id: int, exclude_usernames: Collection[str] = ()
    ) -> list[SetSummary]:
        return self._list(MediaType.COLLECTION, tmdb_id, exclude_usernames)

    def _get(self, set_type: MediaType, set_id: int) -> MediaSet | None:
        self.fetched.append(set_id)
        return self.sets.get((set_type, set_id))

    def get_show_set(self, set_id: int) -> MediaSet | None:
        return self._get(MediaType.SHOW, set_id)

    def get_movie_set(self, set_id: int) -> MediaSet | None:
        return self._get(MediaType.MOVIE, set_id)

    def get_collection_set(self, set_id: int) -> MediaSet | None:
        return self._get(MediaType.COLLECTION, set_id)

    def get_movie(self, tmdb_id: int) -> MovieDetails:
        collection_id = self.collections.get(tmdb_id)
        collection = {"id": collection_id, "title": "Collection"} if collection_id else None
        return convert({"id": tmdb_id, "title": "Movie", "collection": collection}, MovieDetails)

    def download_image(
        self,
        image: Image,
        output: Path,
        description: str,  # noqa: ARG002
        *,
        as_jpg: bool = False,
    ) -> None:
        if str(image.id) in self.broken_images:
            raise ServiceError(f"Unable to download {image.id}")
        self.downloads.append((str(image.id), as_jpg))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"image")


class FakeService:
    name = "Fake"

    def __init__(
        self,
        image_kinds: frozenset[ImageKind] = frozenset({ImageKind.POSTER, ImageKind.BACKDROP}),
        mime_types: dict[str, str] | None = None,
    ) -> None:
        self.image_kinds = image_kinds
        self.mime_types = mime_types or {"jpg": "image/jpeg", "png": "image/png"}
        self.media: dict[MediaType, dict[str, list[Media]]] = {}
        self.broken_libraries: set[str] = set()
        self.broken_items: set[str] = set()
        self.seasons: dict[str, list[Season]] = {}
        self.episodes: dict[str, list[Episode]] = {}
        self.uploads: list[tuple[str, ImageKind, str]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None: ...

    def libraries(self, media_type: MediaType, skip_libraries: Iterable[str] = ()) -> list[Library]:
        if media_type in self.broken_libraries:
            raise ServiceError(f"Unable to list {media_type} libraries")
        return [
            Library(id=name, title=name, media_types=frozenset({media_type}))
            for name in self.media.get(media_type, {})
            if name not in skip_libraries
        ]

    def library_media(self, library: Library, media_type: MediaType) -> list[Media]:
        if library.title in self.broken_libraries:
            raise ServiceError(f"Unable to list '{library.title}'")
        return self.media[media_type][library.title]

    def find(self, media_type: MediaType, tmdb_id: int) -> list[Media]:
        return [
            x
            for items in self.media.get(media_type, {}).values()
            for x in items
            if x.tmdb_id == tmdb_id
        ]

    def list_seasons(self, show_id: str) -> list[Season]:
        return self.seasons.get(show_id, [])

    def list_episodes(self, show_id: str, season_id: str) -> list[Episode]:  # noqa: ARG002
        return self.episodes.get(season_id, [])

    def upload_image(self, item_id: str, image: Path, kind: ImageKind) -> None:
        assert image.exists()
        if item_id in self.broken_items:
            raise ServiceError(f"Unable to upload to {item_id}")
        self.uploads.append((item_id, kind, image.stem))
