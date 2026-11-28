"""The command line prints Arabic titles even when stdout is a legacy code page.

On Windows a redirected stdout uses cp1252, which cannot encode Arabic. A folder run printed the
first title, failed, and stopped. The fix makes the output UTF-8.

Positive control: the legacy stream really does refuse Arabic (so the test is not vacuous). Then the
same stream, after the fix, writes the title and it can be read back as UTF-8.
"""

import io

import pytest

from transcribe_engine.cli import main as cli

TITLE = "القراءة الأولى - قراءة في مقدمة ابن خلدون"


def _legacy_stream() -> io.TextIOWrapper:
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")


def test_a_legacy_code_page_stream_refuses_an_arabic_title() -> None:
    stream = _legacy_stream()
    with pytest.raises(UnicodeEncodeError):
        stream.write(TITLE)


def test_after_the_fix_the_title_is_written_as_utf8() -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", newline="\n")
    cli._utf8_output(stream)
    stream.write(TITLE + "\n")
    stream.flush()
    assert raw.getvalue().decode("utf-8") == TITLE + "\n"


def test_a_stream_that_cannot_be_reconfigured_is_left_alone() -> None:
    buffer = io.StringIO()
    cli._utf8_output(buffer)  # no reconfigure: must not raise
    buffer.write(TITLE)
    assert buffer.getvalue() == TITLE
