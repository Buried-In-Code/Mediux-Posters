__all__ = ["CONSOLE", "setup_logging"]

import logging
from logging import Formatter, Handler
from logging.handlers import RotatingFileHandler

from rich.console import Console
from rich.logging import RichHandler
from rich.theme import Theme
from rich.traceback import install

from lumora import __project__, get_state_home

CONSOLE = Console(
    theme=Theme(
        {
            "title": "#4682B4",
            "logging.level.debug": "dim white",
            "logging.level.info": "white",
            "logging.level.warning": "yellow",
            "logging.level.error": "bold red",
            "logging.level.critical": "bold magenta",
        }
    )
)
# NOISY_LOGGERS = ("filelock", "pyrate_limiter", "requests", "requests_cache", "urllib3")


def setup_logging(debug: bool = False) -> None:
    install(show_locals=debug, max_frames=3, console=CONSOLE)
    console_handler = RichHandler(
        rich_tracebacks=True,
        tracebacks_show_locals=True,
        omit_repeated_times=False,
        show_level=True,
        show_time=False,
        show_path=debug,
        console=CONSOLE,
    )
    console_handler.setFormatter(Formatter("%(message)s"))
    handlers: list[Handler] = [console_handler]
    try:
        handlers.append(
            RotatingFileHandler(
                get_state_home() / f"{__project__}.log",
                maxBytes=1_000_000,
                backupCount=3,
                encoding="utf-8",
            )
        )
    except OSError as err:
        CONSOLE.print(f"[logging.level.warning]File logging disabled: {err}")
    logging.basicConfig(
        format="[%(asctime)s] [%(levelname)-8s] %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        level=logging.DEBUG if debug else logging.INFO,
        handlers=handlers,
        force=True,
    )


#    for name in NOISY_LOGGERS:
#        logging.getLogger(name).setLevel(logging.INFO if debug else logging.WARNING)
