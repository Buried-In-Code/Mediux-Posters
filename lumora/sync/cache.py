__all__ = ["ArtworkCache", "Record"]

import sqlite3
from pathlib import Path
from typing import Final, Self

from msgspec import Struct

from lumora import get_cache_home
from lumora.utils import ImageKind, MediaType

SCHEMA_VERSION: Final[int] = 2


class Record(Struct, frozen=True):
    image_id: str
    set_type: MediaType
    set_id: int
    creator: str


class ArtworkCache:
    def __init__(self, service: str, path: Path | None = None) -> None:
        self.service = service
        self._conn = sqlite3.connect(path or get_cache_home() / "artwork.sqlite")
        with self._conn:
            if self._conn.execute("PRAGMA user_version;").fetchone()[0] != SCHEMA_VERSION:
                self._conn.execute("DROP TABLE IF EXISTS artwork;")
                self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS artwork (
                    service TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    image_id TEXT NOT NULL,
                    set_type TEXT NOT NULL,
                    set_id INTEGER NOT NULL,
                    creator TEXT NOT NULL,
                    PRIMARY KEY (service, item_id, kind)
                ) WITHOUT ROWID;
                """
            )

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def get(self, item_id: str, kind: ImageKind) -> Record | None:
        row = self._conn.execute(
            "SELECT image_id, set_type, set_id, creator FROM artwork WHERE service = ? AND item_id = ? AND kind = ?;",  # noqa: E501
            (self.service, item_id, kind.value),
        ).fetchone()
        if row is None:
            return None
        image_id, set_type, set_id, creator = row
        return Record(
            image_id=image_id, set_type=MediaType(set_type), set_id=set_id, creator=creator
        )

    def put(self, item_id: str, kind: ImageKind, record: Record) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO artwork VALUES (?, ?, ?, ?, ?, ?, ?);",
                (
                    self.service,
                    item_id,
                    kind.value,
                    record.image_id,
                    record.set_type.value,
                    record.set_id,
                    record.creator,
                ),
            )
