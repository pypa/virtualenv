from __future__ import annotations

import pytest

from virtualenv import info
from virtualenv.info import fs_path_id


@pytest.mark.parametrize(
    ("case_sensitive", "path", "expected"),
    [
        (True, "/Opt/Foo", "/Opt/Foo"),
        (False, "/Opt/Foo", "/opt/foo"),
        (False, "/Opt/Straße", "/opt/strasse"),
    ],
)
def test_fs_path_id(monkeypatch: pytest.MonkeyPatch, case_sensitive: bool, path: str, expected: str) -> None:
    monkeypatch.setattr(info, "fs_is_case_sensitive", lambda: case_sensitive)
    assert fs_path_id(path) == expected
