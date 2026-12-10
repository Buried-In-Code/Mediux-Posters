__all__ = ["register"]

import logging
from argparse import Namespace, _SubParsersAction

from rich.markup import escape
from rich_argparse import HelpPreviewAction, RichHelpFormatter

from lumora.cli._common import add_common_arguments, start
from lumora.console import CONSOLE
from lumora.errors import ServiceError
from lumora.mediux import Mediux
from lumora.sync import ArtworkCache, MediaSet, Syncer

LOGGER = logging.getLogger(__name__)


def register(subparsers: _SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "set",
        help="Apply specific Mediux sets to a media server, by set URL or id.",
        formatter_class=RichHelpFormatter,
    )
    add_common_arguments(parser=parser)
    parser.add_argument("sets", nargs="+", metavar="SET", help="Mediux set URLs or ids.")
    parser.add_argument(
        "--generate-help-preview", action=HelpPreviewAction, path="docs/img/lumora_set.svg"
    )
    parser.set_defaults(func=run)


def _parse_set_id(value: str) -> int | None:
    last = value.rstrip("/").rsplit("/", 1)[-1]
    return int(last) if last.isascii() and last.isdecimal() else None


def _get_set(mediux: Mediux, set_id: int) -> MediaSet | None:
    return (
        mediux.get_show_set(set_id=set_id)
        or mediux.get_movie_set(set_id=set_id)
        or mediux.get_collection_set(set_id=set_id)
    )


def run(args: Namespace) -> int:
    settings, service = start(service=args.service, debug=args.debug)
    failures = 0
    with service, Mediux(refresh=True) as mediux, ArtworkCache(service=str(args.service)) as cache:
        syncer = Syncer(service=service, mediux=mediux, cache=cache, settings=settings)
        for idx, value in enumerate(args.sets, start=1):
            if (set_id := _parse_set_id(value=value)) is None:
                LOGGER.error("'%s' isn't a Mediux set URL or id", value)
                failures += 1
                continue
            try:
                with CONSOLE.status(rf"\[Mediux] Fetching set {set_id}"):
                    media_set = _get_set(mediux=mediux, set_id=set_id)
            except ServiceError as err:
                LOGGER.error("Unable to fetch set %d: %s", set_id, err)
                failures += 1
                continue
            if media_set is None:
                LOGGER.error("[Mediux] No set found with id %d", set_id)
                failures += 1
                continue
            CONSOLE.print(rf"[{idx}/{len(args.sets)}] {escape(media_set.title)} \[set-{set_id}]")
            syncer.apply_set(media_set=media_set)
    return 1 if failures or syncer.failures else 0
