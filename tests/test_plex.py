import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import requests_mock

from lumora.errors import ServiceError
from lumora.services import Collection, Movie, Plex, Season, Show
from lumora.utils import ImageKind, MediaType
from tests.helpers import modes
from tests.service_contract import ServiceContract

BASE_URL = "http://plex.test"
TOKEN = "token"  # noqa: S105


def _container(**content: list) -> dict:
    return {"MediaContainer": content}


def _register(mock: requests_mock.Mocker) -> None:
    routes = {
        "/library/sections": _container(
            Directory=[
                {"key": "1", "title": "Movies", "type": "movie"},
                {"key": "2", "title": "TV Shows", "type": "show"},
                {"key": "3", "title": "Music", "type": "artist"},
            ]
        ),
        "/library/sections/1/all": _container(
            Metadata=[
                {
                    "ratingKey": 10,
                    "title": "Fight Club",
                    "year": 1999,
                    "Guid": [{"id": "imdb://tt0137523"}, {"id": "tmdb://550"}],
                },
                {"ratingKey": 11, "title": "Home Video"},
            ]
        ),
        "/library/sections/1/collections": _container(Metadata=[{"ratingKey": 50}]),
        "/library/metadata/50": _container(
            Metadata=[
                {
                    "ratingKey": 50,
                    "title": "The Lord of the Rings Collection",
                    "Label": [{"tag": "Overlay"}, {"tag": "TMDB-119"}],
                }
            ]
        ),
        "/library/sections/2/all": _container(
            Metadata=[
                {
                    "ratingKey": 20,
                    "title": "Breaking Bad",
                    "year": 2008,
                    "Guid": [{"id": "tmdb://1396"}],
                }
            ]
        ),
        "/library/metadata/20/children": _container(
            Directory=[{"key": "/library/metadata/20/allLeaves", "title": "All episodes"}],
            Metadata=[
                {"ratingKey": 21, "title": "Specials", "index": 0},
                {"ratingKey": 22, "title": "Season 1", "index": 1},
                {"ratingKey": 23, "title": "Unnumbered"},
            ],
        ),
        "/library/metadata/22/children": _container(
            Metadata=[{"ratingKey": 31, "index": 1}, {"ratingKey": 32, "index": 2}]
        ),
    }
    for path, body in routes.items():
        mock.get(f"{BASE_URL}{path}", json=body)
    mock.get(
        f"{BASE_URL}/library/sections",
        request_headers={"X-Plex-Token": "invalid"},
        status_code=401,
        json={"errors": [{"message": "Unauthorized"}]},
    )


@pytest.fixture(params=modes("PLEX__BASE_URL", "PLEX__TOKEN"))
def mode(request: pytest.FixtureRequest) -> Iterator[str]:
    if request.param == "online":
        yield request.param
        return
    with requests_mock.Mocker() as mock:
        _register(mock)
        yield request.param


def _plex(mode: str, token: str | None = None) -> Plex:
    if mode == "online":
        return Plex(base_url=os.environ["PLEX__BASE_URL"], token=token or os.environ["PLEX__TOKEN"])
    return Plex(base_url=BASE_URL, token=token or TOKEN)


class TestContract(ServiceContract):
    @pytest.fixture
    def service(self, mode: str) -> Iterator[Plex]:
        with _plex(mode=mode) as plex:
            yield plex

    @pytest.fixture
    def bad_token(self, mode: str) -> Iterator[Plex]:
        with _plex(mode=mode, token="invalid") as plex:  # noqa: S106
            yield plex


@pytest.fixture
def mock() -> Iterator[requests_mock.Mocker]:
    with requests_mock.Mocker() as mocker:
        _register(mocker)
        yield mocker


@pytest.fixture
def plex(mock: requests_mock.Mocker) -> Iterator[Plex]:  # noqa: ARG001
    with Plex(base_url=f"{BASE_URL}/", token=TOKEN, kometa_integration=True) as client:
        yield client


class TestMocked:
    def test_media(self, plex: Plex) -> None:
        assert list(plex.iter_media(media_type=MediaType.MOVIE)) == [
            Movie(id="10", title="Fight Club", tmdb_id=550, year=1999)
        ]
        assert list(plex.iter_media(media_type=MediaType.SHOW)) == [
            Show(id="20", title="Breaking Bad", tmdb_id=1396, year=2008)
        ]
        assert list(plex.iter_media(media_type=MediaType.COLLECTION)) == [
            Collection(id="50", title="The Lord of the Rings Collection", tmdb_id=119)
        ]

    def test_seasons(self, plex: Plex) -> None:
        assert plex.list_seasons(show_id="20") == [
            Season(id="21", number=0),
            Season(id="22", number=1),
        ]

    def test_upload(self, plex: Plex, mock: requests_mock.Mocker, tmp_path: Path) -> None:
        upload = mock.post(f"{BASE_URL}/library/metadata/10/clearLogos")
        label = mock.put(f"{BASE_URL}/library/metadata/10")
        image = tmp_path / "logo.png"
        image.write_bytes(b"png")
        plex.upload_image(item_id="10", image=image, kind=ImageKind.LOGO)
        plex.upload_image(item_id="10", image=image, kind=ImageKind.LOGO)
        assert upload.call_count == 2
        assert upload.last_request
        assert upload.last_request.body == b"png"
        assert upload.last_request.headers["Content-Type"] == "image/png"
        assert upload.last_request.headers["X-Plex-Token"] == TOKEN
        assert label.call_count == 1
        assert label.last_request
        assert label.last_request.qs == {"label[].tag.tag-": ["overlay"]}

    @pytest.mark.parametrize(
        ("name", "kind"), [("thumb.jpg", ImageKind.THUMB), ("poster.webp", ImageKind.POSTER)]
    )
    def test_upload_unsupported(
        self, plex: Plex, tmp_path: Path, name: str, kind: ImageKind
    ) -> None:
        image = tmp_path / name
        image.write_bytes(b"image")
        with pytest.raises(ServiceError, match="does not support"):
            plex.upload_image(item_id="10", image=image, kind=kind)

    def test_error_detail(self, plex: Plex, mock: requests_mock.Mocker) -> None:
        mock.get(
            f"{BASE_URL}/library/metadata/99/children",
            status_code=500,
            json={"errors": [{"message": "Database locked"}]},
        )
        with pytest.raises(ServiceError, match=r"500 .*: Database locked"):
            plex.list_seasons(show_id="99")
