import base64
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import requests_mock

from lumora.errors import ServiceError
from lumora.services import Episode, Jellyfin, Movie, Season, Show
from lumora.utils import ImageKind, MediaType
from tests.helpers import modes
from tests.service_contract import ServiceContract

BASE_URL = "http://jellyfin.test"
TOKEN = "token"  # noqa: S105


def _items(*items: dict) -> dict:
    return {"Items": list(items)}


def _register(mock: requests_mock.Mocker) -> None:
    routes = {
        "/Library/MediaFolders": _items(
            {"Id": "lib-movies", "Name": "Movies", "CollectionType": "movies"},
            {"Id": "lib-shows", "Name": "Shows", "CollectionType": "tvshows"},
            {"Id": "lib-music", "Name": "Music", "CollectionType": "music"},
        ),
        "/Items?parentId=lib-movies&includeItemTypes=Movie": _items(
            {
                "Id": "m1",
                "Name": "Fight Club",
                "ProductionYear": 1999,
                "ProviderIds": {"Tmdb": "550", "Imdb": "tt0137523"},
            },
            {"Id": "m2", "Name": "Home Video", "ProviderIds": {"Tmdb": ""}},
        ),
        "/Items?parentId=lib-shows&includeItemTypes=Series": _items(
            {
                "Id": "s1",
                "Name": "Breaking Bad",
                "ProductionYear": 2008,
                "ProviderIds": {"tmdb": "1396"},
            }
        ),
        "/Shows/s1/Seasons": _items(
            {"Id": "se0", "Name": "Specials", "IndexNumber": 0},
            {"Id": "se1", "Name": "Season 1", "IndexNumber": 1},
        ),
        "/Shows/s1/Episodes?seasonId=se1": _items(
            {"Id": "e1", "IndexNumber": 1}, {"Id": "e2", "IndexNumber": 2}
        ),
    }
    for path, body in routes.items():
        mock.get(f"{BASE_URL}{path}", json=body)
    mock.get(
        f"{BASE_URL}/Library/MediaFolders",
        request_headers={"Authorization": 'MediaBrowser Token="invalid"'},
        status_code=401,
        json={"title": "Unauthorized", "detail": "Invalid token"},
    )


@pytest.fixture(params=modes("JELLYFIN__BASE_URL", "JELLYFIN__TOKEN"))
def mode(request: pytest.FixtureRequest) -> Iterator[str]:
    if request.param == "online":
        yield request.param
        return
    with requests_mock.Mocker() as mock:
        _register(mock)
        yield request.param


def _jellyfin(mode: str, token: str | None = None) -> Jellyfin:
    if mode == "online":
        return Jellyfin(
            base_url=os.environ["JELLYFIN__BASE_URL"], token=token or os.environ["JELLYFIN__TOKEN"]
        )
    return Jellyfin(base_url=BASE_URL, token=token or TOKEN)


class TestContract(ServiceContract):
    @pytest.fixture
    def service(self, mode: str) -> Iterator[Jellyfin]:
        with _jellyfin(mode=mode) as jellyfin:
            yield jellyfin

    @pytest.fixture
    def bad_token(self, mode: str) -> Iterator[Jellyfin]:
        with _jellyfin(mode=mode, token="invalid") as jellyfin:  # noqa: S106
            yield jellyfin


@pytest.fixture
def mock() -> Iterator[requests_mock.Mocker]:
    with requests_mock.Mocker() as mocker:
        _register(mocker)
        yield mocker


@pytest.fixture
def jellyfin(mock: requests_mock.Mocker) -> Iterator[Jellyfin]:  # noqa: ARG001
    with Jellyfin(base_url=BASE_URL, token=TOKEN) as client:
        yield client


class TestMocked:
    def test_media(self, jellyfin: Jellyfin) -> None:
        assert list(jellyfin.iter_media(media_type=MediaType.MOVIE)) == [
            Movie(id="m1", title="Fight Club", tmdb_id=550, year=1999)
        ]
        assert list(jellyfin.iter_media(media_type=MediaType.SHOW)) == [
            Show(id="s1", title="Breaking Bad", tmdb_id=1396, year=2008)
        ]
        assert list(jellyfin.iter_media(media_type=MediaType.COLLECTION)) == []

    def test_seasons_and_episodes(self, jellyfin: Jellyfin) -> None:
        assert jellyfin.list_seasons(show_id="s1") == [
            Season(id="se0", number=0),
            Season(id="se1", number=1),
        ]
        assert jellyfin.list_episodes(show_id="s1", season_id="se1") == [
            Episode(id="e1", number=1),
            Episode(id="e2", number=2),
        ]

    @pytest.mark.parametrize(
        ("kind", "element"),
        [
            (ImageKind.POSTER, "Primary"),
            (ImageKind.THUMB, "Thumb"),
            (ImageKind.TITLE_CARD, "Primary"),
        ],
    )
    def test_upload(
        self,
        jellyfin: Jellyfin,
        mock: requests_mock.Mocker,
        tmp_path: Path,
        kind: ImageKind,
        element: str,
    ) -> None:
        upload = mock.post(f"{BASE_URL}/Items/m1/Images/{element}")
        image = tmp_path / "image.webp"
        image.write_bytes(b"webp")
        jellyfin.upload_image(item_id="m1", image=image, kind=kind)
        assert upload.last_request
        assert base64.b64decode(upload.last_request.body) == b"webp"
        assert upload.last_request.headers["Content-Type"] == "image/webp"

    def test_upload_unsupported(self, jellyfin: Jellyfin, tmp_path: Path) -> None:
        image = tmp_path / "square.jpg"
        image.write_bytes(b"jpg")
        with pytest.raises(ServiceError, match="does not support 'album'"):
            jellyfin.upload_image(item_id="m1", image=image, kind=ImageKind.ALBUM)

    def test_error_detail(self, jellyfin: Jellyfin, mock: requests_mock.Mocker) -> None:
        mock.get(f"{BASE_URL}/Shows/bad/Seasons", status_code=400, json={"detail": "Bad id"})
        with pytest.raises(ServiceError, match=r"400 .*: Bad id"):
            jellyfin.list_seasons(show_id="bad")
