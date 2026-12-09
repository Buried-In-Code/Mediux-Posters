# Lumora

[![PyPI - Python](https://img.shields.io/pypi/pyversions/Mediux-Posters.svg?label=Python&style=flat-square&logo=PyPI&logoColor=white)](https://pypi.python.org/pypi/Mediux-Posters/)
[![PyPI - Status](https://img.shields.io/pypi/status/Mediux-Posters.svg?label=Status&style=flat-square&logo=PyPI&logoColor=white)](https://pypi.python.org/pypi/Mediux-Posters/)
[![PyPI - Version](https://img.shields.io/pypi/v/Mediux-Posters.svg?label=Version&style=flat-square&logo=PyPI&logoColor=white)](https://pypi.python.org/pypi/Mediux-Posters/)
[![PyPI - License](https://img.shields.io/pypi/l/Mediux-Posters.svg?label=License&style=flat-square&logo=PyPI&logoColor=white)](https://opensource.org/licenses/MIT)

[![prek](https://img.shields.io/badge/prek-grey?style=flat-square&logo=prek&logoColor=white)](https://github.com/j178/prek)
[![Ruff](https://img.shields.io/badge/Ruff-grey?style=flat-square&logo=ruff&logoColor=white)](https://github.com/astral-sh/ruff)
[![ty](https://img.shields.io/badge/ty-grey?style=flat-square&logo=ty&logoColor=white)](https://github.com/astral-sh/ty)

[![Linting](https://github.com/Buried-In-Code/Mediux-Posters/actions/workflows/linting.yaml/badge.svg)](https://github.com/Buried-In-Code/Mediux-Posters/actions/workflows/linting.yaml)
[![Testing](https://github.com/Buried-In-Code/Mediux-Posters/actions/workflows/testing.yaml/badge.svg)](https://github.com/Buried-In-Code/Mediux-Posters/actions/workflows/testing.yaml)
[![Publishing](https://github.com/Buried-In-Code/Mediux-Posters/actions/workflows/publishing.yaml/badge.svg)](https://github.com/Buried-In-Code/Mediux-Posters/actions/workflows/publishing.yaml)

Fetches Show, Movie, and Collection artwork from Mediux and updates Plex/Jellyfin using TMDB IDs.

_Jellyfin Collections are not yet supported._

## Installation

### Pipx

1. Ensure you have [Pipx](https://pipx.pypa.io/stable/) installed: `pipx --version`
2. Install the project: `pipx install Mediux-Posters`

## Usage

<details><summary>lumora Commands</summary>

![lumora help](docs/img/lumora.svg)

</details>
<details><summary>lumora sync</summary>

![lumora sync command help](docs/img/lumora_sync.svg)

</details>
<details><summary>lumora set</summary>

![lumora set help](docs/img/lumora_set.svg)

</details>
<details><summary>lumora settings</summary>

![lumora settings help](docs/img/lumora_settings.svg)

</details>

## Notes

- When running a sync/show/collection/movie it will keep downloading sets until all the needed posters are found.
  - **Show, Collection, Movie:** Poster, Backdrop, Logo (and Album/SquareArt only on Plex)
  - **Season:** Poster, Backdrop
  - **Episode:** TitleCard, Backdrop
- To enable support for Collections in Plex, each Collection needs to have a label with its tmdb-id, in the format of `tmdb-<number>`.\
  If using Kometa, refer to [this comment](https://github.com/Buried-In-Code/Mediux-Posters/issues/12#issuecomment-2622002859) to have Kometa add these labels.

## Settings

To set Plex and/or Jellyfin details, update the file: `~/.config/lumora/settings.toml`.
File will be created on first run.

### Example File

```toml
exclude_usernames = []
kometa_integration = false
only_priority_usernames = false
priority_usernames = []

[covers]
path = "~/.cache/lumora/covers"
store = true

[jellyfin]
base_url = "http://127.0.0.1:8096"
token = "<Token>"

[plex]
base_url = "http://127.0.0.1:32400"
token = "<Token>"
```

### Details

- `covers.path`

  Folder location as to where to store downloaded covers.

- `covers.store`

  Wether to store the images in the cache between runs, useful when running multiple services to not have to redownload images.

- `exclude_usernames`

  A list of usernames whose sets should be ignored when running a sync.

- `kometa_integration`

  If enabled, will remove the `Overlay` label from any media Mediux-Posters uploads a poster/backdrop/title-card to.

- `only_priority_usernames`

  A boolean flag that limits downloading sets to ones created by the users specified in `priority_usernames`.
  If set to `false`, all sets will be considered unless explicitly excluded in `exclude_usernames`.

- `priority_usernames`

  A list of usernames whose sets should take priority when running a sync.
  If `only_priority_usernames` is set to `true`, only sets from these users will be used.

## Socials

[![Social - Matrix](https://img.shields.io/matrix/The-Dev-Environment:matrix.org?label=The-Dev-Environment&style=for-the-badge&logo=matrix&logoColor=white)](https://matrix.to/#/#The-Dev-Environment:matrix.org)
