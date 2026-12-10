__all__ = ["Envelope", "ErrorEnvelope", "Item", "Section"]

from collections.abc import Iterable

from msgspec import Struct, field


class PlexStruct(Struct, rename="camel"): ...


class Guid(PlexStruct):
    id: str


class Tag(PlexStruct):
    tag: str


class Section(PlexStruct):
    key: str
    title: str = ""
    type: str = ""


class Item(PlexStruct):
    rating_key: int
    title: str = ""
    number: int | None = field(default=None, name="index")
    year: int | None = None
    guids: list[Guid] = field(default_factory=list, name="Guid")
    labels: list[Tag] = field(default_factory=list, name="Label")

    @property
    def id(self) -> str:
        return str(self.rating_key)

    @property
    def tmdb_id(self) -> int | None:
        guids = (x.id.removeprefix("tmdb://") for x in self.guids if x.id.startswith("tmdb://"))
        labels = (x.tag[5:] for x in self.labels if x.tag.casefold().startswith("tmdb-"))
        return _first_id(guids) or _first_id(labels)


class Container(PlexStruct, rename="pascal"):
    directory: list[Section] = field(default_factory=list)
    metadata: list[Item] = field(default_factory=list)


class Envelope(PlexStruct, rename="pascal"):
    media_container: Container


class Error(PlexStruct):
    message: str = ""


class ErrorEnvelope(PlexStruct):
    errors: list[Error] = field(default_factory=list)


def _first_id(values: Iterable[str]) -> int | None:
    return next((int(x) for x in values if x.isascii() and x.isdecimal()), None)
