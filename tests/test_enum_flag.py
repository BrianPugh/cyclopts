"""Tests for enum.Flag and enum.IntFlag support in cyclopts."""

from dataclasses import dataclass
from enum import Enum, Flag, IntFlag, auto
from textwrap import dedent
from typing import Annotated

import pytest

from cyclopts import App, MissingArgumentError, Parameter, convert
from cyclopts.config import Dict
from cyclopts.exceptions import CoercionError, UnknownOptionError


class Permission(Flag):
    """File permissions as bit flags."""

    READ = auto()
    """Enable read permissions."""
    WRITE = auto()
    """Enable write permissions."""
    EXECUTE = auto()
    """Enable execute permissions."""


class HttpStatus(IntFlag):
    INFORMATIONAL = 100
    SUCCESS = 200
    REDIRECTION = 300
    CLIENT_ERROR = 400
    SERVER_ERROR = 500


@dataclass
class User:
    name: str
    perms: Permission = Permission.READ


def test_flag_as_boolean_flags(app, assert_parse_args):
    """Test that Flag enum members are exposed as boolean CLI flags."""

    @app.default
    def main(perms: Permission = Permission.READ):
        pass

    assert_parse_args(main, "--perms.read", perms=Permission.READ)
    assert_parse_args(main, "--perms.write", perms=Permission.WRITE)
    assert_parse_args(main, "--perms.read --perms.write", perms=Permission.READ | Permission.WRITE)


def test_int_flag_as_boolean_flags(app, assert_parse_args):
    """Test that IntFlag enum members are exposed as boolean CLI flags."""

    @app.default
    def main(error_on: HttpStatus | None = None):
        pass

    assert_parse_args(main, "")
    assert_parse_args(main, "--error-on.success", error_on=HttpStatus.SUCCESS)


@pytest.mark.parametrize(
    "command",
    ["--perms read --perms write", "read write"],
)
def test_flag_with_list_str_input(app, assert_parse_args, command):
    """Test that Flag enum members are exposed as boolean CLI flags."""

    @app.default
    def main(perms: Permission = Permission.READ):
        pass

    assert_parse_args(main, command, Permission.READ | Permission.WRITE)


def test_flag_unknown_member_str(app):
    @app.default
    def main(perms: Permission = Permission.READ):
        pass

    with pytest.raises(CoercionError):
        app("foo", exit_on_error=False)


def test_flag_unknown_member_option(app):
    @app.default
    def main(perms: Permission = Permission.READ):
        pass

    with pytest.raises(UnknownOptionError):
        app("--perms.foo", exit_on_error=False)


def test_flag_as_boolean_flags_star_name(app, assert_parse_args, console):
    """Test that Flag enum members are exposed as boolean CLI flags."""

    @app.default
    def main(perms: Annotated[Permission, Parameter(name="*", negative_bool="")] = Permission.READ):
        """Manage file permissions."""
        pass

    # Test individual flags
    assert_parse_args(main, "--read", Permission.READ)
    assert_parse_args(main, "--write", Permission.WRITE)
    assert_parse_args(main, "--execute", Permission.EXECUTE)

    # Test multiple flags combined
    assert_parse_args(main, "--read --write", Permission.READ | Permission.WRITE)
    assert_parse_args(main, "--read --write --execute", Permission.READ | Permission.WRITE | Permission.EXECUTE)

    # Test help output
    with console.capture() as capture:
        app.help_print([], console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_enum_flag [OPTIONS]

        Manage file permissions.

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ --read     Enable read permissions. [default: False]               │
        │ --write    Enable write permissions. [default: False]              │
        │ --execute  Enable execute permissions. [default: False]            │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert expected == actual


def test_flag_with_default_value(app, assert_parse_args):
    """Test Flag enum with non-zero default value."""

    @app.default
    def main(perms: Permission = Permission.READ | Permission.WRITE):
        pass

    assert_parse_args(main, "")


def test_flag_with_other_parameters(app, assert_parse_args):
    """Test Flag enum alongside other parameters."""

    @app.default
    def main(name: str, perms: Permission = Permission.READ, verbose: bool = False):
        pass

    # Test with positional and flag parameters
    assert_parse_args(main, "test.txt --perms.read --perms.write", "test.txt", Permission.READ | Permission.WRITE)

    # Test with all parameter types
    assert_parse_args(main, "test.txt --perms.execute --verbose", "test.txt", Permission.EXECUTE, True)


def test_flag_star_name_with_other_parameters(app, assert_parse_args):
    """Test Flag enum with star name alongside other parameters."""

    @app.default
    def main(
        name: str,
        perms: Annotated[Permission, Parameter(name="*")] = Permission.READ,
        verbose: bool = False,
    ):
        pass

    # Test star name expansion with other parameters
    assert_parse_args(main, "test.txt --read --write --verbose", "test.txt", Permission.READ | Permission.WRITE, True)


def test_flag_no_flags_provided(app):
    """Test behavior when no flags are provided but parameter is required."""

    @app.default
    def main(perms: Permission):  # No default value
        pass

    with pytest.raises(MissingArgumentError):
        app([], exit_on_error=False)


def test_flag_help_unnamed_default(app, console):
    empty = Permission(0)

    @app.default
    def main(perms: Annotated[Permission, Parameter(accepts_keys=False)] = empty):
        pass

    with console.capture() as capture:
        app.help_print([], console=console)

    assert str(empty) in capture.get()


def test_flag_help_unnamed_default_in_collection(app, console):
    default_perms = (Permission(0), Permission.READ)

    @app.default
    def main(perms: tuple[Permission, ...] = default_perms):
        pass

    with console.capture() as capture:
        app.help_print([], console=console)

    assert f"({Permission(0)}, read)" in capture.get()


def test_flag_help_shows_member_docstrings(app, console):
    """Test that Flag enum member docstrings appear in help output."""

    @app.default
    def main(perms: Permission = Permission.READ):
        """Manage file permissions."""
        pass

    with console.capture() as capture:
        app.help_print([], console=console)

    actual = capture.get()

    expected = dedent(
        """\
        Usage: test_enum_flag [OPTIONS]

        Manage file permissions.

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ --perms.read          Enable read permissions. [default: False]    │
        │   --perms.no-read                                                  │
        │ --perms.write         Enable write permissions. [default: False]   │
        │   --perms.no-write                                                 │
        │ --perms.execute       Enable execute permissions. [default: False] │
        │   --perms.no-execute                                               │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert expected == actual


def test_flag_help_star_name_shows_member_docstrings(app, console):
    """Test that Flag enum member docstrings appear with star name expansion."""

    @app.default
    def main(perms: Annotated[Permission, Parameter(name="*")] = Permission.READ):
        """Manage file permissions."""
        pass

    with console.capture() as capture:
        app.help_print([], console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_enum_flag [OPTIONS]

        Manage file permissions.

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ --read --no-read        Enable read permissions. [default: False]  │
        │ --write --no-write      Enable write permissions. [default: False] │
        │ --execute --no-execute  Enable execute permissions. [default:      │
        │                         False]                                     │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert expected == actual


def test_flag_in_dataclass(app, assert_parse_args):
    """Test Flag enum field in a dataclass."""

    @app.default
    def main(user: User):
        pass

    # Test with name only (should use default perms)
    assert_parse_args(main, "Alice", User("Alice", Permission.READ))

    # Test with name and flag permissions
    assert_parse_args(
        main, "Bob --user.perms.write --user.perms.execute", User("Bob", Permission.WRITE | Permission.EXECUTE)
    )


def test_flag_in_dataclass_positionally(app, assert_parse_args):
    """Test Flag enum field positionally in a dataclass."""

    @app.default
    def main(user: User):
        pass

    assert_parse_args(main, "Bob write execute", User("Bob", Permission.WRITE | Permission.EXECUTE))


def test_flag_in_dataclass_help(app, console):
    """Test help output for dataclass with Flag enum field."""

    @app.default
    def main(user: User):
        """Create a user with permissions."""
        pass

    with console.capture() as capture:
        app.help_print([], console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_enum_flag [OPTIONS] USER.NAME

        Create a user with permissions.

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  USER.NAME --user.name      [required]                           │
        │    --user.perms.read          Enable read permissions. [default:   │
        │      --user.perms.no-read     False]                               │
        │    --user.perms.write         Enable write permissions. [default:  │
        │      --user.perms.no-write    False]                               │
        │    --user.perms.execute       Enable execute permissions.          │
        │      --user.perms.no-execute  [default: False]                     │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert expected == actual


def test_flag_in_dataclass_help_no_negative(app, console):
    """Test help output for dataclass with Flag enum field."""

    @app.default
    def main(user: Annotated[User, Parameter(negative="")]):
        """Create a user with permissions."""
        pass

    with console.capture() as capture:
        app.help_print([], console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_enum_flag [OPTIONS] USER.NAME

        Create a user with permissions.

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  USER.NAME --user.name  [required]                               │
        │    --user.perms.read      Enable read permissions. [default:       │
        │                           False]                                   │
        │    --user.perms.write     Enable write permissions. [default:      │
        │                           False]                                   │
        │    --user.perms.execute   Enable execute permissions. [default:    │
        │                           False]                                   │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert expected == actual


def test_flag_in_dataclass_help_no_keywords(app, assert_parse_args, console):
    """Test help output for dataclass with Flag enum field."""

    @dataclass
    class User:
        name: str
        perms: Annotated[Permission, Parameter(accepts_keys=False)] = Permission.READ

    @app.default
    def main(user: Annotated[User, Parameter(negative="")]):
        """Create a user with permissions."""
        pass

    with console.capture() as capture:
        app.help_print([], console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_enum_flag USER.NAME [ARGS]

        Create a user with permissions.

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  USER.NAME --user.name    [required]                             │
        │    USER.PERMS --user.perms  [choices: read, write, execute]        │
        │                             [default: read]                        │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert expected == actual

    assert_parse_args(main, "Bob read write", User("Bob", perms=Permission.READ | Permission.WRITE))


@pytest.mark.parametrize("hint", [Permission | User, User | Permission])
@pytest.mark.parametrize(
    "cmd,expected",
    [
        ("--x.name Bob", User("Bob")),
        ("--x.name Bob --x.perms write", User("Bob", perms=Permission.WRITE)),
        ("--x.read", Permission.READ),
        ("--x.read --x.write", Permission.READ | Permission.WRITE),
    ],
)
def test_flag_union_keyword_member(app, assert_parse_args, hint, cmd, expected):
    @app.default
    def main(*, x: hint = None):  # pyright: ignore
        pass

    assert_parse_args(main, cmd, x=expected)


@pytest.mark.parametrize("cmd", ["--x.read --x.name Bob", "--x read --x.name Bob"])
def test_flag_union_keyword_member_mixed(app, cmd):
    @app.default
    def main(*, x: Permission | User | None = None):
        pass

    with pytest.raises(CoercionError, match="Cannot determine which"):
        app.parse_args(cmd, print_error=False, exit_on_error=False)


@pytest.mark.parametrize("hint,expected", [(Permission | User, Permission.READ), (User | Permission, User("read"))])
def test_flag_union_keyless_value_follows_member_order(app, assert_parse_args, hint, expected):
    @app.default
    def main(*, x: hint = None):  # pyright: ignore
        pass

    assert_parse_args(main, "--x read", x=expected)


def test_flag_only_negated_members_is_no_flags(app, assert_parse_args):
    """``--perms.no-read`` is given explicitly, so the value is empty, not missing."""

    @app.default
    def main(perms: Permission):
        pass

    assert_parse_args(main, "--perms.no-read", Permission(0))
    assert_parse_args(main, "--perms.no-read --perms.no-write", Permission(0))


def test_flag_only_negated_members_replaces_default(app, assert_parse_args):
    @app.default
    def main(perms: Permission = Permission.READ | Permission.WRITE):
        pass

    assert_parse_args(main, "--perms.no-read", Permission(0))
    # given explicitly, the members replace the default
    assert_parse_args(main, "--perms.execute", Permission.EXECUTE)


def test_flag_only_negated_members_in_dataclass(app, assert_parse_args):
    @dataclass
    class Config:
        perms: Permission

    @app.default
    def main(config: Config):
        pass

    assert_parse_args(main, "--config.perms.no-read", Config(Permission(0)))


@pytest.mark.parametrize("cmd_str", ["none", "NULL", "--perm none", "--perm=null"])
def test_optional_enum_flag_none(app, assert_parse_args, cmd_str):
    """``"none"``/``"null"`` select ``None`` on an optional flag, like other optional types."""

    @app.default
    def default(perm: Permission | None = Permission.READ):
        pass

    assert_parse_args(default, cmd_str, None)


def test_optional_enum_flag_none_member_wins(app, assert_parse_args):
    class Mode(Flag):
        NONE = auto()
        FAST = auto()

    @app.default
    def default(mode: Mode | None = None):
        pass

    assert_parse_args(default, "none", Mode.NONE)


def test_optional_enum_flag_none_without_keys(app, assert_parse_args):
    @app.default
    def default(perm: Annotated[Permission | None, Parameter(accepts_keys=False)] = Permission.READ):
        pass

    assert_parse_args(default, "none", None)


def test_optional_enum_flag_none_var_positional(app, assert_parse_args):
    @app.default
    def default(*perms: Permission | None):
        pass

    assert_parse_args(default, "none read", None, Permission.READ)


@pytest.mark.parametrize("cmd", ["--perms.a none --perms.b read", ["--perms", '{"a": null, "b": "read"}']])
def test_optional_enum_flag_none_dict_value(app, assert_parse_args, cmd):
    @app.default
    def default(perms: dict[str, Permission | None]):
        pass

    assert_parse_args(default, cmd, {"a": None, "b": Permission.READ})


def test_optional_enum_flag_zero_member_replaces_default(app, assert_parse_args):
    class Mode(Flag):
        OFF = 0
        FAST = auto()

    @app.default
    def default(mode: Mode | None = Mode.FAST):
        pass

    assert_parse_args(default, "off", Mode.OFF)


class ZeroMemberMode(Flag):
    OFF = 0
    FAST = auto()


@pytest.mark.parametrize("cmd_str", ["off", "--mode off", "--mode.off"])
def test_enum_flag_zero_member_replaces_default(app, assert_parse_args, cmd_str):
    """A member with value 0 is given explicitly, so it isn't mistaken for a missing value."""

    @app.default
    def default(mode: ZeroMemberMode = ZeroMemberMode.FAST):
        pass

    assert_parse_args(default, cmd_str, ZeroMemberMode.OFF)


def test_enum_flag_zero_member_required(app, assert_parse_args):
    @app.default
    def default(*, mode: ZeroMemberMode):
        pass

    assert_parse_args(default, "--mode off", mode=ZeroMemberMode.OFF)


@pytest.mark.parametrize("cmd", ["--config.mode off", ["--config", '{"mode": "off"}']])
def test_enum_flag_zero_member_in_dataclass(app, assert_parse_args, cmd):
    @dataclass
    class Config:
        mode: ZeroMemberMode = ZeroMemberMode.FAST

    @app.default
    def default(*, config: Config):
        pass

    assert_parse_args(default, cmd, config=Config(ZeroMemberMode.OFF))


@pytest.mark.parametrize("hint", [Permission, Permission | None])
def test_enum_flag_empty_config_list_replaces_default(hint):
    """``perm = []`` in a config selects no flags, like an empty list for any other iterable."""
    app = App(config=Dict({"perm": []}), result_action="return_value")

    @app.default
    def default(*, perm: hint = Permission.READ):  # pyright: ignore[reportInvalidTypeForm]
        return perm

    assert app([], exit_on_error=False) == Permission(0)
    assert app("--perm write", exit_on_error=False) == Permission.WRITE
    assert app("--perm.write", exit_on_error=False) == Permission.WRITE


def test_enum_flag_empty_json_list_in_dataclass(app, assert_parse_args):
    @dataclass
    class Config:
        perm: Permission = Permission.READ

    @app.default
    def default(*, config: Config):
        pass

    assert_parse_args(default, ["--config", '{"perm": []}'], config=Config(Permission(0)))


def test_enum_flag_empty_json_list_dict_value(app, assert_parse_args):
    @app.default
    def default(*, perms: dict[str, Permission]):
        pass

    assert_parse_args(default, ["--perms", '{"a": []}'], perms={"a": Permission(0)})


def test_optional_enum_flag_converter_returns_none(app, assert_parse_args):
    def converter(type_, tokens):
        return None

    @app.default
    def default(perm: Annotated[Permission | None, Parameter(converter=converter)] = Permission.READ):
        pass

    assert_parse_args(default, "write", None)


@pytest.mark.parametrize("hint", [Permission, Permission | None])
def test_enum_flag_dict_value_validator(app, hint):
    values = []

    def validator(type_, value):
        values.append(value)

    @app.default
    def default(perms: dict[str, Annotated[hint, Parameter(validator=validator)]]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    app("--perms.a read")
    assert values == [Permission.READ]


def _permission_from_letters(type_, tokens):
    letters = {"r": Permission.READ, "w": Permission.WRITE}
    # More than one token means that the whole value was passed.
    return letters[tokens[0].value] if len(tokens) == 1 else Permission.EXECUTE


@pytest.mark.parametrize("hint", [Permission, Permission | None])
def test_enum_flag_dict_value_converter(app, assert_parse_args, hint):
    """The converter gets all of the value's tokens at once, like at top level."""

    @app.default
    def default(perms: dict[str, Annotated[hint, Parameter(converter=_permission_from_letters)]]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(default, "--perms.a r --perms.b r --perms.b w", {"a": Permission.READ, "b": Permission.EXECUTE})


def test_enum_flag_list_element_converter(app, assert_parse_args):
    @app.default
    def default(perms: list[Annotated[Permission, Parameter(converter=_permission_from_letters)]]):
        pass

    assert_parse_args(default, "r w", [Permission.READ, Permission.WRITE])


@pytest.mark.parametrize("hint", [Permission, Permission | None])
def test_convert_enum_flag_str_converter(hint):
    """A plain ``convert`` converter receives each token's string; the results are combined."""

    def converter(type_, value):
        return type_[{"r": "READ", "w": "WRITE"}[value]]

    assert convert(hint, ["r"], converter=converter) == Permission.READ
    assert convert(hint, ["r", "w"], converter=converter) == Permission.READ | Permission.WRITE


@pytest.mark.parametrize("base", [Flag, Enum])
def test_optional_enum_string_converter(app, assert_parse_args, base):
    """A class's string-named converter doesn't prevent the class from being optional."""

    @Parameter(converter="parse")
    class Mode(base):
        SLOW = 1
        FAST = 2

        @classmethod
        def parse(cls, tokens):
            return {"s": cls.SLOW, "f": cls.FAST}[tokens[0].value]

    @app.default
    def default(*, mode: Mode | None, modes: list[Mode | None], by_name: dict[str, Mode | None]):
        pass

    assert_parse_args(
        default,
        "--mode f --modes slow --by-name.a fast",
        mode=Mode.FAST,
        modes=[Mode.SLOW],
        by_name={"a": Mode.FAST},
    )
