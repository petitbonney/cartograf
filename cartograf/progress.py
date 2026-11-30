"""Progress bars for the crawl steps, drawn on stderr.

On a terminal a bar is redrawn in place, and log records emitted while it is shown
are printed above it (through `LogHandler`). Elsewhere (CI, a pipe, a file) nothing
is redrawn: the step is logged at INFO every `LOG_EVERY` seconds and when it ends.
"""

from __future__ import annotations

import logging
import shutil
import sys
import threading
import time
from typing import TextIO

log = logging.getLogger("cartograf")

LOG_EVERY = 10.0  # seconds between INFO lines when not on a terminal
REDRAW_EVERY = 0.1  # seconds between redraws on a terminal
LABEL_WIDTH = 13

# Guards the terminal: a bar redraw and a log record never interleave.
_lock = threading.RLock()
_active: Progress | None = None


def _duration(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _is_tty(stream) -> bool:
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


def _bar_chars(stream) -> tuple[str, str]:
    try:
        "█░".encode(getattr(stream, "encoding", None) or "ascii")
        return "█", "░"
    except (LookupError, UnicodeEncodeError):
        return "#", "-"


class Progress:
    """`with Progress("fetch", total=n) as bar: ... bar.advance()`; advance from one thread."""

    def __init__(self, label: str, total: int, stream: TextIO | None = None):
        self.label = label
        self.total = max(0, total)
        self.done = 0
        self.note = ""
        self.stream = stream or sys.stderr
        self.tty = _is_tty(self.stream)
        self._start = self._last_log = time.monotonic()
        self._last_draw = 0.0
        self._prev: Progress | None = None

    def __enter__(self) -> Progress:
        global _active
        with _lock:
            self._prev, _active = _active, self
            self._draw(force=True)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        global _active
        with _lock:
            _active = self._prev
            if not self.total:
                return
            if self.tty:
                # The finished (or interrupted) bar stays on screen.
                self._draw(force=True)
                self.stream.write("\n")
                self.stream.flush()
            elif exc_type is None:
                log.info("%s", self._summary())

    def advance(self, n: int = 1, note: str | None = None) -> None:
        self.done = min(self.total, self.done + n)
        if note is not None:
            self.note = note
        self._tick()

    def set_note(self, note: str) -> None:
        self.note = note
        self._tick()

    # -- drawing

    def _tick(self) -> None:
        if self.tty:
            self._draw()
        elif self.total and self.done < self.total:
            now = time.monotonic()
            if now - self._last_log >= LOG_EVERY:
                self._last_log = now
                log.info("%s", self._summary())

    def _summary(self) -> str:
        elapsed = time.monotonic() - self._start
        text = f"{self.label}: {self.done}/{self.total} ({_duration(elapsed)})"
        return f"{text}, {self.note}" if self.note else text

    def line(self, width: int) -> str:
        elapsed = time.monotonic() - self._start
        if self.done and self.done < self.total:
            eta = _duration(elapsed / self.done * (self.total - self.done))
        else:
            eta = "-:--" if self.done < self.total else "0:00"
        n = len(str(self.total))
        pct = 100 * self.done // self.total if self.total else 100
        stats = f" {self.done:>{n}}/{self.total} {pct:>3}%  {_duration(elapsed)} < {eta}"
        note = f"  {self.note}" if self.note else ""
        head = f"{self.label:<{LABEL_WIDTH}} "
        bar_width = max(10, min(40, width - len(head) - len(stats) - len(note) - 2))
        filled = bar_width * self.done // self.total if self.total else bar_width
        full, empty = _bar_chars(self.stream)
        text = head + full * filled + empty * (bar_width - filled) + stats + note
        return text[: max(1, width - 1)]

    def _draw(self, force: bool = False) -> None:
        if not self.tty or not self.total:
            return
        now = time.monotonic()
        if not force and now - self._last_draw < REDRAW_EVERY and self.done < self.total:
            return
        with _lock:
            self._last_draw = now
            width = shutil.get_terminal_size((100, 24)).columns
            self.stream.write("\r" + self.line(width) + "\x1b[K")
            self.stream.flush()

    def _clear(self) -> None:
        if self.tty and self.total:
            self.stream.write("\r\x1b[K")
            self.stream.flush()


class LogHandler(logging.StreamHandler):
    """A stderr handler that prints records above the progress bar shown, if any."""

    def emit(self, record: logging.LogRecord) -> None:
        with _lock:
            bar = _active
            if bar is not None:
                bar._clear()
            super().emit(record)
            if bar is not None:
                bar._draw(force=True)
