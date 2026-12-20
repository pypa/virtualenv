from __future__ import annotations

__lazy_modules__ = [
    "hashlib",
    "typing",
    "virtualenv.info",
    "virtualenv.seed.wheels.util",
    "zipfile",
]

import hashlib
import zipfile
from pathlib import Path
from typing import Final

from virtualenv.info import IS_ZIPAPP, ROOT
from virtualenv.seed.wheels.util import Wheel, python_series

#: The folder holding the bundled seed wheels.
BUNDLE_FOLDER: Final[Path] = Path(__file__).absolute().parent
#: The bundled wheel file names, keyed by the Python version they support, then by distribution.
BUNDLE_SUPPORT: Final[dict[str, dict[str, str]]] = {
    "3.10": {
        "pip": "pip-26.3.1-py3-none-any.whl",
        "setuptools": "setuptools-84.2.1-py3-none-any.whl",
    },
    "3.11": {
        "pip": "pip-26.3.1-py3-none-any.whl",
        "setuptools": "setuptools-84.2.1-py3-none-any.whl",
    },
    "3.12": {
        "pip": "pip-26.3.1-py3-none-any.whl",
        "setuptools": "setuptools-84.2.1-py3-none-any.whl",
    },
    "3.13": {
        "pip": "pip-26.3.1-py3-none-any.whl",
        "setuptools": "setuptools-84.2.1-py3-none-any.whl",
    },
    "3.14": {
        "pip": "pip-26.3.1-py3-none-any.whl",
        "setuptools": "setuptools-84.2.1-py3-none-any.whl",
    },
    "3.15": {
        "pip": "pip-26.3.1-py3-none-any.whl",
        "setuptools": "setuptools-84.2.1-py3-none-any.whl",
    },
    "3.16": {
        "pip": "pip-26.3.1-py3-none-any.whl",
        "setuptools": "setuptools-84.2.1-py3-none-any.whl",
    },
}
#: The newest Python version with bundled wheels.
MAX: Final[str] = next(reversed(BUNDLE_SUPPORT))
#: The oldest Python version with bundled wheels.
MIN: Final[str] = next(iter(BUNDLE_SUPPORT))


def _release_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


# oldest target Python version virtualenv still bundles seed wheels for; anything below this has no embedded pip
#: The oldest Python version bundled wheels support, as a release tuple.
OLDEST_SUPPORTED: Final[tuple[int, ...]] = _release_tuple(MIN)

# SHA-256 of every bundled wheel. Verified on load so a corrupted or tampered wheel on disk fails loud instead of
# being handed to pip. Generated together with ``BUNDLE_SUPPORT`` by ``tasks/upgrade_wheels.py``.
#: The SHA-256 digest of each bundled wheel file, keyed by file name.
BUNDLE_SHA256: Final[dict[str, str]] = {
    "pip-26.3.1-py3-none-any.whl": "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb",
    "setuptools-84.2.1-py3-none-any.whl": "ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2",
}

_VERIFIED_WHEELS: Final[set[str]] = set()


def get_embed_wheel(distribution: str, for_py_version: str | None) -> Wheel | None:
    """Return the bundled wheel that ships with virtualenv for a given distribution and Python version.

    :param distribution: project name of the seed package, for example ``pip`` or ``setuptools``.
    :param for_py_version: major.minor Python version string the environment will be created for, or a longer version
        whose leading series is used, or ``None`` to use the newest bundle.

    :returns: a :class:`Wheel` pointing at the verified bundled file, or ``None`` when no wheel is bundled for the
        requested combination, including target versions below the oldest bundled one.

    :raises RuntimeError: if the bundled wheel on disk fails SHA-256 verification.

    """
    # a full version such as 3.13.7 must still find the 3.13 bundle; comparing the extra component would miss it
    if for_py_version is not None:
        for_py_version = python_series(for_py_version)
    if for_py_version is None or _release_tuple(for_py_version) > _release_tuple(MAX):
        # no specific target, or a Python newer than anything bundled: reuse the newest bundle
        mapping = BUNDLE_SUPPORT[MAX]
    else:  # versions below the oldest bundled one fall through to None instead of an incompatible newer wheel
        mapping = BUNDLE_SUPPORT.get(for_py_version)
    if not mapping:
        return None
    wheel_file = mapping.get(distribution)
    if wheel_file is None:
        return None
    path = BUNDLE_FOLDER / wheel_file
    _verify_bundled_wheel(path)
    return Wheel.from_path(path)


def _verify_bundled_wheel(path: Path) -> None:
    name = path.name
    if name in _VERIFIED_WHEELS:
        return
    expected = BUNDLE_SHA256.get(name)
    if expected is None:
        msg = f"bundled wheel {name} has no recorded sha256 in BUNDLE_SHA256"
        raise RuntimeError(msg)
    if (actual := _hash_bundled_wheel(path)) != expected:
        msg = f"bundled wheel {name} sha256 mismatch: expected {expected}, got {actual}"
        raise RuntimeError(msg)
    _VERIFIED_WHEELS.add(name)


def _hash_bundled_wheel(path: Path) -> str:
    # ``path`` is under the package directory; when virtualenv runs from a zipapp the wheel lives inside the
    # archive and cannot be opened as a regular file, so read the bytes straight from the zipapp entry.
    digest = hashlib.sha256()
    if IS_ZIPAPP:
        entry = path.resolve().relative_to(Path(ROOT).resolve()).as_posix()
        with zipfile.ZipFile(ROOT, "r") as archive, archive.open(entry) as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
    else:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
    return digest.hexdigest()


__all__ = [
    "BUNDLE_FOLDER",
    "BUNDLE_SHA256",
    "BUNDLE_SUPPORT",
    "MAX",
    "MIN",
    "OLDEST_SUPPORTED",
    "get_embed_wheel",
]
