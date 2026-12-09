__all__ = ["Collection", "Episode", "Item", "Library", "Media", "Movie", "Season", "Show"]

from typing import Protocol

from msgspec import Struct

from lumora.utils import MediaType


class Library(Struct, frozen=True, kw_only=True):
    id: str
    title: str
    media_types: frozenset[MediaType]


class Media(Struct, frozen=True, kw_only=True):
    id: str
    title: str
    tmdb_id: int
    year: int | None = None

    @property
    def display_name(self) -> str:
        if not self.year or self.title.endswith(f"({self.year})"):
            return self.title
        return f"{self.title} ({self.year})"


class Show(Media, frozen=True): ...


class Movie(Media, frozen=True): ...


class Collection(Media, frozen=True): ...


class Season(Struct, frozen=True, kw_only=True):
    id: str
    number: int


class Episode(Struct, frozen=True, kw_only=True):
    id: str
    number: int


class Item(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def title(self) -> str: ...
    @property
    def number(self) -> int | None: ...
    @property
    def year(self) -> int | None: ...
    @property
    def tmdb_id(self) -> int | None: ...
