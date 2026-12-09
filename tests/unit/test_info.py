from __future__ import annotations

import pytest

from virtualenv import info


@pytest.mark.parametrize(
    ("case_sensitive", "path", "expected"),
    [
        pytest.param(True, "/Opt/Foo", "/Opt/Foo", id="case-sensitive"),
        pytest.param(False, "/Opt/Foo", "/opt/foo", id="case-insensitive"),
        pytest.param(False, "/Opt/Straße", "/opt/strasse", id="case-insensitive-casefold"),
    ],
)
def test_fs_path_id(monkeypatch: pytest.MonkeyPatch, case_sensitive: bool, path: str, expected: str) -> None:
    monkeypatch.setattr(info, "fs_is_case_sensitive", lambda: case_sensitive)
    assert info.fs_path_id(path) == expected
