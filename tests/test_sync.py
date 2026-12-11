from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import pytest
from msgspec import convert

from lumora.cli import build_parser
from lumora.mediux import Image, MovieDetails
from lumora.services import Collection, Episode, Movie, Season, Show
from lumora.settings import CoversSettings, Settings
from lumora.sync import ArtworkCache, Syncer
from lumora.sync.engine import Slot
from lumora.utils import ImageKind, MediaType
from tests.helpers import (
    FakeMediux,
    FakeService,
    collection_set,
    image,
    image_id,
    movie_set,
    show_set,
)

POSTER, BACKDROP = ImageKind.POSTER, ImageKind.BACKDROP
FILM = Movie(id="m1", title="Film", tmdb_id=1)


@pytest.fixture
def mediux() -> FakeMediux:
    return FakeMediux()


@pytest.fixture
def service() -> FakeService:
    return FakeService()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        priority_usernames=["Alpha", "Beta"],
        exclude_usernames=["Spam"],
        covers=CoversSettings(path=tmp_path / "covers"),
    )


@pytest.fixture
def cache(tmp_path: Path) -> Iterator[ArtworkCache]:
    with ArtworkCache(service="fake", path=tmp_path / "artwork.sqlite") as artwork:
        yield artwork


@pytest.fixture
def make(
    service: FakeService, mediux: FakeMediux, cache: ArtworkCache, settings: Settings
) -> Callable[..., Syncer]:
    def factory(**kwargs: Any) -> Syncer:
        return Syncer(
            service=service,  # ty: ignore[invalid-argument-type]
            mediux=mediux,  # ty: ignore[invalid-argument-type]
            cache=cache,
            settings=settings,
            **kwargs,
        )

    return factory


def _sync_film(make: Callable[..., Syncer], **kwargs: Any) -> None:
    make(**kwargs).sync_media(media_type=MediaType.MOVIE, media=FILM)


def _uploaded(service: FakeService) -> dict[ImageKind, str]:
    return {kind: image for _, kind, image in service.uploads}


class TestPriority:
    def test_rank(self, make: Callable[..., Syncer]) -> None:
        syncer = make()
        assert [syncer._rank(x) for x in ("alpha", "BETA", "Other", "spam")] == [0, 1, 2, 3]  # noqa: SLF001

    def test_priority_creator_wins_and_stops_fetching(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        for set_id, creator in ((1, "Alpha"), (2, "Beta"), (3, "Other")):
            mediux.add(
                movie_set(
                    set_id, creator, 1, poster=image(f"p{set_id}"), backdrop=image(f"b{set_id}")
                )
            )
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("p1"), BACKDROP: image_id("b1")}
        assert mediux.fetched == [1]

    def test_first_set_wins_each_image(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1"), backdrop=image("b1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        mediux.add(movie_set(3, "Alpha", 1, poster=image("p3"), backdrop=image("b3")))
        _sync_film(make)
        assert service.uploads == [("m1", POSTER, image_id("p3")), ("m1", BACKDROP, image_id("b3"))]
        assert mediux.fetched == [3]

    def test_later_sets_fill_gaps(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1"), backdrop=image("b1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("p2"), BACKDROP: image_id("b1")}
        assert mediux.fetched == [2, 1]

    def test_newest_first_within_rank(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("old")))
        mediux.add(movie_set(2, "Someone", 1, poster=image("new")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("new")}

    def test_preferred_creators_before_newer_sets(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Beta", 1, poster=image("p1")))
        mediux.add(movie_set(2, "Alpha", 1, backdrop=image("b2")))
        mediux.add(movie_set(3, "Beta", 1, poster=image("p3"), backdrop=image("b3")))
        mediux.add(movie_set(9, "Other", 1, poster=image("p9"), backdrop=image("b9")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("p3"), BACKDROP: image_id("b2")}
        assert mediux.fetched == [2, 3]

    def test_other_creators_newest_first(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1"), backdrop=image("b1")))
        mediux.add(movie_set(2, "Someone", 1, poster=image("p2")))
        mediux.add(movie_set(3, "Third", 1, backdrop=image("b3")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("p2"), BACKDROP: image_id("b3")}
        assert mediux.fetched == [3, 2]

    def test_excluded_creator_is_ignored(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Spam", 1, poster=image("p1")))
        _sync_film(make)
        assert service.uploads == []

    def test_only_priority_usernames(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        settings: Settings,
    ) -> None:
        settings.only_priority_usernames = True
        mediux.add(movie_set(1, "Other", 1, poster=image("p1"), backdrop=image("b1")))
        mediux.add(movie_set(2, "Beta", 1, poster=image("p2")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("p2")}
        assert mediux.fetched == [2]

    def test_collection_sets_beat_movie_sets(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.collections[1] = 100
        mediux.add(collection_set(10, "Other", 100, movies={1: {"poster": image("cp")}}))
        mediux.add(movie_set(20, "Alpha", 1, poster=image("mp"), backdrop=image("mb")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("cp"), BACKDROP: image_id("mb")}

    def test_collection_then_movie_sets_by_priority(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        service.image_kinds = frozenset({POSTER, BACKDROP, ImageKind.LOGO})
        mediux.collections[1] = 100
        mediux.add(collection_set(1, "Beta", 100, movies={1: {"poster": image("beta-cp")}}))
        movies = {1: {"poster": image("other-cp"), "backdrop": image("cb")}}
        mediux.add(collection_set(2, "Other", 100, movies=movies))
        mediux.add(movie_set(3, "Beta", 1, logo=image("beta-logo", extension="png")))
        mediux.add(movie_set(4, "Other", 1, logo=image("other-logo", extension="png")))
        mediux.add(movie_set(5, "Alpha", 1, poster=image("mp"), backdrop=image("mb")))
        _sync_film(make)
        assert _uploaded(service) == {
            POSTER: image_id("beta-cp"),
            BACKDROP: image_id("cb"),
            ImageKind.LOGO: image_id("beta-logo"),
        }
        assert mediux.fetched == [1, 2, 5, 3]


class TestInteractive:
    @pytest.fixture
    def answers(self, monkeypatch: pytest.MonkeyPatch) -> list[int | None]:
        queue: list[int | None] = []
        self.prompts: list[list[int]] = []

        def select(message: str, choices: list, **_: Any) -> SimpleNamespace:  # noqa: ARG001
            self.prompts.append([x.value for x in choices])
            return SimpleNamespace(ask=lambda: queue.pop(0))

        monkeypatch.setattr("lumora.sync.engine.select", select)
        return queue

    def test_choice_beats_cache_and_sticks(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        answers: list[int | None],
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("older")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("newer")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("newer")}
        _sync_film(make, interactive=True)
        assert self.prompts == []
        answers.append(1)
        _sync_film(make, interactive=True, force=True)
        assert self.prompts == [[2, 1]]
        assert _uploaded(service) == {POSTER: image_id("older")}
        service.uploads.clear()
        _sync_film(make)
        assert service.uploads == []

    def test_reprompts_while_creator_has_choices(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        answers: list[int | None],
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2"), backdrop=image("b2")))
        mediux.add(movie_set(3, "Alpha", 1, backdrop=image("b3")))
        answers.extend([1, 2])
        _sync_film(make, interactive=True)
        assert self.prompts == [[3, 2, 1], [3, 2]]
        assert _uploaded(service) == {POSTER: image_id("p1"), BACKDROP: image_id("b2")}

    def test_sets_without_needed_images_are_left_out(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        answers: list[int | None],
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        mediux.add(movie_set(2, "Beta", 1, poster=image("p2")))
        mediux.add(movie_set(3, "Beta", 1, backdrop=image("b3")))
        mediux.add(movie_set(4, "Beta", 1, backdrop=image("b4")))
        mediux.add(movie_set(5, "Beta", 1, logo=image("l5")))
        answers.append(3)
        _sync_film(make, interactive=True)
        assert self.prompts == [[4, 3]]
        assert _uploaded(service) == {POSTER: image_id("p1"), BACKDROP: image_id("b3")}

    def test_last_useful_set_is_used_without_prompt(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        answers: list[int | None],
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        mediux.add(movie_set(3, "Alpha", 1, backdrop=image("b3")))
        answers.append(1)
        _sync_film(make, interactive=True)
        assert self.prompts == [[3, 2, 1]]
        assert _uploaded(service) == {POSTER: image_id("p1"), BACKDROP: image_id("b3")}

    def test_no_prompt_when_already_synced(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        answers: list[int | None],
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1"), backdrop=image("b1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2"), backdrop=image("b2")))
        answers.append(1)
        _sync_film(make, interactive=True)
        service.uploads.clear()
        _sync_film(make, interactive=True)
        assert self.prompts == [[2, 1]]
        assert service.uploads == []

    def test_prompt_only_for_new_slots(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        answers: list[int | None],
    ) -> None:
        service.image_kinds = frozenset({POSTER})
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1"), backdrop=image("b1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2"), backdrop=image("b2")))
        answers.extend([1, 2])
        _sync_film(make, interactive=True)
        service.image_kinds = frozenset({POSTER, BACKDROP})
        service.uploads.clear()
        _sync_film(make, interactive=True)
        assert self.prompts == [[2, 1], [2, 1]]
        assert service.uploads == [("m1", BACKDROP, image_id("b2"))]

    def test_force_prompts_again(
        self, make: Callable[..., Syncer], mediux: FakeMediux, answers: list[int | None]
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        answers.extend([1, 2])
        _sync_film(make, interactive=True)
        _sync_film(make, interactive=True, force=True)
        assert self.prompts == [[2, 1], [2, 1]]

    def test_choice_is_reused_for_collection_movies(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        answers: list[int | None],
    ) -> None:
        movies = {
            1: {"poster": image("1-old"), "backdrop": image("1-old-b")},
            2: {"poster": image("2-old")},
        }
        mediux.add(collection_set(1, "Alpha", 100, movies=movies, poster=image("c-old")))
        movies = {1: {"poster": image("1-new")}, 2: {"poster": image("2-new")}}
        mediux.add(collection_set(2, "Alpha", 100, movies=movies, poster=image("c-new")))
        mediux.collections.update({1: 100, 2: 100})
        syncer = make(interactive=True)
        answers.append(1)
        syncer.sync_media(
            media_type=MediaType.COLLECTION, media=Collection(id="c", title="C", tmdb_id=100)
        )
        syncer.sync_media(media_type=MediaType.MOVIE, media=FILM)
        syncer.sync_media(media_type=MediaType.MOVIE, media=Movie(id="m2", title="Two", tmdb_id=2))
        assert self.prompts == [[2, 1]]
        assert sorted(service.uploads) == [
            ("c", POSTER, image_id("c-old")),
            ("m1", BACKDROP, image_id("1-old-b")),
            ("m1", POSTER, image_id("1-old")),
            ("m2", POSTER, image_id("2-old")),
        ]

    def test_falls_through_to_next_creator(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        answers: list[int | None],
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        mediux.add(movie_set(3, "Beta", 1, backdrop=image("b3")))
        answers.append(2)
        _sync_film(make, interactive=True)
        assert self.prompts == [[2, 1]]
        assert _uploaded(service) == {POSTER: image_id("p2"), BACKDROP: image_id("b3")}
        assert mediux.fetched == [2, 1, 3]

    def test_no_prompt_once_filled(
        self, make: Callable[..., Syncer], mediux: FakeMediux, answers: list[int | None]
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1"), backdrop=image("b1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2"), backdrop=image("b2")))
        mediux.add(movie_set(3, "Alpha", 1, poster=image("p3")))
        mediux.add(movie_set(4, "Beta", 1, poster=image("p4")))
        mediux.add(movie_set(5, "Beta", 1, poster=image("p5")))
        answers.append(2)
        _sync_film(make, interactive=True)
        assert self.prompts == [[3, 2]]

    def test_cancel(
        self, make: Callable[..., Syncer], mediux: FakeMediux, answers: list[int | None]
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        answers.append(None)
        with pytest.raises(SystemExit):
            _sync_film(make, interactive=True)


class TestResync:
    def test_second_sync_does_nothing(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1"), backdrop=image("b1")))
        _sync_film(make)
        assert len(service.uploads) == 2
        assert len(mediux.downloads) == 2
        service.uploads.clear()
        mediux.downloads.clear()
        _sync_film(make)
        assert service.uploads == []
        assert mediux.downloads == []

    def test_second_sync_without_stored_covers(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        settings: Settings,
    ) -> None:
        settings.covers.store = False
        mediux.add(movie_set(1, "Other", 1, poster=image("p1")))
        _sync_film(make)
        assert not any(settings.covers.path.iterdir())
        mediux.downloads.clear()
        service.uploads.clear()
        _sync_film(make)
        assert (service.uploads, mediux.downloads) == ([], [])

    def test_stored_cover_is_reused(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1")))
        _sync_film(make)
        _sync_film(make, force=True)
        assert len(service.uploads) == 2
        assert len(mediux.downloads) == 1

    def test_newer_set_from_same_rank_is_ignored(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1")))
        _sync_film(make)
        service.uploads.clear()
        mediux.add(movie_set(2, "Someone", 1, poster=image("p2")))
        _sync_film(make)
        assert service.uploads == []

    def test_higher_priority_set_replaces(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1")))
        _sync_film(make)
        service.uploads.clear()
        mediux.add(movie_set(2, "Beta", 1, poster=image("p2")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("p2")}

    def test_deleted_higher_priority_set_is_kept(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        _sync_film(make)
        mediux.listings.clear()
        mediux.add(movie_set(2, "Other", 1, poster=image("p2")))
        service.uploads.clear()
        _sync_film(make)
        assert service.uploads == []
        _sync_film(make, force=True)
        assert _uploaded(service) == {POSTER: image_id("p2")}

    @pytest.mark.parametrize("creator", ["Someone", "Alpha"])
    def test_deleted_set_is_kept_without_more_preferred_creator(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService, creator: str
    ) -> None:
        mediux.add(movie_set(1, creator, 1, poster=image("p1")))
        _sync_film(make)
        mediux.listings.clear()
        mediux.add(movie_set(2, "Other", 1, poster=image("p2")))
        mediux.add(movie_set(3, creator, 1, poster=image("p3")))
        service.uploads.clear()
        _sync_film(make)
        assert service.uploads == []

    def test_newer_set_from_same_creator_is_ignored(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        _sync_film(make)
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        service.uploads.clear()
        _sync_film(make)
        assert service.uploads == []

    def test_force_ignores_cache(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        _sync_film(make)
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        _sync_film(make, force=True)
        assert _uploaded(service) == {POSTER: image_id("p2")}

    def test_new_slots_use_newest_set(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        service.image_kinds = frozenset({POSTER})
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1"), backdrop=image("b1")))
        _sync_film(make)
        service.image_kinds = frozenset({POSTER, BACKDROP})
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2"), backdrop=image("b2")))
        service.uploads.clear()
        _sync_film(make)
        assert service.uploads == [("m1", BACKDROP, image_id("b2"))]

    def test_updated_image_in_same_set(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("v1")))
        _sync_film(make)
        service.uploads.clear()
        mediux.sets[MediaType.MOVIE, 1] = movie_set(1, "Other", 1, poster=image("v2"))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("v2")}

    def test_matching_set_ids_of_different_types(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.collections[1] = 100
        mediux.add(collection_set(5, "Other", 100, movies={1: {"poster": image("cp")}}))
        _sync_film(make)
        mediux.add(movie_set(5, "Someone", 1, poster=image("mp")))
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("cp")}

    def test_services_are_tracked_separately(
        self, mediux: FakeMediux, settings: Settings, tmp_path: Path
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1")))
        uploads = []
        for name in ("plex", "jellyfin", "plex"):
            service = FakeService()
            with ArtworkCache(service=name, path=tmp_path / "shared.sqlite") as cache:
                syncer = Syncer(service=service, mediux=mediux, cache=cache, settings=settings)  # ty: ignore[invalid-argument-type]
                syncer.sync_media(media_type=MediaType.MOVIE, media=FILM)
            uploads.append(len(service.uploads))
        assert uploads == [1, 1, 0]


class TestFailures:
    SECOND = Movie(id="m2", title="Second", tmdb_id=2)

    @pytest.fixture(autouse=True)
    def library(self, mediux: FakeMediux, service: FakeService) -> None:
        service.media[MediaType.MOVIE] = {"Movies": [FILM, self.SECOND]}
        mediux.add(movie_set(1, "Someone", 1, poster=image("fallback")))
        mediux.add(movie_set(2, "Other", 1, poster=image("p1"), backdrop=image("b1")))
        mediux.add(movie_set(3, "Other", 2, poster=image("p3")))

    def test_download_failure_skips_to_next_media(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        mediux.broken_images.add(image_id("p1"))
        syncer = make()
        syncer.sync(media_type=MediaType.MOVIE)
        assert service.uploads == [("m2", POSTER, image_id("p3"))]
        assert syncer.failures == 1

    def test_upload_failure_is_retried_next_sync(
        self, make: Callable[..., Syncer], service: FakeService
    ) -> None:
        service.broken_items.add("m1")
        syncer = make()
        syncer.sync(media_type=MediaType.MOVIE)
        assert syncer.failures == 1
        service.broken_items.clear()
        make().sync(media_type=MediaType.MOVIE)
        assert [x[0] for x in service.uploads] == ["m2", "m1", "m1"]

    def test_library_failure_continues(
        self, make: Callable[..., Syncer], service: FakeService
    ) -> None:
        service.media[MediaType.MOVIE] = {"Broken": [FILM], "Movies": [self.SECOND]}
        service.broken_libraries.add("Broken")
        syncer = make()
        syncer.sync(media_type=MediaType.MOVIE)
        assert service.uploads == [("m2", POSTER, image_id("p3"))]
        assert syncer.failures == 1

    def test_unexpected_error_continues(
        self,
        make: Callable[..., Syncer],
        mediux: FakeMediux,
        service: FakeService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        get_movie = mediux.get_movie

        def broken(tmdb_id: int) -> MovieDetails:
            if tmdb_id == FILM.tmdb_id:
                raise RuntimeError("Boom")
            return get_movie(tmdb_id=tmdb_id)

        monkeypatch.setattr(mediux, "get_movie", broken)
        syncer = make()
        syncer.sync(media_type=MediaType.MOVIE)
        assert service.uploads == [("m2", POSTER, image_id("p3"))]
        assert syncer.failures == 1


class TestSlots:
    def test_show_seasons_and_episodes(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        service.image_kinds = frozenset({POSTER, ImageKind.TITLE_CARD})
        show = Show(id="sh", title="Show", tmdb_id=7)
        service.seasons["sh"] = [Season(id="s1", number=1), Season(id="s9", number=9)]
        service.episodes["s1"] = [Episode(id="e1", number=1), Episode(id="e2", number=2)]
        mediux.add(
            show_set(
                1,
                "Other",
                7,
                seasons={1: {"poster": image("s1"), "episodes": {2: image("e2")}}},
                poster=image("show"),
                backdrop=image("unsupported"),
            )
        )
        make().sync_media(media_type=MediaType.SHOW, media=show)
        assert sorted(service.uploads) == [
            ("e2", ImageKind.TITLE_CARD, image_id("e2")),
            ("s1", POSTER, image_id("s1")),
            ("sh", POSTER, image_id("show")),
        ]

    def test_apply_collection_set(
        self, make: Callable[..., Syncer], service: FakeService, caplog: pytest.LogCaptureFixture
    ) -> None:
        service.media[MediaType.MOVIE] = {"Movies": [FILM]}
        media_set = collection_set(
            1,
            "Other",
            100,
            movies={1: {"poster": image("m1")}, 2: {"poster": image("m2")}},
            poster=image("c"),
        )
        syncer = make()
        syncer.apply_set(media_set=media_set)
        assert service.uploads == [("m1", POSTER, image_id("m1"))]
        assert syncer.failures == 0
        assert "No collection found with tmdb-100" in caplog.text
        assert "No movie found with tmdb-2" in caplog.text

    def test_apply_set_overrides_cache(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        copy = Movie(id="m1-4k", title="Film", tmdb_id=1)
        service.media[MediaType.MOVIE] = {"Movies": [FILM], "4K": [copy]}
        mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        _sync_film(make)
        service.uploads.clear()
        make().apply_set(media_set=movie_set(2, "Other", 1, poster=image("p2")))
        assert service.uploads == [
            ("m1", POSTER, image_id("p2")),
            ("m1-4k", POSTER, image_id("p2")),
        ]
        service.uploads.clear()
        _sync_film(make)
        assert _uploaded(service) == {POSTER: image_id("p1")}

    def test_apply_set_from_same_creator_survives_sync(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        service.media[MediaType.MOVIE] = {"Movies": [FILM]}
        older = mediux.add(movie_set(1, "Alpha", 1, poster=image("p1")))
        mediux.add(movie_set(2, "Alpha", 1, poster=image("p2")))
        _sync_film(make)
        make().apply_set(media_set=older)
        service.uploads.clear()
        _sync_film(make)
        assert service.uploads == []

    def test_apply_set_without_match_fails(self, make: Callable[..., Syncer]) -> None:
        syncer = make()
        syncer.apply_set(media_set=movie_set(2, "Other", 1, poster=image("p2")))
        assert syncer.failures == 1


class TestFormats:
    @pytest.mark.parametrize(
        ("kind", "extension", "file_size", "expected"),
        [
            (POSTER, "jpg", 1, False),
            (POSTER, "jpeg", 1, False),
            (POSTER, "png", 1, False),
            (POSTER, "png", 10_000_000, True),
            (POSTER, "avif", 1, True),
            (POSTER, "webp", 1, True),
            (POSTER, "svg", 1, None),
            (ImageKind.LOGO, "png", 1, False),
            (ImageKind.LOGO, "avif", 1, None),
        ],
    )
    def test_as_jpg(
        self,
        make: Callable[..., Syncer],
        kind: ImageKind,
        extension: str,
        file_size: int,
        expected: bool | None,
    ) -> None:
        slot = Slot(item_id="1", kind=kind, label="Film", name="", locate=lambda _: None)
        poster = convert(image("x", extension=extension, file_size=file_size), Image)
        assert make()._as_jpg(slot=slot, image=poster) is expected  # noqa: SLF001

    def test_unusable_image_falls_through_to_next_set(
        self, make: Callable[..., Syncer], mediux: FakeMediux, service: FakeService
    ) -> None:
        service.image_kinds = frozenset({ImageKind.LOGO})
        mediux.add(movie_set(1, "Other", 1, logo=image("png-logo", extension="png")))
        mediux.add(movie_set(2, "Alpha", 1, logo=image("avif-logo", extension="avif")))
        _sync_film(make)
        assert _uploaded(service) == {ImageKind.LOGO: image_id("png-logo")}

    def test_jpg_copy_is_downloaded_and_named_jpg(
        self, make: Callable[..., Syncer], mediux: FakeMediux, settings: Settings
    ) -> None:
        mediux.add(movie_set(1, "Other", 1, poster=image("p1", extension="avif")))
        _sync_film(make)
        assert mediux.downloads == [(image_id("p1"), True)]
        assert [x.name for x in settings.covers.path.iterdir()] == [f"{image_id('p1')}.jpg"]


def test_media_type_order() -> None:
    assert list(MediaType) == [MediaType.SHOW, MediaType.COLLECTION, MediaType.MOVIE]


def test_sync_command_order(monkeypatch: pytest.MonkeyPatch) -> None:
    synced: list[MediaType] = []

    class Recorder:
        failures = 0

        def __init__(self, **_: Any) -> None: ...

        def sync(self, media_type: MediaType, skip_libraries: list[str]) -> None:
            assert skip_libraries == ["Kids"]
            synced.append(media_type)

    class Context:
        name = "Fake"

        def __init__(self, **_: Any) -> None: ...

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_: object) -> None: ...

    monkeypatch.setattr("lumora.cli.sync.start", lambda **_: (Settings(), Context()))
    monkeypatch.setattr("lumora.cli.sync.Mediux", Context)
    monkeypatch.setattr("lumora.cli.sync.ArtworkCache", Context)
    monkeypatch.setattr("lumora.cli.sync.Syncer", Recorder)
    args = build_parser().parse_args(["sync", "plex", "-L", "Kids"])
    assert args.func(args) == 0
    assert synced == [MediaType.SHOW, MediaType.COLLECTION, MediaType.MOVIE]
    synced.clear()
    args = build_parser().parse_args(["sync", "plex", "-T", "collection", "-L", "Kids"])
    Recorder.failures = 1
    assert args.func(args) == 1
    assert synced == [MediaType.SHOW, MediaType.MOVIE]


def test_markup_in_titles(make: Callable[..., Syncer], service: FakeService) -> None:
    service.media[MediaType.MOVIE] = {"[/b] Library": [Movie(id="m", title="[/b] Film", tmdb_id=1)]}
    syncer = make()
    syncer.sync(media_type=MediaType.MOVIE)
    assert syncer.failures == 0


def test_set_command_exit_code(
    monkeypatch: pytest.MonkeyPatch, mediux: FakeMediux, service: FakeService, tmp_path: Path
) -> None:
    service.media[MediaType.MOVIE] = {"Movies": [FILM]}
    mediux.add(movie_set(1, "Other", 1, poster=image("p1")))

    class Context:
        def __init__(self, **_: Any) -> None: ...

        def __enter__(self) -> FakeMediux:
            return mediux

        def __exit__(self, *_: object) -> None: ...

    settings = Settings(covers=CoversSettings(path=tmp_path / "covers"))
    monkeypatch.setattr("lumora.cli.set.start", lambda **_: (settings, service))
    monkeypatch.setattr("lumora.cli.set.Mediux", Context)
    monkeypatch.setattr(
        "lumora.cli.set.ArtworkCache",
        lambda service: ArtworkCache(service=service, path=tmp_path / "artwork.sqlite"),
    )
    args = build_parser().parse_args(["set", "plex", "1"])
    assert args.func(args) == 0
    assert _uploaded(service) == {POSTER: image_id("p1")}
    for value in ("not-a-set", "404"):
        args = build_parser().parse_args(["set", "plex", "1", value])
        assert args.func(args) == 1
