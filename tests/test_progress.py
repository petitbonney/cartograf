import io
import logging

from cartograf import progress
from cartograf.progress import LogHandler, Progress


class Tty(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True


def test_terminal_bar_is_redrawn_in_place_and_left_on_screen():
    out = Tty()
    with Progress("poms", total=4, stream=out) as bar:
        for _ in range(4):
            bar.advance(note="1 errors")
    text = out.getvalue()
    assert text.startswith("\r")
    assert text.endswith("\n")
    last = text.rstrip("\n").split("\r")[-1]
    assert "4/4 100%" in last and "1 errors" in last and "█" in last


def test_line_fits_the_terminal_width():
    bar = Progress("release poms", total=1000, stream=Tty())
    bar.done = 250
    bar.note = "a long note " * 10
    for width in (40, 80, 200):
        assert len(bar.line(width)) < width
    assert "250/1000  25%" in bar.line(200)


def test_ascii_bar_when_the_terminal_cannot_encode_blocks():
    out = Tty()
    out.encoding = "ascii"
    bar = Progress("poms", total=2, stream=out)
    bar.done = 1
    assert "#" in bar.line(80) and "█" not in bar.line(80)


def test_not_a_terminal_logs_the_step_once_done(caplog):
    out = io.StringIO()
    caplog.set_level(logging.INFO, logger="cartograf")
    with Progress("branches", total=3, stream=out) as bar:
        for _ in range(3):
            bar.advance()
    assert out.getvalue() == ""
    assert [r.getMessage().split(" (")[0] for r in caplog.records] == ["branches: 3/3"]


def test_not_a_terminal_logs_now_and_then(caplog, monkeypatch):
    monkeypatch.setattr(progress, "LOG_EVERY", 0.0)
    caplog.set_level(logging.INFO, logger="cartograf")
    with Progress("poms", total=3, stream=io.StringIO()) as bar:
        for _ in range(3):
            bar.advance()
    assert [r.getMessage().split(" (")[0] for r in caplog.records] == ["poms: 1/3", "poms: 2/3", "poms: 3/3"]


def test_empty_step_shows_nothing(caplog):
    out = Tty()
    caplog.set_level(logging.INFO, logger="cartograf")
    with Progress("release poms", total=0, stream=out):
        pass
    assert out.getvalue() == "" and not caplog.records


def test_log_records_go_above_the_bar():
    out = Tty()
    logger = logging.getLogger("test_progress")
    logger.propagate = False
    handler = LogHandler(out)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(handler)
    try:
        with Progress("poms", total=2, stream=out) as bar:
            bar.advance()
            logger.warning("grp/svc@main: boom")
            bar.advance()
        logger.warning("after")
    finally:
        logger.removeHandler(handler)
    text = out.getvalue()
    # The bar line is cleared, the record printed, then the bar redrawn below it.
    assert "\r\x1b[KWARNING grp/svc@main: boom\n\r" in text
    assert text.endswith("\nWARNING after\n")
    assert progress._active is None
