__all__ = ["ImageKind", "MediaType", "write_atomic"]

import os
import stat
import tempfile
from contextlib import suppress
from enum import StrEnum
from pathlib import Path


class ImageKind(StrEnum):
    ALBUM = "album"
    BACKDROP = "backdrop"
    LOGO = "logo"
    POSTER = "poster"
    THUMB = "thumb"
    TITLE_CARD = "title_card"

    def __str__(self) -> str:
        return self.value

    @property
    def label(self) -> str:
        return self.value.replace("_", " ")


class MediaType(StrEnum):
    SHOW = "show"
    COLLECTION = "collection"
    MOVIE = "movie"

    def __str__(self) -> str:
        return self.value


def write_atomic(path: Path, content: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            os.fsync(stream.fileno())
        with suppress(FileNotFoundError):
            Path(tmp).chmod(stat.S_IMODE(path.stat().st_mode))
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
