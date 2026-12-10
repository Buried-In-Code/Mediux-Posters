__all__ = ["register"]

from argparse import Namespace, _SubParsersAction

from rich_argparse import HelpPreviewAction, RichHelpFormatter

from lumora.settings import Settings


def register(subparsers: _SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "settings", help="Display app settings and defaults.", formatter_class=RichHelpFormatter
    )
    parser.add_argument(
        "--generate-help-preview", action=HelpPreviewAction, path="docs/img/lumora_settings.svg"
    )
    parser.set_defaults(func=run)


def run(args: Namespace) -> int:  # noqa: ARG001
    Settings.display()
    return 0
