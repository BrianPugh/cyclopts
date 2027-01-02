""":class:`StdioPath` - A Path subclass that treats ``-`` as stdin/stdout.

Requires Python 3.12+ for proper Path subclassing support.
"""

import io
import sys
from pathlib import Path
from typing import IO, TYPE_CHECKING

from cyclopts.parameter import Parameter

if TYPE_CHECKING:
    from collections.abc import Buffer


class _NonClosingIOWrapper:
    """Wrapper around an IO stream that doesn't close on context exit.

    This is used to wrap stdin/stdout so they can be used as context managers
    without being closed when the context exits.
    """

    def __init__(self, stream: IO, detach_on_exit: bool = False):
        self._stream = stream
        self._detach_on_exit = detach_on_exit

    def __enter__(self):
        return self._stream

    def __exit__(self, *args):
        # Flush any buffered data (important for TextIOWrapper)
        self._stream.flush()
        if self._detach_on_exit:
            self._stream.detach()  # Detach TextIOWrapper without closing underlying buffer

    def __getattr__(self, name):
        return getattr(self._stream, name)


@Parameter(allow_leading_hyphen=True, metavar="PATH")
class StdioPath(Path):
    """A :class:`~pathlib.Path` subclass that treats ``-`` as stdin/stdout."""

    STDIO_STRING: str = "-"
    """The string that represents stdin/stdout. Override in subclasses for custom behavior."""

    @property
    def is_stdio(self) -> bool:
        """Return True if this represents stdin/stdout.

        Override this property in subclasses for custom matching logic
        (e.g., matching multiple strings or using pattern matching).
        """
        return str(self) == self.STDIO_STRING

    def __repr__(self):
        return f"{type(self).__name__}({str(self)!r})"

    def exists(self, *, follow_symlinks: bool = True) -> bool:
        """Return True if path exists. Always True for stdio."""
        return True if self.is_stdio else super().exists(follow_symlinks=follow_symlinks)

    def open(  # pyright: ignore[reportIncompatibleMethodOverride]
        self,
        mode: str = "r",
        buffering: int = -1,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ):
        """Open the file or return stdin/stdout.

        For stdio paths, returns a wrapper around the appropriate stream
        (stdin for reading, stdout for writing) that doesn't close on context exit.
        For redirected text-only streams, omit encoding, errors, and newline.
        For regular paths, behaves like the standard Path.open().
        """
        if not self.is_stdio:
            return super().open(mode, buffering, encoding, errors, newline)

        writing = any(char in mode for char in "wax")
        stdio = sys.stdout if writing else sys.stdin
        if writing:
            # Earlier output may still sit in the text layer, above the binary buffer.
            stdio.flush()
        if "b" in mode:
            return _NonClosingIOWrapper(stdio.buffer)
        if not hasattr(stdio, "buffer"):
            if encoding is not None or errors is not None or newline is not None:
                raise ValueError("Encoding, errors, and newline cannot be set on a text-only standard stream.")
            return _NonClosingIOWrapper(stdio)

        text_stream = io.TextIOWrapper(
            stdio.buffer,
            encoding=encoding or "utf-8",
            errors=errors or "strict",
            newline=newline,
        )
        return _NonClosingIOWrapper(text_stream, detach_on_exit=True)

    def read_text(self, encoding: str | None = None, errors: str | None = None, newline: str | None = None) -> str:
        """Read entire contents as text."""
        if self.is_stdio:
            with self.open("r", encoding=encoding, errors=errors, newline=newline) as stream:
                return stream.read()
        # newline parameter added in Python 3.13
        if sys.version_info >= (3, 13):
            return super().read_text(encoding=encoding, errors=errors, newline=newline)
        with super().open("r", encoding=encoding, errors=errors, newline=newline) as stream:
            return stream.read()

    def read_bytes(self) -> bytes:
        """Read entire contents as bytes."""
        if self.is_stdio:
            return sys.stdin.buffer.read()
        return super().read_bytes()

    def write_text(
        self,
        data: str,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> int:
        """Write text data."""
        if self.is_stdio:
            with self.open("w", encoding=encoding, errors=errors, newline=newline) as stream:
                return stream.write(data)
        return super().write_text(data, encoding=encoding, errors=errors, newline=newline)

    def write_bytes(self, data: "Buffer") -> int:
        """Write binary data."""
        if self.is_stdio:
            sys.stdout.flush()
            return sys.stdout.buffer.write(data)
        return super().write_bytes(data)
