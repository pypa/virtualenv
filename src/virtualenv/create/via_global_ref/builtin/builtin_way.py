from __future__ import annotations

__lazy_modules__ = [
    "virtualenv.seed.wheels.embed",
]

from abc import ABC
from typing import TYPE_CHECKING

from virtualenv.create.creator import Creator
from virtualenv.create.describe import Describe
from virtualenv.seed.wheels.embed import MIN, OLDEST_SUPPORTED

if TYPE_CHECKING:
    from python_discovery import PythonInfo

    from virtualenv.config.cli.parser import VirtualEnvOptions


class VirtualenvBuiltin(Creator, Describe, ABC):
    """A creator that does operations itself without delegation, if we can create it we can also describe it.

    :param options: the CLI options, as for :class:`virtualenv.create.creator.Creator`
    :param interpreter: the host interpreter the environment is created from

    """

    def __init__(self, options: VirtualEnvOptions, interpreter: PythonInfo) -> None:
        Creator.__init__(self, options, interpreter)
        Describe.__init__(self, self.dest, interpreter)


def unsupported_target(interpreter: PythonInfo) -> str | None:
    """Explain why the creators virtualenv ships refuse the interpreter.

    A creator plugin decides for an older interpreter itself, so only these creators enforce the minimum.

    :param interpreter: the interpreter the environment is created from

    :returns: ``None`` for a supported interpreter, otherwise a message naming it and the minimum version

    """
    if interpreter.version_info[:2] >= OLDEST_SUPPORTED:
        return None
    return (
        f"virtualenv requires Python {MIN} or later to create environments, "
        f"got Python {interpreter.version_release_str}"
    )


__all__ = [
    "VirtualenvBuiltin",
    "unsupported_target",
]
