from typing import Annotated

import pytest

from cyclopts import MissingArgumentError, Parameter, env_var_split


def test_env_var_unset_use_signature_default(app, assert_parse_args, monkeypatch):
    @app.default
    def foo(bar: Annotated[int, Parameter(env_var="BAR")] = 123):
        pass

    monkeypatch.delenv("BAR", raising=False)
    assert_parse_args(foo, "")


def test_env_var_set_use_env_var(app, assert_parse_args, monkeypatch):
    @app.default
    def foo(bar: Annotated[int, Parameter(env_var="BAR")] = 123):
        pass

    monkeypatch.setenv("BAR", "456")
    assert_parse_args(foo, "", 456)


def test_env_var_set_use_env_var_no_default(app, assert_parse_args, monkeypatch):
    @app.default
    def foo(bar: Annotated[int, Parameter(env_var="BAR")]):
        pass

    monkeypatch.setenv("BAR", "456")
    assert_parse_args(foo, "", 456)

    monkeypatch.delenv("BAR")
    with pytest.raises(MissingArgumentError):
        app.parse_args([], exit_on_error=False)


def test_env_var_list_set_use_env_var(app, assert_parse_args, monkeypatch):
    @app.default
    def foo(bar: Annotated[int, Parameter(env_var=["BAR", "BAZ"])] = 123):
        pass

    monkeypatch.setenv("BAR", "456")

    assert_parse_args(foo, [], 456)


def test_env_var_unset_list_use_signature_default(app, assert_parse_args, monkeypatch):
    @app.default
    def foo(bar: Annotated[int, Parameter(env_var=["BAR", "BAZ"])] = 123):
        pass

    monkeypatch.delenv("BAR", raising=False)
    monkeypatch.delenv("BAZ", raising=False)

    assert_parse_args(foo, [])


def test_env_var_list_value_whitespace_split(app, assert_parse_args, monkeypatch):
    """An iterable-typed ``Parameter(env_var=...)`` value is split by ``env_var_split``.

    ``Parameter.env_var_split`` is documented as the function that "splits up the
    read-in ``Parameter.env_var`` value"; its default splits iterables on
    whitespace.  Regression: the env-sourcing path appended the raw value as a
    single token without splitting, so ``list[int]`` from ``"1 2 3"`` raised a
    CoercionError instead of yielding ``[1, 2, 3]``.
    """

    @app.default
    def foo(bar: Annotated[list[int], Parameter(env_var="BAR")] = []):  # noqa: B006
        pass

    monkeypatch.setenv("BAR", "1 2 3")
    assert_parse_args(foo, [], [1, 2, 3])


def test_env_var_tuple_value_whitespace_split(app, assert_parse_args, monkeypatch):
    """A multi-token (``tuple[int, int]``) env value is whitespace-split into elements."""

    @app.default
    def foo(bar: Annotated[tuple[int, int], Parameter(env_var="BAR")] = (0, 0)):
        pass

    monkeypatch.setenv("BAR", "5 6")
    assert_parse_args(foo, [], (5, 6))


def test_env_var_path_list_value_pathsep_split(app, assert_parse_args, monkeypatch, mocker):
    """A ``list[Path]`` env value is split on ``os.pathsep`` (mirrors PATH-style vars)."""
    from pathlib import Path

    mocker.patch("cyclopts._env_var.os.pathsep", ":")

    @app.default
    def foo(bar: Annotated[list[Path], Parameter(env_var="BAR")] = []):  # noqa: B006
        pass

    monkeypatch.setenv("BAR", "/a/b:/c/d")
    assert_parse_args(foo, [], [Path("/a/b"), Path("/c/d")])


def test_env_var_path_list_explicit_delimiter(app, assert_parse_args, monkeypatch):
    from pathlib import Path

    def split_on_comma(type_, value, **kwargs):
        return env_var_split(type_, value, delimiter=",")

    @app.default
    def foo(bar: Annotated[list[Path], Parameter(env_var="BAR", env_var_split=split_on_comma)]):
        pass

    monkeypatch.setenv("BAR", "one,two")
    assert_parse_args(foo, [], [Path("one"), Path("two")])


def test_env_var_split_documented_signature(app, assert_parse_args, monkeypatch):
    """A custom ``env_var_split`` only needs the documented ``(type_, val)`` signature."""

    def split_on_comma(type_, val):
        return val.split(",")

    @app.default
    def foo(bar: Annotated[list[str], Parameter(env_var="BAR", env_var_split=split_on_comma)]):
        pass

    monkeypatch.setenv("BAR", "one,two")
    assert_parse_args(foo, [], ["one", "two"])


def test_env_var_str_value_with_spaces_not_split(app, assert_parse_args, monkeypatch):
    """A scalar-typed env value is passed through as a single token, spaces and all."""

    @app.default
    def foo(bar: Annotated[str, Parameter(env_var="BAR")] = ""):
        pass

    monkeypatch.setenv("BAR", "a b c")
    assert_parse_args(foo, [], "a b c")


def test_env_var_single_path_value_with_pathsep_not_split(app, assert_parse_args, monkeypatch, mocker):
    """A scalar ``Path`` env value containing ``os.pathsep`` stays a single path."""
    from pathlib import Path

    mocker.patch("cyclopts._env_var.os.pathsep", ":")

    @app.default
    def foo(bar: Annotated[Path, Parameter(env_var="BAR")] = Path()):
        pass

    monkeypatch.setenv("BAR", "/a/b:/c/d")
    assert_parse_args(foo, [], Path("/a/b:/c/d"))


def test_env_var_var_positional_after_defaulted_parameters(app, monkeypatch):
    """``*args`` filled from the environment while the parameters before it keep their defaults."""

    @app.default
    def backup(
        dest: str = "/backup",
        /,
        level: int = 3,
        *sources: Annotated[str, Parameter(env_var="BACKUP_SOURCES")],
    ):
        return dest, level, sources

    monkeypatch.setenv("BACKUP_SOURCES", "etc home")
    assert app([]) == ("/backup", 3, ("etc", "home"))
    assert app(["--level", "5"]) == ("/backup", 5, ("etc", "home"))


def test_env_var_var_positional_not_passed_to_var_keyword(app, monkeypatch):
    """``*args`` filled from the environment must not end up inside ``**kwargs``."""

    @app.default
    def backup(
        dest: str = "/backup",
        *sources: Annotated[str, Parameter(env_var="BACKUP_SOURCES")],
        **options: str,
    ):
        return dest, sources, options

    monkeypatch.setenv("BACKUP_SOURCES", "etc home")
    assert app(["--compress", "zstd"]) == ("/backup", ("etc", "home"), {"compress": "zstd"})


def test_env_var_positional_only_after_defaulted_parameter(app, monkeypatch):
    """A positional-only parameter filled from the environment while the one before it keeps its default."""

    @app.default
    def resize(width: int = 1, height: Annotated[int, Parameter(env_var="HEIGHT")] = 2, /, **options: str):
        return width, height, options

    monkeypatch.setenv("HEIGHT", "5")
    assert app([]) == (1, 5, {})
