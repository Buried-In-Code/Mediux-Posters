__all__ = ["register"]

from argparse import Namespace, _SubParsersAction

from rich_argparse import HelpPreviewAction, RichHelpFormatter

from lumora.cli._common import add_common_arguments, enum_arg, start
from lumora.console import CONSOLE
from lumora.mediux import Mediux
from lumora.sync import ArtworkCache, Syncer
from lumora.utils import MediaType


def register(subparsers: _SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "sync",
        help="Update a media server with the best matching artwork from Mediux.",
        formatter_class=RichHelpFormatter,
    )
    add_common_arguments(parser=parser)
    parser.add_argument(
        "-T",
        "--skip-type",
        action="append",
        type=enum_arg(enum_type=MediaType),
        choices=list(MediaType),
        default=[],
        metavar="TYPE",
        help="Media type to skip. Specify this option multiple times to skip multiple types.",
    )
    parser.add_argument(
        "-L",
        "--skip-library",
        action="append",
        default=[],
        metavar="LIBRARY",
        help="Library to skip. Specify this option multiple times to skip multiple libraries.",
    )
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Choose which set to use when a priority creator has several for the same media.",
    )
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Re-upload all artwork and re-check Mediux for changes, ignoring cached results.",
    )
    parser.add_argument(
        "--generate-help-preview", action=HelpPreviewAction, path="docs/img/lumora_sync.svg"
    )
    parser.set_defaults(func=run)


def run(args: Namespace) -> int:
    settings, service = start(service=args.service, debug=args.debug)
    with (
        service,
        Mediux(refresh=args.force) as mediux,
        ArtworkCache(service=str(args.service)) as cache,
    ):
        syncer = Syncer(
            service=service,
            mediux=mediux,
            cache=cache,
            settings=settings,
            interactive=args.interactive,
            force=args.force,
        )
        for media_type in MediaType:
            if media_type in args.skip_type:
                continue
            CONSOLE.rule(f"{service.name} {media_type.title()}s", align="left", style="title")
            syncer.sync(media_type=media_type, skip_libraries=args.skip_library)
    return 1 if syncer.failures else 0
