__all__ = ["build_parser"]

from argparse import ArgumentParser

from rich_argparse import HelpPreviewAction, RichHelpFormatter

from lumora import __project__, __version__
from lumora.cli.set import register as register_set
from lumora.cli.settings import register as register_settings
from lumora.cli.sync import register as register_sync


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(prog=__project__, formatter_class=RichHelpFormatter)
    parser.add_argument("--version", action="version", version=f"Lumora v{__version__}")
    parser.add_argument(
        "--generate-help-preview", action=HelpPreviewAction, path="docs/img/lumora.svg"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    register_set(subparsers=subparsers)
    register_settings(subparsers=subparsers)
    register_sync(subparsers=subparsers)
    return parser
