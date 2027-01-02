"""Tests for StdioPath, a Path subclass that treats "-" as stdin/stdout."""

import sys
from contextlib import redirect_stdout
from io import BufferedWriter, BytesIO, StringIO, TextIOWrapper
from pathlib import Path
from typing import Annotated

import pytest

from cyclopts import Parameter
from cyclopts.exceptions import UnknownOptionError
from cyclopts.types import StdioPath

# Basic StdioPath construction and properties


def test_stdio_path_dash_is_stdio():
    p = StdioPath("-")
    assert p.is_stdio is True


def test_stdio_path_regular_is_not_stdio():
    p = StdioPath("/tmp/test.txt")
    assert p.is_stdio is False


def test_stdio_path_isinstance_path():
    p = StdioPath("-")
    assert isinstance(p, Path)


def test_stdio_path_str_dash():
    p = StdioPath("-")
    assert str(p) == "-"


def test_stdio_path_str_regular():
    path_str = "/tmp/test.txt"
    p = StdioPath(path_str)
    # Path normalizes separators on different platforms
    assert str(p) == str(Path(path_str))


def test_stdio_path_repr_dash():
    p = StdioPath("-")
    assert repr(p) == "StdioPath('-')"


def test_stdio_path_repr_regular():
    path_str = "/tmp/test.txt"
    p = StdioPath(path_str)
    # Path normalizes separators on different platforms
    assert repr(p) == f"StdioPath({str(Path(path_str))!r})"


def test_stdio_path_fspath_dash():
    import os

    p = StdioPath("-")
    assert os.fspath(p) == "-"


def test_stdio_path_fspath_regular():
    import os

    path_str = "/tmp/test.txt"
    p = StdioPath(path_str)
    # Path normalizes separators on different platforms
    assert os.fspath(p) == os.fspath(Path(path_str))


# exists() behavior


def test_stdio_path_exists_always_true_for_dash():
    p = StdioPath("-")
    assert p.exists() is True


def test_stdio_path_exists_false_for_nonexistent(tmp_path):
    p = StdioPath(tmp_path / "nonexistent.txt")
    assert p.exists() is False


def test_stdio_path_exists_true_for_existing(tmp_path):
    f = tmp_path / "existing.txt"
    f.touch()
    p = StdioPath(f)
    assert p.exists() is True


# open() behavior


def test_stdio_path_open_read_text_from_stdin(monkeypatch):
    p = StdioPath("-")
    fake_stdin = type("FakeStdin", (), {"buffer": BytesIO(b"hello world")})()
    monkeypatch.setattr(sys, "stdin", fake_stdin)
    with p.open("r") as f:
        assert f.read() == "hello world"


def test_stdio_path_open_write_text_to_stdout(capfdbinary):
    p = StdioPath("-")
    with p.open("w") as f:
        f.write("hello world")
    assert capfdbinary.readouterr().out == b"hello world"


@pytest.mark.parametrize("use_open", [False, True])
def test_stdio_path_reads_text_only_stdin(monkeypatch, use_open):
    stdin = StringIO("café\n")
    monkeypatch.setattr(sys, "stdin", stdin)
    path = StdioPath("-")

    if use_open:
        with path.open("r") as stream:
            assert stream.read() == "café\n"
    else:
        assert path.read_text() == "café\n"
    assert not stdin.closed


@pytest.mark.parametrize("use_open", [False, True])
def test_stdio_path_writes_text_only_stdout(use_open):
    stdout = StringIO()
    path = StdioPath("-")

    with redirect_stdout(stdout):
        if use_open:
            with path.open("w") as stream:
                assert stream.write("café\n") == 5
        else:
            assert path.write_text("café\n") == 5
    assert stdout.getvalue() == "café\n"


@pytest.mark.parametrize("options", [{"encoding": "utf-8"}, {"errors": "strict"}, {"newline": ""}])
def test_stdio_path_cannot_reconfigure_text_only_stdout(options):
    with redirect_stdout(StringIO()), pytest.raises(ValueError, match="text-only standard stream"):
        StdioPath("-").write_text("café", **options)


@pytest.mark.parametrize("mode", ["x", "xb", "x+"])
def test_stdio_path_open_exclusive_create_writes_to_stdout(capfdbinary, mode):
    p = StdioPath("-")
    with p.open(mode) as f:
        if "b" in mode:
            f.write(b"hello world")
        else:
            f.write("hello world")
    assert capfdbinary.readouterr().out == b"hello world"


def test_stdio_path_open_read_binary_from_stdin(monkeypatch):
    p = StdioPath("-")
    fake_stdin = type("FakeStdin", (), {"buffer": BytesIO(b"binary data")})()
    monkeypatch.setattr(sys, "stdin", fake_stdin)
    with p.open("rb") as f:
        assert f.read() == b"binary data"


def test_stdio_path_open_write_binary_to_stdout(capfdbinary):
    p = StdioPath("-")
    with p.open("wb") as f:
        f.write(b"binary data")
    assert capfdbinary.readouterr().out == b"binary data"


def test_stdio_path_open_regular_file_read(tmp_path):
    f = tmp_path / "test.txt"
    f.write_text("file content")
    p = StdioPath(f)
    with p.open("r") as fh:
        assert fh.read() == "file content"


def test_stdio_path_open_regular_file_write(tmp_path):
    f = tmp_path / "test.txt"
    p = StdioPath(f)
    with p.open("w") as fh:
        fh.write("new content")
    assert f.read_text() == "new content"


# read_text, read_bytes, write_text, write_bytes


def test_stdio_path_read_text_from_stdin(monkeypatch):
    p = StdioPath("-")
    fake_stdin = type("FakeStdin", (), {"buffer": BytesIO(b"hello world")})()
    monkeypatch.setattr(sys, "stdin", fake_stdin)
    assert p.read_text() == "hello world"


def test_stdio_path_read_text_from_stdin_with_encoding(monkeypatch):
    p = StdioPath("-")
    fake_stdin = type("FakeStdin", (), {"buffer": BytesIO("café".encode("latin-1"))})()
    monkeypatch.setattr(sys, "stdin", fake_stdin)
    assert p.read_text(encoding="latin-1") == "café"


def test_stdio_path_read_bytes_from_stdin(monkeypatch):
    p = StdioPath("-")
    fake_stdin = type("FakeStdin", (), {"buffer": BytesIO(b"binary data")})()
    monkeypatch.setattr(sys, "stdin", fake_stdin)
    assert p.read_bytes() == b"binary data"


def test_stdio_path_write_text_to_stdout(capfdbinary):
    p = StdioPath("-")
    p.write_text("hello world")
    assert capfdbinary.readouterr().out == b"hello world"


def test_stdio_path_write_text_to_stdout_with_encoding(capfdbinary):
    p = StdioPath("-")
    p.write_text("café", encoding="latin-1")
    assert capfdbinary.readouterr().out == "café".encode("latin-1")


@pytest.mark.parametrize("newline", ["", "\r\n"])
def test_stdio_path_write_text_returns_character_count(capfdbinary, newline):
    data = "café\n"
    assert StdioPath("-").write_text(data, newline=newline) == len(data)
    assert capfdbinary.readouterr().out == data.replace("\n", newline or "\n").encode()


def test_stdio_path_write_bytes_to_stdout(capfdbinary):
    p = StdioPath("-")
    p.write_bytes(b"binary data")
    assert capfdbinary.readouterr().out == b"binary data"


def test_stdio_path_read_text_regular_file(tmp_path):
    f = tmp_path / "test.txt"
    f.write_text("file content")
    p = StdioPath(f)
    assert p.read_text() == "file content"


@pytest.mark.parametrize(
    ("newline", "expected"),
    [
        (None, "one\ntwo\nthree\n"),
        ("", "one\r\ntwo\rthree\n"),
    ],
)
def test_stdio_path_read_text_regular_file_with_newline(tmp_path, newline, expected):
    f = tmp_path / "lines.txt"
    f.write_bytes(b"one\r\ntwo\rthree\n")
    assert StdioPath(f).read_text(encoding="utf-8", newline=newline) == expected


def test_stdio_path_read_bytes_regular_file(tmp_path):
    f = tmp_path / "test.bin"
    f.write_bytes(b"binary content")
    p = StdioPath(f)
    assert p.read_bytes() == b"binary content"


def test_stdio_path_write_text_regular_file(tmp_path):
    f = tmp_path / "test.txt"
    p = StdioPath(f)
    p.write_text("new content")
    assert f.read_text() == "new content"


def test_stdio_path_write_bytes_regular_file(tmp_path):
    f = tmp_path / "test.bin"
    p = StdioPath(f)
    p.write_bytes(b"binary content")
    assert f.read_bytes() == b"binary content"


# StdioPath integration with cyclopts


def test_stdio_path_allow_leading_hyphen(app, assert_parse_args):
    """StdioPath should accept '-' as a positional argument."""

    @app.default
    def main(path: StdioPath):
        pass

    assert_parse_args(main, "-", StdioPath("-"))


def test_stdio_path_regular_path(app, assert_parse_args, tmp_path):
    """StdioPath should accept regular paths."""
    f = tmp_path / "test.txt"

    @app.default
    def main(path: StdioPath):
        pass

    assert_parse_args(main, [str(f)], StdioPath(f))


def test_stdio_path_with_annotated(app, assert_parse_args):
    """StdioPath should work when wrapped in Annotated."""

    @app.default
    def main(path: Annotated[StdioPath, Parameter(help="Input path")]):
        pass

    assert_parse_args(main, "-", StdioPath("-"))


def test_stdio_path_multiple_args(app, assert_parse_args, tmp_path):
    """Multiple StdioPath arguments should work."""
    f = tmp_path / "out.txt"

    @app.default
    def main(
        input_path: Annotated[StdioPath, Parameter(help="Input")],
        output_path: Annotated[StdioPath, Parameter(help="Output")],
    ):
        pass

    assert_parse_args(main, ["-", str(f)], StdioPath("-"), StdioPath(f))


def test_stdio_path_keyword_args(app, assert_parse_args, tmp_path):
    """StdioPath should accept '-' as a keyword argument."""
    f = tmp_path / "out.txt"

    @app.default
    def main(
        input_path: Annotated[StdioPath, Parameter(help="Input")],
        output_path: Annotated[StdioPath, Parameter(help="Output")],
    ):
        pass

    assert_parse_args(main, ["--input-path", "-", "--output-path", str(f)], StdioPath("-"), StdioPath(f))
    assert_parse_args(main, ["--input-path=-", f"--output-path={f}"], StdioPath("-"), StdioPath(f))


def test_stdio_path_optional_without_annotated(app, assert_parse_args):
    """StdioPath | None with default value should accept '-' as positional argument.

    Regression test for issue #740.
    """

    @app.default
    def main(
        input_: StdioPath,
        output: StdioPath | None = None,
    ):
        pass

    assert_parse_args(main, ["-", "-"], StdioPath("-"), StdioPath("-"))


def test_stdio_path_annotated_without_default(app, assert_parse_args):
    """Annotated StdioPath without default should accept '-' as positional argument.

    Regression test for issue #740.
    """

    @app.default
    def main(
        input_: StdioPath,
        output: Annotated[StdioPath, Parameter(name=["--output", "-o"])],
    ):
        pass

    assert_parse_args(main, ["-", "-"], StdioPath("-"), StdioPath("-"))
    assert_parse_args(main, ["-", "--output", "-"], StdioPath("-"), StdioPath("-"))
    assert_parse_args(main, ["-", "-o", "-"], StdioPath("-"), StdioPath("-"))


def test_stdio_path_annotated_optional_with_default(app, assert_parse_args):
    """Annotated StdioPath | None with default should accept '-' as positional argument.

    Regression test for issue #740.
    This is the specific combination that was broken.
    """

    @app.default
    def main(
        input_: StdioPath,
        output: Annotated[StdioPath | None, Parameter(name=["--output", "-o"])] = None,
    ):
        pass

    assert_parse_args(main, ["-", "-"], StdioPath("-"), StdioPath("-"))
    assert_parse_args(main, ["-", "--output", "-"], StdioPath("-"), StdioPath("-"))
    assert_parse_args(main, ["-", "-o", "-"], StdioPath("-"), StdioPath("-"))


def test_stdio_path_list(app, assert_parse_args, tmp_path):
    """A list of StdioPath should accept '-' as an element."""
    f = tmp_path / "test.txt"

    @app.default
    def main(paths: list[StdioPath], *, verbose: bool = False):
        pass

    assert_parse_args(main, ["-", str(f)], [StdioPath("-"), StdioPath(f)])
    assert_parse_args(main, ["--paths", "-", "--paths", str(f)], [StdioPath("-"), StdioPath(f)])
    assert_parse_args(main, ["-", "--verbose"], [StdioPath("-")], verbose=True)


def test_stdio_path_list_unknown_option(app):
    """A mistyped option after '-' is reported rather than read as a path."""

    @app.default
    def main(paths: list[StdioPath], *, verbose: bool = False):
        pass

    with pytest.raises(UnknownOptionError):
        app.parse_args(["-", "--verbos"], exit_on_error=False, print_error=False)


def test_stdio_path_tuple(app, assert_parse_args, tmp_path):
    """A tuple of StdioPath should accept '-' as an element."""
    f = tmp_path / "out.txt"

    @app.default
    def main(paths: tuple[StdioPath, StdioPath]):
        pass

    assert_parse_args(main, ["-", str(f)], (StdioPath("-"), StdioPath(f)))


# Subclassing tests


def test_stdio_path_subclass_custom_string():
    """Subclasses can override STDIO_STRING for a different trigger."""

    class StdinPath(StdioPath):
        STDIO_STRING = "STDIN"

    class StdoutPath(StdioPath):
        STDIO_STRING = "STDOUT"

    p_in = StdinPath("STDIN")
    assert p_in.is_stdio is True
    assert str(p_in) == "STDIN"
    assert repr(p_in) == "StdinPath('STDIN')"

    p_out = StdoutPath("STDOUT")
    assert p_out.is_stdio is True
    assert str(p_out) == "STDOUT"
    assert repr(p_out) == "StdoutPath('STDOUT')"

    # "-" should not trigger stdio for these subclasses
    assert StdinPath("-").is_stdio is False
    assert StdoutPath("-").is_stdio is False

    # Regular paths should not be stdio
    assert StdinPath("/tmp/test.txt").is_stdio is False
    assert StdoutPath("/tmp/test.txt").is_stdio is False


def test_stdio_path_subclass_custom_matching():
    """Subclasses can override is_stdio for custom matching logic."""

    class MultiStdioPath(StdioPath):
        @property
        def is_stdio(self) -> bool:
            return str(self) in ("-", "STDIN", "STDOUT")

    assert MultiStdioPath("-").is_stdio is True
    assert MultiStdioPath("STDIN").is_stdio is True
    assert MultiStdioPath("STDOUT").is_stdio is True
    assert MultiStdioPath("/tmp/test.txt").is_stdio is False


def _write_opened(path, mode, data):
    with path.open(mode) as f:
        f.write(data)


@pytest.mark.parametrize(
    "write",
    [
        lambda p: p.write_text("body"),
        lambda p: p.write_bytes(b"body"),
        lambda p: _write_opened(p, "w", "body"),
        lambda p: _write_opened(p, "wb", b"body"),
    ],
    ids=["write_text", "write_bytes", "open_w", "open_wb"],
)
def test_stdio_path_write_keeps_order_with_print(write, monkeypatch):
    raw = BytesIO()
    stdout = TextIOWrapper(BufferedWriter(raw), encoding="utf-8", newline="")
    monkeypatch.setattr(sys, "stdout", stdout)

    print("header", end=";")
    write(StdioPath("-"))
    stdout.flush()

    assert raw.getvalue() == b"header;body"
