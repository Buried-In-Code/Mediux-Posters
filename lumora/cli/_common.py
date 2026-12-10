__all__ = ["add_common_arguments", "enum_arg", "start"]

import logging
from argparse import ArgumentParser
from collections.abc import Callable
from enum import Enum
from platform import python_version

from lumora import __version__
from lumora.console import setup_logging
from lumora.errors import ServiceError
from lumora.services import BaseService, ServiceName, create_service
from lumora.settings import Settings

LOGGER = logging.getLogger(__name__)


def enum_arg(enum_type: type[Enum]) -> Callable[[str], Enum]:
    def convert(value: str) -> Enum:
        value = value.lower()
        for member in enum_type:
            if member.value.lower() == value or member.name.lower() == value:
                return member
        raise ValueError(f"invalid choice: {value}")

    return convert


def add_common_arguments(parser: ArgumentParser) -> None:
    parser.add_argument(
        "service",
        type=enum_arg(enum_type=ServiceName),
        choices=list(ServiceName),
        help="The media server to update.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug mode to show extra logging information for troubleshooting.",
    )


def start(service: ServiceName, debug: bool) -> tuple[Settings, BaseService]:
    setup_logging(debug=debug)
    LOGGER.info("Lumora v%s", __version__)
    LOGGER.info("Python v%s", python_version())
    settings = Settings.load().save()
    try:
        client = create_service(name=service, settings=settings)
    except ServiceError as err:
        LOGGER.error("%s", err)
        raise SystemExit(1) from err
    if not client.validate():
        raise SystemExit(1)
    return settings, client
