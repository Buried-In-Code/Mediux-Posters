__all__ = ["MediaSet", "Syncer"]

import logging
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import partial
from operator import attrgetter
from typing import Any, Final

from prompt_toolkit.styles import Style
from questionary import Choice, select

from lumora.console import CONSOLE
from lumora.errors import ServiceError
from lumora.mediux import (
    CollectionSet,
    Episode as MediuxEpisode,
    Image,
    Mediux,
    Movie as MediuxMovie,
    MovieSet,
    Season as MediuxSeason,
    SetSummary,
    ShowSet,
)
from lumora.services import BaseService, Media
from lumora.settings import Settings
from lumora.sync.cache import ArtworkCache, Record
from lumora.utils import ImageKind, MediaType

LOGGER = logging.getLogger(__name__)

MediaSet = ShowSet | MovieSet | CollectionSet
Locator = Callable[[Any], Image | None]
Candidate = tuple[MediaType, SetSummary]

MAX_IMAGE_SIZE: Final[int] = 10_000_000
SET_TYPES: Final[dict[type[MediaSet], MediaType]] = {
    ShowSet: MediaType.SHOW,
    MovieSet: MediaType.MOVIE,
    CollectionSet: MediaType.COLLECTION,
}
TITLE_IMAGES: Final[dict[ImageKind, str]] = {
    ImageKind.POSTER: "poster",
    ImageKind.BACKDROP: "backdrop",
    ImageKind.LOGO: "logo",
    ImageKind.ALBUM: "square_art",
    ImageKind.THUMB: "thumb",
}
SEASON_IMAGES: Final[dict[ImageKind, str]] = {
    ImageKind.POSTER: "poster",
    ImageKind.BACKDROP: "backdrop",
}
EPISODE_IMAGES: Final[dict[ImageKind, str]] = {ImageKind.TITLE_CARD: "titlecard"}


@dataclass(frozen=True, slots=True)
class Slot:
    item_id: str
    kind: ImageKind
    label: str
    locate: Locator

    @property
    def key(self) -> tuple[str, ImageKind]:
        return self.item_id, self.kind


class Syncer:
    def __init__(
        self,
        service: BaseService,
        mediux: Mediux,
        cache: ArtworkCache,
        settings: Settings,
        *,
        interactive: bool = False,
        force: bool = False,
    ) -> None:
        self.service = service
        self.mediux = mediux
        self.cache = cache
        self.settings = settings
        self.interactive = interactive
        self.force = force
        self._priority = {x.casefold(): i for i, x in enumerate(settings.priority_usernames)}
        self._excluded = frozenset(x.casefold() for x in settings.exclude_usernames)
        self._mediux: dict[
            MediaType, tuple[Callable[..., list[SetSummary]], Callable[[int], MediaSet | None]]
        ] = {
            MediaType.SHOW: (mediux.list_show_sets, mediux.get_show_set),
            MediaType.MOVIE: (mediux.list_movie_sets, mediux.get_movie_set),
            MediaType.COLLECTION: (mediux.list_collection_sets, mediux.get_collection_set),
        }

    def sync(self, media_type: MediaType, skip_libraries: Iterable[str] = ()) -> None:
        with CONSOLE.status(rf"\[{self.service.name}] Fetching {media_type} media"):
            try:
                media = list(self.service.iter_media(media_type, skip_libraries=skip_libraries))
            except ServiceError as err:
                LOGGER.error("[%s] %s", self.service.name, err)
                return
        for idx, item in enumerate(media, start=1):
            CONSOLE.print(rf"[{idx}/{len(media)}] {item.display_name} \[tmdb-{item.tmdb_id}]")
            try:
                self.sync_media(media_type=media_type, media=item)
            except ServiceError as err:
                LOGGER.error("Unable to sync '%s': %s", item.display_name, err)

    def sync_media(self, media_type: MediaType, media: Media) -> None:
        with CONSOLE.status(r"\[Mediux] Searching for sets"):
            candidates = self._candidates(media_type=media_type, tmdb_id=media.tmdb_id)
        if not candidates:
            return
        slots = self._slots(media_type=media_type, media=media)
        records = {x.key: record for x in slots if (record := self.cache.get(*x.key))}
        ordered = self._order(
            candidates=candidates, sticky={(x.set_type, x.set_id) for x in records.values()}
        )
        self._fill(slots=slots, records=records, media_sets=self._fetch(candidates=ordered))

    def apply_set(self, media_set: MediaSet) -> None:
        set_type = SET_TYPES[type(media_set)]
        targets = [(set_type, getattr(media_set, set_type.value).id)]
        if isinstance(media_set, CollectionSet):
            targets += [(MediaType.MOVIE, x.id) for x in media_set.collection.movies]
        slots = []
        for media_type, tmdb_id in targets:
            if media := self.service.get(media_type=media_type, tmdb_id=tmdb_id):
                slots += self._slots(media_type=media_type, media=media)
            else:
                LOGGER.warning(
                    "[%s] No %s found with tmdb-%d", self.service.name, media_type, tmdb_id
                )
        self._fill(slots=slots, records={}, media_sets=[media_set], force=True)

    def _candidates(self, media_type: MediaType, tmdb_id: int) -> list[Candidate]:
        sources = [(media_type, tmdb_id)]
        movie = self.mediux.get_movie(tmdb_id=tmdb_id) if media_type is MediaType.MOVIE else None
        if movie and movie.collection:
            sources.append((MediaType.COLLECTION, movie.collection.id))
        return [
            (set_type, summary)
            for set_type, source_id in sources
            for summary in self._mediux[set_type][0](source_id, exclude_usernames=self._excluded)
            if not self.settings.only_priority_usernames
            or summary.creator.username.casefold() in self._priority
        ]

    def _rank(self, creator: str) -> int:
        name = creator.casefold()
        if name in self._excluded:
            return len(self._priority) + 1
        return self._priority.get(name, len(self._priority))

    def _precedence(self, set_type: MediaType, creator: str) -> tuple[int, int]:
        return 0 if set_type is MediaType.COLLECTION else 1, self._rank(creator)

    def _order(
        self, candidates: list[Candidate], sticky: set[tuple[MediaType, int]]
    ) -> list[Candidate]:
        chosen = self._choose(candidates=candidates) if self.interactive else set()
        return sorted(
            candidates,
            key=lambda x: (
                *self._precedence(x[0], x[1].creator.username),
                0 if (x[0], x[1].id) in chosen else 1 if (x[0], x[1].id) in sticky else 2,
            ),
        )

    def _choose(self, candidates: list[Candidate]) -> set[tuple[MediaType, int]]:
        grouped: dict[tuple[MediaType, str], list[SetSummary]] = {}
        for set_type, summary in candidates:
            if summary.creator.username.casefold() in self._priority:
                grouped.setdefault((set_type, summary.creator.username), []).append(summary)
        chosen = set()
        for (set_type, creator), sets in grouped.items():
            if len(sets) < 2:
                continue
            selected = select(
                f"Multiple {set_type} sets found from '{creator}'",
                choices=[
                    Choice(
                        title=[("class:dim", f"{x.id} | "), ("class:title", x.title)], value=x.id
                    )
                    for x in sets
                ],
                style=Style([("dim", "dim")]),
            ).ask()
            if selected is None:
                raise SystemExit(1)
            chosen.add((set_type, selected))
        return chosen

    def _fetch(self, candidates: list[Candidate]) -> Iterator[MediaSet]:
        for set_type, summary in candidates:
            try:
                with CONSOLE.status(rf"\[Mediux] Fetching '{summary.title}'"):
                    media_set = self._mediux[set_type][1](summary.id)
            except ServiceError as err:
                LOGGER.error("[Mediux] Unable to fetch %s set %d: %s", set_type, summary.id, err)
                continue
            if media_set:
                yield media_set

    def _fill(
        self,
        slots: list[Slot],
        records: dict[tuple[str, ImageKind], Record],
        media_sets: Iterable[MediaSet],
        force: bool | None = None,
    ) -> None:
        pending = slots
        for media_set in media_sets:
            remaining = []
            for slot in pending:
                image = slot.locate(media_set)
                if image is None or (as_jpg := self._as_jpg(slot=slot, image=image)) is None:
                    remaining.append(slot)
                else:
                    self._apply(
                        slot=slot,
                        image=image,
                        as_jpg=as_jpg,
                        media_set=media_set,
                        record=records.get(slot.key),
                        force=self.force if force is None else force,
                    )
            pending = remaining
            if not pending:
                return

    def _as_jpg(self, slot: Slot, image: Image) -> bool | None:
        if image.format in self.service.mime_types and image.file_size < MAX_IMAGE_SIZE:
            return False
        if slot.kind is ImageKind.LOGO or image.format == "svg":
            LOGGER.debug(
                "Skipping %s for '%s': %s can't use the %s image and Mediux has no JPG copy",
                slot.kind,
                slot.label,
                self.service.name,
                image.format,
            )
            return None
        return True

    def _apply(
        self,
        *,
        slot: Slot,
        image: Image,
        as_jpg: bool,
        media_set: MediaSet,
        record: Record | None,
        force: bool,
    ) -> None:
        set_type = SET_TYPES[type(media_set)]
        creator = media_set.creator.username
        if record and not force:
            if record.image_id == str(image.id):
                return
            if (record.set_type, record.set_id) != (set_type, media_set.id) and self._precedence(
                record.set_type, record.creator
            ) <= self._precedence(set_type, creator):
                return
        path = self.settings.covers.path / f"{image.id}.{'jpg' if as_jpg else image.format}"
        try:
            if not path.exists():
                self.mediux.download_image(
                    image=image, output=path, parent_str=slot.label, as_jpg=as_jpg
                )
            self.service.upload_image(item_id=slot.item_id, image=path, kind=slot.kind)
        except ServiceError as err:
            LOGGER.error("Unable to update %s for '%s': %s", slot.kind, slot.label, err)
            return
        finally:
            if not self.settings.covers.store:
                path.unlink(missing_ok=True)
        self.cache.put(
            *slot.key,
            record=Record(
                image_id=str(image.id), set_type=set_type, set_id=media_set.id, creator=creator
            ),
        )
        LOGGER.info(
            "Updated %s for '%s' from '%s' by %s", slot.kind, slot.label, media_set.title, creator
        )

    def _slots(self, media_type: MediaType, media: Media) -> list[Slot]:
        find = (
            partial(_find_movie, tmdb_id=media.tmdb_id)
            if media_type is MediaType.MOVIE
            else attrgetter(media_type.value)
        )
        slots = self._item_slots(
            item_id=media.id, label=media.display_name, images=TITLE_IMAGES, find=find
        )
        if media_type is MediaType.SHOW:
            with CONSOLE.status(rf"\[{self.service.name}] Fetching '{media.display_name}' seasons"):
                slots += self._show_children(media=media)
        return slots

    def _show_children(self, media: Media) -> list[Slot]:
        slots = []
        for season in self.service.list_seasons(show_id=media.id):
            label = f"{media.display_name} S{season.number:02}"
            slots += self._item_slots(
                item_id=season.id,
                label=label,
                images=SEASON_IMAGES,
                find=partial(_find_season, number=season.number),
            )
            for episode in self.service.list_episodes(show_id=media.id, season_id=season.id):
                slots += self._item_slots(
                    item_id=episode.id,
                    label=f"{label}E{episode.number:02}",
                    images=EPISODE_IMAGES,
                    find=partial(_find_episode, season=season.number, episode=episode.number),
                )
        return slots

    def _item_slots(
        self,
        item_id: str,
        label: str,
        images: dict[ImageKind, str],
        find: Callable[[Any], object | None],
    ) -> list[Slot]:
        return [
            Slot(item_id=item_id, kind=kind, label=label, locate=_locator(find=find, field=field))
            for kind, field in images.items()
            if kind in self.service.image_kinds
        ]


def _locator(find: Callable[[Any], object | None], field: str) -> Locator:
    def locate(media_set: MediaSet) -> Image | None:
        target = find(media_set)
        return None if target is None else getattr(target, field, None)

    return locate


def _find_season(media_set: ShowSet, number: int) -> MediuxSeason | None:
    return next((x for x in media_set.show.seasons if x.season_number == number), None)


def _find_episode(media_set: ShowSet, season: int, episode: int) -> MediuxEpisode | None:
    found = _find_season(media_set=media_set, number=season)
    if found is None:
        return None
    return next((x for x in found.episodes if x.episode_number == episode), None)


def _find_movie(media_set: MovieSet | CollectionSet, tmdb_id: int) -> MediuxMovie | None:
    if isinstance(media_set, MovieSet):
        return media_set.movie
    return next((x for x in media_set.collection.movies if x.id == tmdb_id), None)
