__all__ = ["MediaSet", "Syncer"]

import logging
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import partial
from itertools import groupby
from operator import attrgetter
from typing import Any, Final

from prompt_toolkit.styles import Style
from questionary import Choice, select
from rich.markup import escape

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
from lumora.mediux.service import WEB_BASE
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
    name: str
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
        self.failures = 0
        self._chosen: set[tuple[MediaType, int]] = set()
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
        try:
            libraries = self.service.libraries(media_type=media_type, skip_libraries=skip_libraries)
        except Exception as err:  # noqa: BLE001
            self._failed(target=f"{self.service.name} libraries", err=err)
            return
        for library in libraries:
            try:
                with CONSOLE.status(rf"\[{self.service.name}] Fetching '{escape(library.title)}'"):
                    media = self.service.library_media(library=library, media_type=media_type)
            except Exception as err:  # noqa: BLE001
                self._failed(target=f"the '{library.title}' library", err=err)
                continue
            for idx, item in enumerate(media, start=1):
                _print_media(idx=idx, total=len(media), media=item)
                try:
                    self.sync_media(media_type=media_type, media=item)
                except Exception as err:  # noqa: BLE001
                    self._failed(target=f"'{item.display_name}'", err=err)

    def sync_media(self, media_type: MediaType, media: Media) -> None:
        with CONSOLE.status(r"\[Mediux] Searching for sets"):
            candidates = self._candidates(media_type=media_type, tmdb_id=media.tmdb_id)
        if not candidates:
            return
        slots = self._slots(media_type=media_type, media=media)
        records = {x.key: record for x in slots if (record := self.cache.get(*x.key))}
        ordered = self._order(candidates=candidates)
        pending = slots
        for (set_type, creator), group in groupby(
            ordered, key=lambda x: (x[0], x[1].creator.username.casefold())
        ):
            summaries = [x for _, x in group]
            if self.interactive and creator in self._priority and len(summaries) > 1:
                pending = self._fill_interactive(
                    set_type=set_type, summaries=summaries, slots=pending, records=records
                )
            else:
                for media_set in self._fetch(set_type=set_type, summaries=summaries):
                    pending = self._fill(slots=pending, media_set=media_set, records=records)
                    if not pending:
                        break
            if not pending:
                return

    def apply_set(self, media_set: MediaSet) -> None:
        set_type = SET_TYPES[type(media_set)]
        targets = [(set_type, getattr(media_set, set_type.value).id)]
        if isinstance(media_set, CollectionSet):
            targets += [(MediaType.MOVIE, x.id) for x in media_set.collection.movies]
        matches: list[tuple[MediaType, Media]] = []
        for media_type, tmdb_id in targets:
            try:
                found = self.service.find(media_type=media_type, tmdb_id=tmdb_id)
            except Exception as err:  # noqa: BLE001
                self._failed(target=f"{media_type} tmdb-{tmdb_id}", err=err)
                continue
            if not found:
                LOGGER.warning(
                    "[%s] No %s found with tmdb-%d", self.service.name, media_type, tmdb_id
                )
            matches += [(media_type, x) for x in found]
        if not matches:
            self.failures += 1
            LOGGER.error("[%s] Nothing matches '%s'", self.service.name, media_set.title)
        for idx, (media_type, media) in enumerate(matches, start=1):
            _print_media(idx=idx, total=len(matches), media=media)
            try:
                slots = self._slots(media_type=media_type, media=media)
                self._fill(slots=slots, media_set=media_set, records={}, force=True)
            except Exception as err:  # noqa: BLE001
                self._failed(target=f"'{media.display_name}'", err=err)

    def _failed(self, target: str, err: Exception) -> None:
        self.failures += 1
        if isinstance(err, ServiceError):
            LOGGER.error("Unable to sync %s: %s", target, err)
        else:
            LOGGER.error("Unexpected error while syncing %s", target, exc_info=err)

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

    def _order(self, candidates: list[Candidate]) -> list[Candidate]:
        return sorted(
            candidates,
            key=lambda x: (
                *self._precedence(x[0], x[1].creator.username),
                -x[1].updated_at.timestamp(),
                -x[1].id,
            ),
        )

    def _fill_interactive(
        self,
        set_type: MediaType,
        summaries: list[SetSummary],
        slots: list[Slot],
        records: dict[tuple[str, ImageKind], Record],
    ) -> list[Slot]:
        remaining = list(self._fetch(set_type=set_type, summaries=summaries))
        pending = slots
        while True:
            needed = [x for x in pending if self.force or x.key not in records]
            options = [
                x for x in remaining if any(self._image(slot=y, media_set=x) for y in needed)
            ]
            chosen = next((x for x in options if (set_type, x.id) in self._chosen), None)
            if chosen is None and len(options) < 2:
                break
            media_set = chosen or self._choose(set_type=set_type, options=options)
            self._chosen.add((set_type, media_set.id))
            remaining.remove(media_set)
            pending = self._fill(slots=pending, media_set=media_set, records=records)
        for media_set in remaining:
            if not pending:
                break
            pending = self._fill(slots=pending, media_set=media_set, records=records)
        return pending

    def _choose(self, set_type: MediaType, options: list[MediaSet]) -> MediaSet:
        creator = options[0].creator.username
        selected = select(
            f"Multiple {set_type} sets found from '{creator}'",
            choices=[
                Choice(
                    title=[("class:dim", f"{x.id} | "), ("class:title", x.title)],
                    value=x.id,
                    description=f"{WEB_BASE}/sets/{x.id}",
                )
                for x in options
            ],
            style=Style([("dim", "dim")]),
        ).ask()
        if selected is None:
            raise SystemExit(1)
        return next(x for x in options if x.id == selected)

    def _fetch(self, set_type: MediaType, summaries: list[SetSummary]) -> Iterator[MediaSet]:
        for summary in summaries:
            with CONSOLE.status(rf"\[Mediux] Fetching '{escape(summary.title)}'"):
                media_set = self._mediux[set_type][1](summary.id)
            if media_set:
                yield media_set

    def _image(self, slot: Slot, media_set: MediaSet) -> tuple[Image, bool] | None:
        image = slot.locate(media_set)
        if image is None or (as_jpg := self._as_jpg(slot=slot, image=image)) is None:
            return None
        return image, as_jpg

    def _fill(
        self,
        slots: list[Slot],
        media_set: MediaSet,
        records: dict[tuple[str, ImageKind], Record],
        *,
        force: bool | None = None,
    ) -> list[Slot]:
        remaining = []
        announced = False
        for slot in slots:
            found = self._image(slot=slot, media_set=media_set)
            if found is None:
                remaining.append(slot)
                continue
            image, as_jpg = found
            if self._keep(
                record=records.get(slot.key),
                image=image,
                media_set=media_set,
                force=self.force if force is None else force,
            ):
                continue
            if not announced:
                CONSOLE.print(f"{escape(media_set.title)} by {escape(media_set.creator.username)}")
                announced = True
            self._apply(slot=slot, image=image, as_jpg=as_jpg, media_set=media_set)
        return remaining

    def _keep(
        self, *, record: Record | None, image: Image, media_set: MediaSet, force: bool
    ) -> bool:
        if record is None or force:
            return False
        if record.image_id == str(image.id):
            return True
        set_type = SET_TYPES[type(media_set)]
        if (record.set_type, record.set_id) == (set_type, media_set.id):
            return False
        current = self._precedence(record.set_type, record.creator)
        return current <= self._precedence(set_type, media_set.creator.username)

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

    def _apply(self, slot: Slot, image: Image, as_jpg: bool, media_set: MediaSet) -> None:
        path = self.settings.covers.path / f"{image.id}.{'jpg' if as_jpg else image.format}"
        name = "" if isinstance(media_set, MovieSet) else slot.name
        description = f"{name} {slot.kind.label}".strip()
        downloaded = not path.exists()
        try:
            if downloaded:
                self.mediux.download_image(
                    image=image, output=path, description=description, as_jpg=as_jpg
                )
            with CONSOLE.status(rf"\[{self.service.name}] Uploading {escape(description)}"):
                self.service.upload_image(item_id=slot.item_id, image=path, kind=slot.kind)
        finally:
            if not self.settings.covers.store:
                path.unlink(missing_ok=True)
        creator = media_set.creator.username
        self.cache.put(
            *slot.key,
            record=Record(
                image_id=str(image.id),
                set_type=SET_TYPES[type(media_set)],
                set_id=media_set.id,
                creator=creator,
            ),
        )
        colour = "green" if downloaded else "blue"
        CONSOLE.print(f"  - [{colour}]{escape(description)}[/{colour}]")
        LOGGER.debug(
            "Updated %s for '%s' from '%s' by %s", slot.kind, slot.label, media_set.title, creator
        )

    def _slots(self, media_type: MediaType, media: Media) -> list[Slot]:
        find = (
            partial(_find_movie, tmdb_id=media.tmdb_id)
            if media_type is MediaType.MOVIE
            else attrgetter(media_type.value)
        )
        slots = self._item_slots(
            item_id=media.id,
            label=media.display_name,
            name=media.display_name if media_type is MediaType.MOVIE else "",
            images=TITLE_IMAGES,
            find=find,
        )
        if media_type is MediaType.SHOW:
            with CONSOLE.status(
                rf"\[{self.service.name}] Fetching '{escape(media.display_name)}' seasons"
            ):
                slots += self._show_children(media=media)
        return slots

    def _show_children(self, media: Media) -> list[Slot]:
        slots = []
        for season in self.service.list_seasons(show_id=media.id):
            label = f"{media.display_name} S{season.number:02}"
            slots += self._item_slots(
                item_id=season.id,
                label=label,
                name=f"S{season.number:02}",
                images=SEASON_IMAGES,
                find=partial(_find_season, number=season.number),
            )
            for episode in self.service.list_episodes(show_id=media.id, season_id=season.id):
                slots += self._item_slots(
                    item_id=episode.id,
                    label=f"{label}E{episode.number:02}",
                    name=f"S{season.number:02}E{episode.number:02}",
                    images=EPISODE_IMAGES,
                    find=partial(_find_episode, season=season.number, episode=episode.number),
                )
        return slots

    def _item_slots(
        self,
        item_id: str,
        label: str,
        name: str,
        images: dict[ImageKind, str],
        find: Callable[[Any], object | None],
    ) -> list[Slot]:
        return [
            Slot(
                item_id=item_id,
                kind=kind,
                label=label,
                name=name,
                locate=_locator(find=find, field=field),
            )
            for kind, field in images.items()
            if kind in self.service.image_kinds
        ]


def _print_media(idx: int, total: int, media: Media) -> None:
    CONSOLE.print(rf"[{idx}/{total}] {escape(media.display_name)} \[tmdb-{media.tmdb_id}]")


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
