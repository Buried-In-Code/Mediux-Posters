__all__ = [
    "Collection",
    "CollectionSet",
    "CollectionSummary",
    "Creator",
    "Episode",
    "Group",
    "Image",
    "Movie",
    "MovieDetails",
    "MovieSet",
    "Season",
    "SetSummary",
    "Show",
    "ShowSet",
]

from datetime import datetime
from uuid import UUID

from msgspec import Struct


class MediuxStruct(Struct, rename="camel", frozen=True): ...


class Creator(MediuxStruct, frozen=True):
    id: UUID
    username: str


class Image(MediuxStruct, frozen=True):
    id: UUID
    extension: str
    language: str | None
    width: int
    height: int
    file_size: int
    created_at: datetime
    updated_at: datetime
    edition: str | None = None

    @property
    def format(self) -> str:
        return "jpg" if self.extension == "jpeg" else self.extension


class Group(MediuxStruct, frozen=True):
    kind: str
    id: int


class Episode(MediuxStruct, frozen=True):
    id: int
    episode_number: int
    title: str
    titlecard: Image | None


class Season(MediuxStruct, frozen=True):
    id: int
    season_number: int
    poster: Image | None
    backdrop: Image | None
    episodes: list[Episode]


class Show(MediuxStruct, frozen=True):
    id: int
    title: str
    year: int | None
    poster: Image | None
    backdrop: Image | None
    logo: Image | None
    square_art: Image | None
    thumb: Image | None
    seasons: list[Season]


class Movie(MediuxStruct, frozen=True):
    id: int
    title: str
    year: int | None
    poster: Image | None
    backdrop: Image | None
    logo: Image | None
    square_art: Image | None
    thumb: Image | None


class Collection(MediuxStruct, frozen=True):
    id: int
    title: str
    year: int | None
    poster: Image | None
    backdrop: Image | None
    logo: Image | None
    square_art: Image | None
    movies: list[Movie]


class CollectionSummary(MediuxStruct, frozen=True):
    id: int
    title: str


class MovieDetails(MediuxStruct, frozen=True):
    id: int
    title: str
    collection: CollectionSummary | None


class SetSummary(MediuxStruct, frozen=True):
    id: int
    title: str
    creator: Creator
    language: str | None
    download_count: int
    created_at: datetime
    updated_at: datetime


class _Set(SetSummary, frozen=True):
    description: str | None
    group: Group | None


class ShowSet(_Set, frozen=True, tag_field="kind", tag="showSet"):
    show: Show


class MovieSet(_Set, frozen=True, tag_field="kind", tag="movieSet"):
    edition: str | None
    movie: Movie


class CollectionSet(_Set, frozen=True, tag_field="kind", tag="collectionSet"):
    edition: str | None
    collection: Collection
