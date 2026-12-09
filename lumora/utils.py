__all__ = ["ImageKind", "MediaType", "delete_folder", "slugify"]

import logging
import re
import unicodedata
from enum import StrEnum
from pathlib import Path

LOGGER = logging.getLogger(__name__)


class ImageKind(StrEnum):
    ALBUM = "album"
    BACKDROP = "backdrop"
    LOGO = "logo"
    POSTER = "poster"
    TITLE_CARD = "title_card"

    def __str__(self) -> str:
        return self.value


class MediaType(StrEnum):
    SHOW = "show"
    COLLECTION = "collection"
    MOVIE = "movie"

    def __str__(self) -> str:
        return self.value


def delete_folder(folder: Path) -> None:
    if folder.is_dir():
        for entry in folder.iterdir():
            if entry.is_dir():
                delete_folder(folder=entry)
            else:
                entry.unlink(missing_ok=True)
        folder.rmdir()
    else:
        folder.unlink(missing_ok=True)


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^\w\s-]", "", value.lower())
    return re.sub(r"[-\s]+", "-", value).strip("-_")
