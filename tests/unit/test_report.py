from __future__ import annotations

import gc
import io
import logging
import sys

import pytest

from virtualenv.report import LOGGER, safe_console_stream, setup_report


@pytest.fixture
def _clean_logger() -> None:
    yield
    for handler in list(LOGGER.handlers):
        LOGGER.removeHandler(handler)
    LOGGER.setLevel(logging.NOTSET)


@pytest.mark.usefixtures("_clean_logger")
def test_setup_report_backslash_replaces_unencodable_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    buffer = io.BytesIO()
    redirected = io.TextIOWrapper(buffer, encoding="cp1252", errors="surrogateescape")
    monkeypatch.setattr(sys, "stdout", redirected)

    setup_report(verbosity=2)
    LOGGER.warning("created 🎉 environment")
    redirected.flush()

    out = buffer.getvalue()
    assert b"created" in out
    assert b"\\U0001f389" in out
    captured = capsys.readouterr()
    assert "Logging error" not in captured.err


@pytest.mark.usefixtures("_clean_logger")
def test_setup_report_wraps_a_redirected_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    redirected = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="surrogateescape")
    monkeypatch.setattr(sys, "stdout", redirected)

    setup_report(verbosity=2)

    handler = LOGGER.handlers[-1]
    assert handler.stream is not redirected
    assert getattr(handler.stream, "errors", None) == "backslashreplace"


def test_safe_console_stream_wraps_a_redirect_with_backslashreplace() -> None:
    buffer = io.BytesIO()
    redirected = io.TextIOWrapper(buffer, encoding="cp1252", errors="surrogateescape")

    wrapped = safe_console_stream(redirected)

    # the original wrapper must outlive the write: its finalizer closes the shared buffer
    assert wrapped is not redirected
    assert (wrapped.encoding, wrapped.errors) == ("cp1252", "backslashreplace")
    wrapped.write("🎉")
    wrapped.flush()
    assert b"\\U0001f389" in buffer.getvalue()


def test_safe_console_stream_keeps_a_console() -> None:
    class FakeConsole(io.StringIO):
        def isatty(self) -> bool:
            return True

    stream = FakeConsole()
    assert safe_console_stream(stream) is stream


def test_safe_console_stream_passes_through_without_buffer() -> None:
    stream = io.StringIO()
    assert safe_console_stream(stream) is stream


def test_safe_console_stream_passes_through_closed_stream() -> None:
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    stream.close()
    assert safe_console_stream(stream) is stream


@pytest.mark.usefixtures("_clean_logger")
def test_setup_report_repeated_calls_do_not_close_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    buffer = io.BytesIO()
    redirected = io.TextIOWrapper(buffer, encoding="cp1252", errors="surrogateescape")
    monkeypatch.setattr(sys, "stdout", redirected)

    setup_report(verbosity=2)
    setup_report(verbosity=2)
    gc.collect()

    assert not redirected.closed
    assert not buffer.closed
    LOGGER.warning("still alive 🎉")
    assert b"still alive" in buffer.getvalue()
