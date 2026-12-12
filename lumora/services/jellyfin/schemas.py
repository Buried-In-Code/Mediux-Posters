__all__ = ["Folders", "Item", "Items", "ProblemDetails"]

from msgspec import Struct, field


class JellyfinStruct(Struct, rename="pascal"): ...


class Folder(JellyfinStruct):
    id: str
    name: str
    collection_type: str | None = None


class Folders(JellyfinStruct):
    items: list[Folder] = field(default_factory=list)


class Item(JellyfinStruct):
    id: str
    title: str = field(default="", name="Name")
    number: int | None = field(default=None, name="IndexNumber")
    year: int | None = field(default=None, name="ProductionYear")
    provider_ids: dict[str, str | None] = field(default_factory=dict)

    @property
    def tmdb_id(self) -> int | None:
        value = next((v for k, v in self.provider_ids.items() if k.casefold() == "tmdb"), None)
        return int(value) if value and value.isascii() and value.isdecimal() else None


class Items(JellyfinStruct):
    items: list[Item] = field(default_factory=list)


class ProblemDetails(Struct):
    title: str = ""
    detail: str = ""
