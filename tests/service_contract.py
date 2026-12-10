import pytest

from lumora.errors import AuthenticationError
from lumora.services import BaseService
from lumora.utils import MediaType


class ServiceContract:
    def test_validate(self, service: BaseService) -> None:
        assert service.validate()

    def test_bad_token(self, bad_token: BaseService) -> None:
        assert not bad_token.validate()
        with pytest.raises(AuthenticationError):
            bad_token.libraries(media_type=MediaType.MOVIE)

    @pytest.mark.parametrize("media_type", list(MediaType))
    def test_media(self, service: BaseService, media_type: MediaType) -> None:
        media = list(service.iter_media(media_type=media_type))
        assert all(x.id and x.title and x.tmdb_id > 0 for x in media)
        if media:
            assert media[0] in service.find(media_type=media_type, tmdb_id=media[0].tmdb_id)

    def test_skip_libraries(self, service: BaseService) -> None:
        libraries = service.libraries(media_type=MediaType.MOVIE)
        titles = [x.title for x in libraries]
        assert service.libraries(media_type=MediaType.MOVIE, skip_libraries=titles) == []
        assert (
            service.libraries(media_type=MediaType.MOVIE, skip_libraries=["Missing"]) == libraries
        )

    def test_seasons_and_episodes(self, service: BaseService) -> None:
        show = next(service.iter_media(media_type=MediaType.SHOW), None)
        if show is None:
            pytest.skip("No shows on this server")
        seasons = service.list_seasons(show_id=show.id)
        assert seasons
        assert all(x.id and x.number >= 0 for x in seasons)
        season = max(seasons, key=lambda x: x.number)
        episodes = service.list_episodes(show_id=show.id, season_id=season.id)
        assert all(x.id and x.number >= 0 for x in episodes)
