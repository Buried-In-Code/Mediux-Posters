import os
import sqlite3
import stat
from pathlib import Path

import pytest
from msgspec import ValidationError, convert

from lumora.cli._common import enum_arg
from lumora.cli.set import _parse_set_id
from lumora.errors import ServiceError
from lumora.mediux import Image
from lumora.mediux.service import _Token
from lumora.services import Movie, Plex, ServiceName, create_service
from lumora.services.jellyfin.schemas import Item as JellyfinItem
from lumora.services.plex.schemas import Item as PlexItem
from lumora.settings import Settings, _flatten
from lumora.sync import ArtworkCache, Record
from lumora.utils import ImageKind, MediaType
from tests.helpers import image


@pytest.mark.parametrize(
    ("extension", "expected"), [("jpeg", "jpg"), ("jpg", "jpg"), ("png", "png")]
)
def test_image_format(extension: str, expected: str) -> None:
    assert convert(image("x", extension=extension), Image).format == expected


@pytest.mark.parametrize(
    ("title", "year", "expected"),
    [("Film", 2000, "Film (2000)"), ("Film", None, "Film"), ("Film (2000)", 2000, "Film (2000)")],
)
def test_display_name(title: str, year: int | None, expected: str) -> None:
    assert Movie(id="1", title=title, tmdb_id=1, year=year).display_name == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"Guid": [{"id": "imdb://tt1"}, {"id": "tmdb://550"}]}, 550),
        ({"Label": [{"tag": "Overlay"}, {"tag": "TMDB-119"}]}, 119),
        ({"Guid": [{"id": "tmdb://abc"}], "Label": [{"tag": "tmdb-7"}]}, 7),
        ({"Guid": [{"id": "tvdb://1"}]}, None),
    ],
)
def test_plex_tmdb_id(body: dict, expected: int | None) -> None:
    assert convert({"ratingKey": 1, **body}, PlexItem).tmdb_id == expected


@pytest.mark.parametrize(
    ("providers", "expected"),
    [
        ({"Tmdb": "550"}, 550),
        ({"tmdb": "7"}, 7),
        ({"Tmdb": ""}, None),
        ({"Tmdb": None}, None),
        ({}, None),
    ],
)
def test_jellyfin_tmdb_id(providers: dict, expected: int | None) -> None:
    assert convert({"Id": "1", "ProviderIds": providers}, JellyfinItem).tmdb_id == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("123", 123),
        ("https://mediux.io/movie-set/123", 123),
        ("https://mediux.io/show-set/45/", 45),
        ("https://mediux.io/user/someone", None),
        ("١٢٣", None),
    ],
)
def test_parse_set_id(value: str, expected: int | None) -> None:
    assert _parse_set_id(value=value) == expected


def test_enum_arg() -> None:
    convert_type = enum_arg(enum_type=MediaType)
    assert convert_type("MOVIE") is MediaType.MOVIE
    assert convert_type("Show") is MediaType.SHOW
    with pytest.raises(ValueError, match="invalid choice"):
        convert_type("album")


def test_token_refresh_keeps_previous_values() -> None:
    first = _Token.from_response({"access_token": "a", "refresh_token": "r", "scope": "s"})
    second = _Token.from_response({"access_token": "b", "expires_in": 60}, previous=first)
    assert (second.access_token, second.refresh_token, second.scope) == ("b", "r", "s")
    assert not second.is_fresh


class TestArtworkCache:
    RECORD = Record(image_id="i", set_type=MediaType.MOVIE, set_id=1, creator="c")

    def test_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "artwork.sqlite"
        with ArtworkCache(service="plex", path=path) as cache:
            assert cache.get("1", ImageKind.POSTER) is None
            cache.put("1", ImageKind.POSTER, record=self.RECORD)
            replaced = Record(image_id="j", set_type=MediaType.COLLECTION, set_id=2, creator="d")
            cache.put("1", ImageKind.POSTER, record=replaced)
        with ArtworkCache(service="plex", path=path) as cache:
            assert cache.get("1", ImageKind.POSTER) == replaced
            assert cache.get("1", ImageKind.BACKDROP) is None
        with ArtworkCache(service="jellyfin", path=path) as cache:
            assert cache.get("1", ImageKind.POSTER) is None

    def test_old_layout_is_rebuilt(self, tmp_path: Path) -> None:
        path = tmp_path / "artwork.sqlite"
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE artwork (service TEXT, item_id TEXT, kind TEXT)")
            conn.execute("INSERT INTO artwork VALUES ('plex', '1', 'poster')")
        with ArtworkCache(service="plex", path=path) as cache:
            assert cache.get("1", ImageKind.POSTER) is None
            cache.put("1", ImageKind.POSTER, record=self.RECORD)
            assert cache.get("1", ImageKind.POSTER) == self.RECORD


class TestSettings:
    @pytest.fixture(autouse=True)
    def settings_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        path = tmp_path / "settings.toml"
        monkeypatch.setattr(Settings, "_file", path)
        return path

    def test_first_load_writes_defaults(self, settings_file: Path) -> None:
        assert Settings.load() == Settings()
        assert settings_file.exists()

    def test_round_trip(self) -> None:
        settings = Settings(priority_usernames=["Alpha"], kometa_integration=True)
        settings.services.plex.base_url = "http://plex.local:32400"
        settings.save()
        assert Settings.load() == settings

    def test_blanks_and_trailing_slash(self, settings_file: Path) -> None:
        settings_file.write_text(
            'priority-usernames = ["Alpha", " "]\n'
            '[services.plex]\nbase-url = "http://plex.local/"\ntoken = ""\n'
        )
        settings = Settings.load()
        assert settings.priority_usernames == ["Alpha"]
        assert settings.services.plex.base_url == "http://plex.local"
        assert settings.services.plex.token is None

    def test_invalid_url(self, settings_file: Path) -> None:
        settings_file.write_text('[services.plex]\nbase-url = "plex.local"\n')
        with pytest.raises(ValidationError):
            Settings.load()

    def test_file_is_kept_up_to_date(self, settings_file: Path) -> None:
        settings_file.write_text('removed-field = true\npriority-usernames = ["Alpha"]\n')
        Settings.load().save()
        content = settings_file.read_text()
        assert "removed-field" not in content
        assert "exclude-usernames" in content
        assert Settings.load().priority_usernames == ["Alpha"]

    def test_unchanged_file_is_not_rewritten(self, settings_file: Path) -> None:
        Settings.load().save()
        before = settings_file.stat()
        Settings.load().save()
        after = settings_file.stat()
        assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)
        assert [x.name for x in settings_file.parent.iterdir()] == [settings_file.name]

    @pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
    def test_file_permissions(self, settings_file: Path) -> None:
        Settings().save()
        assert stat.S_IMODE(settings_file.stat().st_mode) == 0o600
        settings_file.chmod(0o640)
        Settings(priority_usernames=["Alpha"]).save()
        assert stat.S_IMODE(settings_file.stat().st_mode) == 0o640

    def test_covers_path_expands_user(self, settings_file: Path) -> None:
        settings_file.write_text('[covers]\npath = "~/covers"\n')
        assert Settings.load().covers.path == Path.home() / "covers"

    def test_tokens_are_masked(self) -> None:
        settings = Settings()
        settings.services.jellyfin.token = "secret"  # noqa: S105
        flat = _flatten(value=settings)
        assert flat["services.jellyfin.token"] == "********"
        assert flat["services.plex.token"] is None


class TestCreateService:
    def test_missing_settings(self) -> None:
        with pytest.raises(ServiceError, match=r"services\.plex\.base-url"):
            create_service(name=ServiceName.PLEX, settings=Settings())

    def test_plex(self) -> None:
        settings = Settings(kometa_integration=True)
        settings.services.plex.base_url = "http://plex.local"
        settings.services.plex.token = "token"  # noqa: S105
        with create_service(name=ServiceName.PLEX, settings=settings) as service:
            assert isinstance(service, Plex)
            assert service.kometa_integration
