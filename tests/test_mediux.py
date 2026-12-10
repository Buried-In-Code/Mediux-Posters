import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import requests_mock
from msgspec import convert

from lumora.errors import MediuxError
from lumora.mediux import CollectionSet, Image, Mediux, MovieSet, ShowSet
from lumora.mediux.service import API_BASE, IMAGE_BASE
from tests.helpers import image, modes

FIXTURES = Path(__file__).parent / "fixtures" / "mediux"
JPEG = b"\xff\xd8\xff\xe0 fake jpeg"
FIGHT_CLUB, FELLOWSHIP, LOTR_COLLECTION, BREAKING_BAD = 550, 120, 119, 1396
UNKNOWN = 999_999_999


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def _register(mock: requests_mock.Mocker) -> None:
    mock.get(re.compile(rf"{re.escape(API_BASE)}/.*"), status_code=404, json=_fixture("error-404"))
    for family, tmdb_id in (
        ("movies", FIGHT_CLUB),
        ("movies", FELLOWSHIP),
        ("collections", LOTR_COLLECTION),
        ("shows", BREAKING_BAD),
    ):
        mock.get(
            f"{API_BASE}/{family}/tmdb/{tmdb_id}",
            status_code=302,
            headers={"Location": f"{API_BASE}/{family}/{tmdb_id}"},
        )
    mock.get(f"{API_BASE}/movies/{FIGHT_CLUB}", json=_fixture(f"movies-{FIGHT_CLUB}"))
    mock.get(f"{API_BASE}/movies/{FELLOWSHIP}", json=_fixture(f"movies-{FELLOWSHIP}"))
    mock.get(f"{API_BASE}/movies/{FELLOWSHIP}/sets", json={"data": []})
    for name in ("movies-550-sets", "collections-119-sets", "shows-1396-sets"):
        family, tmdb_id, _ = name.split("-")
        mock.get(f"{API_BASE}/{family}/{tmdb_id}/sets", json=_fixture(name))
    for path in FIXTURES.glob("*-set-*.json"):
        kind, _, set_id = path.stem.split("-")
        mock.get(f"{API_BASE}/{kind}-set/{set_id}", json=_fixture(path.stem))
    mock.get(re.compile(rf"{re.escape(IMAGE_BASE)}/assets/.*"), content=JPEG)


@pytest.fixture(params=modes("MEDIUX__ONLINE"))
def mediux(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Mediux]:
    client = Mediux(cache_path=tmp_path / "cache.sqlite", ratelimit_path=tmp_path / "limits.sqlite")
    if request.param == "online":
        with client:
            yield client
        return
    with requests_mock.Mocker() as mock, client:
        _register(mock)
        yield client


@pytest.fixture
def mocked(tmp_path: Path) -> Iterator[tuple[Mediux, requests_mock.Mocker]]:
    client = Mediux(cache_path=tmp_path / "cache.sqlite", ratelimit_path=tmp_path / "limits.sqlite")
    with requests_mock.Mocker() as mock, client:
        _register(mock)
        yield client, mock


class TestContract:
    def test_movie_sets(self, mediux: Mediux) -> None:
        summaries = mediux.list_movie_sets(tmdb_id=FIGHT_CLUB)
        assert summaries
        media_set = mediux.get_movie_set(set_id=summaries[0].id)
        assert isinstance(media_set, MovieSet)
        assert media_set.id == summaries[0].id
        assert media_set.movie.id == FIGHT_CLUB

    def test_collection_sets(self, mediux: Mediux) -> None:
        summaries = mediux.list_collection_sets(tmdb_id=LOTR_COLLECTION)
        assert summaries
        media_set = mediux.get_collection_set(set_id=summaries[0].id)
        assert isinstance(media_set, CollectionSet)
        assert media_set.collection.id == LOTR_COLLECTION

    def test_show_sets(self, mediux: Mediux) -> None:
        summaries = mediux.list_show_sets(tmdb_id=BREAKING_BAD)
        assert summaries
        media_set = mediux.get_show_set(set_id=summaries[0].id)
        assert isinstance(media_set, ShowSet)
        assert media_set.show.id == BREAKING_BAD

    def test_exclude_usernames(self, mediux: Mediux) -> None:
        summaries = mediux.list_movie_sets(tmdb_id=FIGHT_CLUB)
        excluded = summaries[0].creator.username
        remaining = mediux.list_movie_sets(tmdb_id=FIGHT_CLUB, exclude_usernames=[excluded.upper()])
        assert excluded not in {x.creator.username for x in remaining}

    def test_movie_collection(self, mediux: Mediux) -> None:
        fellowship = mediux.get_movie(tmdb_id=FELLOWSHIP)
        assert fellowship
        assert fellowship.collection
        assert fellowship.collection.id == LOTR_COLLECTION
        fight_club = mediux.get_movie(tmdb_id=FIGHT_CLUB)
        assert fight_club
        assert fight_club.collection is None

    def test_unknown_ids(self, mediux: Mediux) -> None:
        assert mediux.list_movie_sets(tmdb_id=UNKNOWN) == []
        assert mediux.get_movie(tmdb_id=UNKNOWN) is None
        assert mediux.get_movie_set(set_id=UNKNOWN) is None

    def test_download_jpg(self, mediux: Mediux, tmp_path: Path) -> None:
        media_set = mediux.get_movie_set(set_id=mediux.list_movie_sets(tmdb_id=FIGHT_CLUB)[0].id)
        assert media_set
        assert media_set.movie.poster
        output = tmp_path / "poster.jpg"
        mediux.download_image(
            image=media_set.movie.poster, output=output, parent_str="", as_jpg=True
        )
        assert output.read_bytes().startswith(b"\xff\xd8")


class TestMocked:
    @pytest.mark.parametrize(
        ("extension", "as_jpg", "path"),
        [
            ("avif", False, "assets/original/{id}.avif"),
            ("jpeg", False, "assets/original/{id}.jpeg"),
            ("avif", True, "assets/jpg/{id}.jpg"),
        ],
    )
    def test_download_url(
        self,
        mocked: tuple[Mediux, requests_mock.Mocker],
        tmp_path: Path,
        extension: str,
        as_jpg: bool,
        path: str,
    ) -> None:
        mediux, mock = mocked
        poster = convert(image("download", extension=extension), Image)
        mediux.download_image(image=poster, output=tmp_path / "x", parent_str="", as_jpg=as_jpg)
        assert mock.last_request
        assert mock.last_request.url == f"{IMAGE_BASE}/{path.format(id=poster.id)}"

    def test_responses_are_cached(self, mocked: tuple[Mediux, requests_mock.Mocker]) -> None:
        mediux, mock = mocked
        sets_url = f"{API_BASE}/movies/{FIGHT_CLUB}/sets"
        first = mediux.list_movie_sets(tmdb_id=FIGHT_CLUB)
        assert mediux.list_movie_sets(tmdb_id=FIGHT_CLUB) == first
        assert [x.url for x in mock.request_history].count(sets_url) == 1

    def test_etag_revalidation(self, mocked: tuple[Mediux, requests_mock.Mocker]) -> None:
        mediux, mock = mocked
        url = f"{API_BASE}/movie-set/1"
        body = _fixture("movie-set-52895")
        mock.get(
            url,
            [
                {"json": body, "headers": {"ETag": '"v1"', "Cache-Control": "no-cache"}},
                {"status_code": 304, "headers": {"ETag": '"v1"'}},
            ],
        )
        first = mediux.get_movie_set(set_id=1)
        second = mediux.get_movie_set(set_id=1)
        assert first == second
        assert mock.last_request
        assert mock.last_request.headers["If-None-Match"] == '"v1"'

    @pytest.mark.parametrize("headers", [{"Retry-After": "120"}, {}])
    def test_rate_limit_pauses_requests(
        self, mocked: tuple[Mediux, requests_mock.Mocker], headers: dict[str, str]
    ) -> None:
        mediux, mock = mocked
        mock.get(f"{API_BASE}/movie-set/1", status_code=429, headers=headers, json={})
        with pytest.raises(MediuxError) as first:
            mediux.get_movie_set(set_id=1)
        assert first.value.status == 429
        calls = mock.call_count
        with pytest.raises(MediuxError):
            mediux.get_movie_set(set_id=2)
        assert mock.call_count == calls

    def test_error_details(self, mocked: tuple[Mediux, requests_mock.Mocker]) -> None:
        mediux, mock = mocked
        error = {"error": {"code": "server.oops", "message": "Broken", "requestId": "abc"}}
        mock.get(f"{API_BASE}/movie-set/1", status_code=500, json=error)
        with pytest.raises(MediuxError, match=r"Broken \(ref abc\)") as err:
            mediux.get_movie_set(set_id=1)
        assert err.value.code == "server.oops"
