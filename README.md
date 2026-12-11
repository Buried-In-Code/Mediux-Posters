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

- `lumora sync <service>` updates a single media server per run.
- Movies in a Mediux collection use the collection's sets first, then the movie's own sets for any images still missing, each in the order below, on every service (even without collection support).
- Sets from `exclude-usernames` are ignored. The rest are checked in order, stopping once every image is found:
  1. Users in `priority-usernames` order, each user's newest set first (with `--interactive`, you pick when a user has multiple sets with images still needed).
  2. Everyone else, newest set first.
- Images checked for:
  - **Show, Collection, Movie:** Poster, Backdrop, Logo, SquareArt (Plex only), Thumb (Jellyfin Shows and Movies only)
  - **Season:** Poster, Backdrop
  - **Episode:** TitleCard
- Uploaded images are tracked in `~/.cache/lumora/artwork.sqlite`, so only new or changed artwork is uploaded.\
  Uploaded artwork is only replaced by a set from a user higher in `priority-usernames`, or by an updated image in the same set; a newer set from the same user doesn't replace it.
- Mediux results are refreshed every 6 hours, so new sets and images show up on the next sync after that.\
  Use `--force` to re-check Mediux immediately and ignore previously uploaded artwork.
- `lumora set` applies the set to every copy of the matching media (e.g. a 4K and 1080p library), replacing any previously uploaded artwork.\
  A later `lumora sync` replaces it if a user higher in `priority-usernames` has a set.
- A failed download or upload is logged and that media is skipped; the rest of the run continues.\
  The command exits with `1` if anything failed, otherwise `0`.
- To enable support for Collections in Plex, each Collection needs to have a label with its tmdb-id, in the format of `tmdb-<number>`.\
  If using Kometa, refer to [this comment](https://github.com/Buried-In-Code/Mediux-Posters/issues/12#issuecomment-2622002859) to have Kometa add these labels.

## Settings

To set Plex and/or Jellyfin details, update the file: `~/.config/lumora/settings.toml`.
File will be created on first run.

### Example File

```toml
exclude-usernames = []
kometa-integration = false
only-priority-usernames = false
priority-usernames = []

[covers]
path = "~/.cache/lumora/covers"
store = true

[services.jellyfin]
base-url = "http://127.0.0.1:8096"
token = "<Token>"

[services.plex]
base-url = "http://127.0.0.1:32400"
token = "<Token>"
```

### Details

- `covers.path`

  Folder where downloaded images are saved, named by their Mediux image ID.

- `covers.store`

  Whether to keep downloaded images between runs, useful when syncing multiple services so images aren't downloaded again.

- `exclude-usernames`

  A list of usernames whose sets should be ignored when running a sync.

- `kometa-integration`

  If enabled, will remove the `Overlay` label from any Plex media Lumora uploads an image to.

- `only-priority-usernames`

  A boolean flag that limits downloading sets to ones created by the users specified in `priority-usernames`.
  If set to `false`, all sets will be considered unless explicitly excluded in `exclude-usernames`.

- `priority-usernames`

  A list of usernames whose sets should take priority when running a sync, in order of preference.
  If `only-priority-usernames` is set to `true`, only sets from these users will be used.

- `services.<name>.base-url` / `services.<name>.token`

  Connection details for each media server, required to sync to that service.

## Socials

[![Social - Matrix](https://img.shields.io/matrix/The-Dev-Environment:matrix.org?label=The-Dev-Environment&style=for-the-badge&logo=matrix&logoColor=white)](https://matrix.to/#/#The-Dev-Environment:matrix.org)
