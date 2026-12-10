__all__ = ["Settings"]

import logging
from pathlib import Path
from typing import Annotated, ClassVar, Self

from msgspec import Meta, Struct, convert, field, structs, to_builtins
from msgspec.toml import decode, encode
from rich.panel import Panel
from rich.text import Text

from lumora import get_cache_home, get_config_home
from lumora.console import CONSOLE
from lumora.utils import write_atomic

LOGGER = logging.getLogger(__name__)
HttpUrl = Annotated[str, Meta(max_length=2083, pattern=r"^https?://[^\s/$.?#].[^\s]*$")]
SECRET_FIELDS = frozenset({"token"})


class SettingsStruct(Struct, rename="kebab"): ...


class CoversSettings(SettingsStruct):
    path: Path = field(default_factory=lambda: get_cache_home() / "covers")
    store: bool = True

    def __post_init__(self) -> None:
        self.path = self.path.expanduser()


class ServiceSettings(SettingsStruct):
    base_url: HttpUrl | None = None
    token: str | None = None

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/") if self.base_url else None


class JellyfinSettings(ServiceSettings):
    base_url: HttpUrl | None = None


class PlexSettings(ServiceSettings):
    base_url: HttpUrl | None = None


class ServicesSettings(SettingsStruct):
    jellyfin: JellyfinSettings = field(default_factory=JellyfinSettings)
    plex: PlexSettings = field(default_factory=PlexSettings)


class Settings(SettingsStruct):
    _file: ClassVar[Path] = get_config_home() / "settings.toml"

    covers: CoversSettings = field(default_factory=CoversSettings)
    exclude_usernames: list[str] = field(default_factory=list)
    kometa_integration: bool = False
    only_priority_usernames: bool = False
    priority_usernames: list[str] = field(default_factory=list)
    services: ServicesSettings = field(default_factory=ServicesSettings)

    @classmethod
    def load(cls) -> Self:
        if not cls._file.exists():
            return cls().save()
        content = _strip_blanks(value=decode(cls._file.read_bytes()))
        return convert(content, cls, dec_hook=_decode_hook)

    def save(self) -> Self:
        content = encode(_none_to_blank(value=to_builtins(self, enc_hook=_encode_hook)))
        if self._file.exists() and self._file.read_bytes() == content:
            return self
        write_atomic(path=self._file, content=content)
        return self

    @classmethod
    def display(cls) -> None:
        defaults = _flatten(value=cls())
        overrides = _flatten(value=cls.load())
        default_vals = [
            _format(key=k, value=v, dim=overrides.get(k, v) != v) for k, v in defaults.items()
        ]
        override_vals = [_format(key=k, value=v) for k, v in overrides.items() if defaults[k] != v]
        CONSOLE.print(Panel.fit(Text("\n").join(default_vals), title="Default"))
        CONSOLE.print(Panel.fit(Text("\n").join(override_vals), title=str(cls._file)))


def _strip_blanks(value: object) -> object:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return [x for x in map(_strip_blanks, value) if x != ""]
    if isinstance(value, dict):
        return {k: v for k, v in ((k, _strip_blanks(v)) for k, v in value.items()) if v != ""}
    return value


def _none_to_blank(value: object) -> object:
    if value is None:
        return ""
    if isinstance(value, list):
        return [_none_to_blank(x) for x in value]
    if isinstance(value, dict):
        return {k: _none_to_blank(v) for k, v in value.items()}
    return value


def _decode_hook(type_: type, value: object) -> object:
    if type_ is Path and isinstance(value, str):
        return Path(value)
    raise NotImplementedError


def _encode_hook(value: object) -> object:
    if isinstance(value, Path):
        return str(value)
    raise NotImplementedError


def _flatten(value: Struct, prefix: str = "") -> dict[str, object]:
    output: dict[str, object] = {}
    for info in structs.fields(value):
        key, item = f"{prefix}{info.encode_name}", getattr(value, info.name)
        if isinstance(item, Struct):
            output |= _flatten(value=item, prefix=f"{key}.")
        elif info.name in SECRET_FIELDS and item:
            output[key] = "********"
        else:
            output[key] = item
    return output


def _format(key: str, value: object, dim: bool = False) -> Text:
    if value is None or isinstance(value, bool):
        style = "repr.none" if value is None else f"repr.bool_{str(value).lower()}"
        text = Text(str(value).lower(), style)
    elif isinstance(value, Path):
        text = Text(str(value), "repr.path")
    elif isinstance(value, (int, float)):
        text = Text(str(value), "repr.number")
    elif isinstance(value, list):
        text = Text(", ".join(map(str, value)) or "[]", "repr.str")
    else:
        text = Text(str(value), "repr.str")
    line = Text.assemble((key, "repr.attrib_name"), ": ", text)
    if dim:
        line.stylize("dim")
    return line
