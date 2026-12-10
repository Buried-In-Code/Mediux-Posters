__all__ = ["ImageKind", "MediaType"]

from enum import StrEnum


class ImageKind(StrEnum):
    ALBUM = "album"
    BACKDROP = "backdrop"
    LOGO = "logo"
    POSTER = "poster"
    THUMB = "thumb"
    TITLE_CARD = "title_card"

    def __str__(self) -> str:
        return self.value


class MediaType(StrEnum):
    SHOW = "show"
    COLLECTION = "collection"
    MOVIE = "movie"

    def __str__(self) -> str:
        return self.value
