__all__ = ["WEB_BASE", "Mediux"]

import logging
import os
import tempfile
import time
from collections.abc import Collection
from datetime import timedelta
from pathlib import Path
from typing import Any, Final, Self, TypeVar
from urllib.parse import urljoin, urlparse

import requests
from filelock import FileLock
from msgspec import DecodeError, Raw, Struct
from msgspec.json import decode, encode
from requests import Response
from requests.adapters import HTTPAdapter
from requests.exceptions import RequestException, Timeout
from requests_cache import DO_NOT_CACHE, CachedSession, SQLiteCache
from rich.markup import escape
from rich.panel import Panel
from rich.progress import Progress
from urllib3.util.retry import Retry

from lumora import USER_AGENT, get_cache_home, get_config_home
from lumora.console import CONSOLE
from lumora.errors import AuthenticationError, MediuxError, ServiceError
from lumora.mediux.schemas import CollectionSet, Image, MovieDetails, MovieSet, SetSummary, ShowSet
from lumora.utils import write_atomic

LOGGER = logging.getLogger(__name__)
T = TypeVar("T")

CLIENT_ID: Final[str] = "NhpKrVFrJmAdpCvYLWiBJMkQFnBTMSqL"
API_HOST: Final[str] = "api.mediux.io"
API_BASE: Final[str] = f"https://{API_HOST}"
IMAGE_BASE: Final[str] = "https://img.mediux.io"
WEB_BASE: Final[str] = "https://mediux.io"
DEVICE_CODE_URL: Final[str] = f"{API_BASE}/api/auth/device/code"
TOKEN_URL: Final[str] = f"{API_BASE}/api/auth/oauth2/token"
REVOKE_URL: Final[str] = f"{API_BASE}/api/auth/oauth2/revoke"
SCOPE: Final[str] = "offline_access lists:read relationships:read"
DEVICE_GRANT: Final[str] = "urn:ietf:params:oauth:grant-type:device_code"
AUTH_TIMEOUT: Final[int] = 15
TOKEN_LEEWAY: Final[int] = 60
SLOW_DOWN_STEP: Final[int] = 5
IDLE_LIMIT: Final[timedelta] = timedelta(days=90)
RATE_LIMIT_WAIT: Final[float] = 60
MAX_RATE_LIMIT_WAIT: Final[float] = 300
RATE_LIMIT_RETRIES: Final[int] = 3
SET_EXPIRY: Final[timedelta] = timedelta(hours=6)
METADATA_EXPIRY: Final[timedelta] = timedelta(days=14)


class _Envelope(Struct):
    data: Raw


class _ApiError(Struct, rename="camel"):
    code: str
    message: str
    request_id: str | None = None


class _ErrorEnvelope(Struct):
    error: _ApiError


class DeviceCode(Struct):
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str | None = None
    expires_in: int = 600
    interval: int = 5


class TokenStatus(Struct):
    logged_in: bool
    scope: str = ""
    access_expires_in: timedelta = timedelta(0)
    since_refresh: timedelta = timedelta(0)
    has_refresh_token: bool = False

    @property
    def idle_remaining(self) -> timedelta:
        return IDLE_LIMIT - self.since_refresh


class _Token(Struct):
    access_token: str
    expires_at: float
    refreshed_at: float
    refresh_token: str | None = None
    scope: str = ""

    @property
    def is_fresh(self) -> bool:
        return self.expires_at - time.time() > TOKEN_LEEWAY

    @classmethod
    def from_response(cls, body: dict[str, Any], previous: Self | None = None) -> Self:
        now = time.time()
        return cls(
            access_token=body["access_token"],
            expires_at=now + int(body.get("expires_in", 3600)),
            refreshed_at=now,
            refresh_token=body.get("refresh_token")
            or (previous.refresh_token if previous else None),
            scope=body.get("scope") or (previous.scope if previous else ""),
        )


def _post(url: str, **data: str) -> Response:
    return requests.post(url, data={"client_id": CLIENT_ID, **data}, timeout=AUTH_TIMEOUT)


def _error(response: Response) -> str:
    try:
        return response.json()["error"]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {response.status_code}"


class _TokenManager:
    def __init__(self) -> None:
        self.token_file = get_config_home() / "mediux-token.json"
        self._lock = FileLock(get_config_home() / "mediux-token.lock", timeout=30)

    def _load(self) -> _Token | None:
        try:
            return decode(self.token_file.read_bytes(), type=_Token)
        except (FileNotFoundError, DecodeError):
            return None

    def _save(self, token: _Token) -> None:
        write_atomic(path=self.token_file, content=encode(token))

    def start_device_login(self) -> DeviceCode:
        response = _post(DEVICE_CODE_URL, scope=SCOPE, resource=API_BASE)
        response.raise_for_status()
        return decode(response.content, type=DeviceCode)

    def poll_device_login(self, device: DeviceCode) -> TokenStatus:
        deadline = time.monotonic() + device.expires_in
        interval = device.interval
        while time.monotonic() < deadline:
            time.sleep(interval)
            try:
                response = _post(TOKEN_URL, grant_type=DEVICE_GRANT, device_code=device.device_code)
            except (requests.ConnectionError, Timeout) as err:
                LOGGER.warning("[Mediux] Device poll failed (%s); retrying", err)
                continue
            if response.ok:
                token = _Token.from_response(body=response.json())
                if not token.refresh_token:
                    raise AuthenticationError("No refresh token returned")
                with self._lock:
                    self._save(token=token)
                return self.status()
            error = _error(response=response)
            if error == "slow_down":
                interval += SLOW_DOWN_STEP
            elif error != "authorization_pending":
                raise AuthenticationError(f"Login failed: {error}")
        raise AuthenticationError("Code expired before approval; run login again.")

    def logout(self) -> bool:
        revoked = False
        with self._lock:
            token = self._load()
            if token and token.refresh_token:
                try:
                    revoked = _post(
                        REVOKE_URL,
                        token=token.refresh_token,
                        token_type_hint="refresh_token",  # noqa: S106
                    ).ok
                except RequestException as err:
                    LOGGER.warning("[Mediux] Revoke failed (%s); deleting local token", err)
            self.token_file.unlink(missing_ok=True)
        return revoked

    def _refresh(self, token: _Token) -> _Token:
        if not token.refresh_token:
            raise AuthenticationError("No refresh token stored; run login.")
        response = _post(TOKEN_URL, grant_type="refresh_token", refresh_token=token.refresh_token)
        if response.status_code in (400, 401, 403):
            raise AuthenticationError(f"Refresh rejected ({_error(response)}); run login.")
        response.raise_for_status()
        return _Token.from_response(body=response.json(), previous=token)

    def get_access_token(self) -> str:
        token = self._load()
        if token and token.is_fresh:
            return token.access_token
        with self._lock:
            token = self._load()
            if not token:
                raise AuthenticationError("Not logged in; run login.")
            if token.is_fresh:
                return token.access_token
            token = self._refresh(token=token)
            self._save(token=token)
            return token.access_token

    def status(self) -> TokenStatus:
        token = self._load()
        if not token:
            return TokenStatus(logged_in=False)
        now = time.time()
        return TokenStatus(
            logged_in=True,
            scope=token.scope,
            access_expires_in=timedelta(seconds=token.expires_at - now),
            since_refresh=timedelta(seconds=now - token.refreshed_at),
            has_refresh_token=bool(token.refresh_token),
        )


class Mediux:
    def __init__(
        self,
        timeout: timedelta = timedelta(seconds=60),
        cache_path: Path | None = None,
        *,
        refresh: bool = False,
    ) -> None:
        self.timeout = timeout.total_seconds()
        self._oauth = _TokenManager()
        self._session = CachedSession(
            backend=SQLiteCache(
                db_path=cache_path or (get_cache_home() / "mediux-cache.sqlite"), serializer="json"
            ),
            expire_after=SET_EXPIRY,
            urls_expire_after={
                f"{API_HOST}/*/sets": SET_EXPIRY,
                f"{API_HOST}/*/tmdb/*": METADATA_EXPIRY,
                f"{API_HOST}/movies/*": METADATA_EXPIRY,
            },
            allowable_codes=(200, 302),
            always_revalidate=refresh,
        )
        self._session.headers["User-Agent"] = USER_AGENT
        self._retry = Retry(
            total=3, backoff_factor=1, status_forcelist=(502, 503, 504), raise_on_status=False
        )
        self._session.mount("https://", HTTPAdapter(max_retries=self._retry))
        self._paused_until = 0.0

    def close(self) -> None:
        self._session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def login(self) -> TokenStatus:
        try:
            device = self._oauth.start_device_login()
        except RequestException as err:
            raise ServiceError(str(err)) from err
        code = device.user_code
        if len(code) == 8 and "-" not in code:
            code = f"{code[:4]}-{code[4:]}"
        uri = escape(device.verification_uri)
        lines = [
            f"Go to [link={uri}]{uri}[/link] and enter:",
            "",
            f"    [bold cyan]{escape(code)}[/]",
        ]
        if device.verification_uri_complete:
            full = escape(device.verification_uri_complete)
            lines += ["", f"Or open directly: [link={full}]{full}[/link]"]
        lines += [
            "",
            f"[dim]Code expires in {device.expires_in // 60} minutes and works once.[/dim]",
        ]
        CONSOLE.print(Panel("\n".join(lines), title="Connect Mediux", expand=False))
        try:
            with CONSOLE.status("Waiting for approval…"):
                status = self._oauth.poll_device_login(device=device)
        except RequestException as err:
            raise ServiceError(str(err)) from err
        CONSOLE.print(
            f"[green]Logged in.[/] Approved scopes: [bold]{escape(status.scope or '(unknown)')}[/]"
        )
        return status

    def logout(self) -> bool:
        return self._oauth.logout()

    def status(self) -> TokenStatus:
        return self._oauth.status()

    def _get(self, url: str, auth: bool = False, **kwargs: Any) -> Response:
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            if time.monotonic() < self._paused_until:
                raise MediuxError(429, "request.rateLimited", "Rate limited by Mediux; try later.")
            response = self._send(url=url, auth=auth, **kwargs)
            if response.status_code != 429 or attempt == RATE_LIMIT_RETRIES:
                break
            retry_after = response.headers.get("Retry-After")
            wait = self._retry.parse_retry_after(retry_after) if retry_after else RATE_LIMIT_WAIT
            if wait > MAX_RATE_LIMIT_WAIT:
                self._paused_until = time.monotonic() + wait
                break
            response.close()
            with CONSOLE.status(rf"\[Mediux] Rate limited, retrying in {wait:.0f}s"):
                time.sleep(wait)
        if response.status_code >= 400:
            raise self._error(response=response)
        return response

    def _send(self, url: str, auth: bool, **kwargs: Any) -> Response:
        try:
            headers = {"Authorization": f"Bearer {self._oauth.get_access_token()}"} if auth else {}
            return self._session.get(
                urljoin(API_BASE, url), headers=headers, timeout=self.timeout, **kwargs
            )
        except Timeout as err:
            raise ServiceError("Mediux took too long to respond") from err
        except RequestException as err:
            raise ServiceError(str(err)) from err

    def _error(self, response: Response) -> ServiceError:
        status = response.status_code
        try:
            error = decode(response.content, type=_ErrorEnvelope).error
            code, message = error.code, error.message
            reference = error.request_id or response.headers.get("cf-ray")
        except DecodeError:
            code, message, reference = None, response.reason, response.headers.get("cf-ray")
        if reference:
            message = f"{message} (ref {reference})"
        if status in (401, 403):
            return AuthenticationError(f"{message}; run login again.")
        return MediuxError(status=status, code=code, message=message)

    def _get_data(self, url: str, type_: type[T], **kwargs: Any) -> T:
        response = self._get(url=url, **kwargs)
        try:
            return decode(decode(response.content, type=_Envelope).data, type=type_)
        except DecodeError as err:
            raise ServiceError(f"Unexpected response from {url}: {err}") from err

    def _list_sets(
        self, family: str, tmdb_id: int, exclude_usernames: Collection[str]
    ) -> list[SetSummary]:
        path = self._resolve(family=family, tmdb_id=tmdb_id)
        if path is None:
            return []
        sets = self._get_data(url=f"{path}/sets", type_=list[SetSummary])
        excluded = {x.lower() for x in exclude_usernames}
        return [x for x in sets if x.creator.username.lower() not in excluded]

    def _resolve(self, family: str, tmdb_id: int) -> str | None:
        try:
            lookup = self._get(url=f"/{family}/tmdb/{tmdb_id}", allow_redirects=False)
        except MediuxError as err:
            if err.status == 404:
                return None
            raise
        # Caches from earlier versions hold the followed redirect rather than the 302.
        return lookup.headers.get("Location") or urlparse(lookup.url).path

    def _get_or_none(self, url: str, type_: type[T]) -> T | None:
        try:
            return self._get_data(url=url, type_=type_)
        except MediuxError as err:
            if err.status in (404, 410):
                return None
            raise

    def list_show_sets(
        self, tmdb_id: int, exclude_usernames: Collection[str] = ()
    ) -> list[SetSummary]:
        return self._list_sets("shows", tmdb_id=tmdb_id, exclude_usernames=exclude_usernames)

    def list_movie_sets(
        self, tmdb_id: int, exclude_usernames: Collection[str] = ()
    ) -> list[SetSummary]:
        return self._list_sets("movies", tmdb_id=tmdb_id, exclude_usernames=exclude_usernames)

    def list_collection_sets(
        self, tmdb_id: int, exclude_usernames: Collection[str] = ()
    ) -> list[SetSummary]:
        return self._list_sets("collections", tmdb_id=tmdb_id, exclude_usernames=exclude_usernames)

    def get_movie(self, tmdb_id: int) -> MovieDetails | None:
        path = self._resolve(family="movies", tmdb_id=tmdb_id)
        return None if path is None else self._get_or_none(url=path, type_=MovieDetails)

    def get_show_set(self, set_id: int) -> ShowSet | None:
        return self._get_or_none(url=f"/show-set/{set_id}", type_=ShowSet)

    def get_movie_set(self, set_id: int) -> MovieSet | None:
        return self._get_or_none(url=f"/movie-set/{set_id}", type_=MovieSet)

    def get_collection_set(self, set_id: int) -> CollectionSet | None:
        return self._get_or_none(url=f"/collection-set/{set_id}", type_=CollectionSet)

    def download_image(
        self, image: Image, output: Path, description: str, *, as_jpg: bool = False
    ) -> None:
        output.parent.mkdir(parents=True, exist_ok=True)
        if as_jpg:
            url = f"{IMAGE_BASE}/assets/jpg/{image.id}.jpg"
        else:
            url = f"{IMAGE_BASE}/assets/original/{image.id}.{image.extension}"
        fd, tmp = tempfile.mkstemp(dir=output.parent, prefix=f".{output.name}.", suffix=".part")
        try:
            with (
                Progress(console=CONSOLE, expand=True, transient=True) as progress,
                os.fdopen(fd, "wb") as stream,
            ):
                task = progress.add_task(f"Downloading {escape(description)}", total=None)
                response = self._get(url=url, stream=True, expire_after=DO_NOT_CACHE)
                with response:
                    progress.update(
                        task, total=int(response.headers.get("Content-Length", 0)) or None
                    )
                    for chunk in response.iter_content(chunk_size=8192):
                        stream.write(chunk)
                        progress.advance(task, len(chunk))
            Path(tmp).replace(output)
        except (ServiceError, RequestException, OSError) as err:
            Path(tmp).unlink(missing_ok=True)
            raise ServiceError(f"Unable to download {url}: {err}") from err
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
