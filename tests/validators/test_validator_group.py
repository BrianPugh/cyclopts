from dataclasses import dataclass, make_dataclass
from typing import Annotated, TypedDict, Unpack

import pytest

from cyclopts import Argument, Group, Parameter, Token
from cyclopts.argument import ArgumentCollection
from cyclopts.exceptions import ValidationError
from cyclopts.validators import LimitedChoice, all_or_none


@pytest.fixture
def argument_collection_0():
    return ArgumentCollection(
        [
            Argument(parameter=Parameter(name="--foo")),
            Argument(parameter=Parameter(name="--bar")),
            Argument(parameter=Parameter(name="--baz")),
        ]
    )


@pytest.fixture
def argument_collection_1():
    return ArgumentCollection(
        [
            Argument(
                tokens=[Token(keyword="--foo", value="100", source="test")],
                parameter=Parameter(name="--foo"),
                value=100,
            ),
            Argument(parameter=Parameter(name="--bar")),
            Argument(parameter=Parameter(name="--baz")),
        ]
    )


@pytest.fixture
def argument_collection_2():
    return ArgumentCollection(
        [
            Argument(
                tokens=[Token(keyword="--foo", value="100", source="test")],
                parameter=Parameter(name="--foo"),
                value=100,
            ),
            Argument(
                tokens=[Token(keyword="--bar", value="200", source="test")],
                parameter=Parameter(name="--bar"),
                value=200,
            ),
            Argument(parameter=Parameter(name="--baz")),
        ]
    )


@pytest.fixture
def argument_collection_3():
    return ArgumentCollection(
        [
            Argument(
                tokens=[Token(keyword="--foo", value="100", source="test")],
                parameter=Parameter(name="--foo"),
                value=100,
            ),
            Argument(
                tokens=[Token(keyword="--bar", value="200", source="test")],
                parameter=Parameter(name="--bar"),
                value=200,
            ),
            Argument(
                tokens=[Token(keyword="--baz", value="300", source="test")],
                parameter=Parameter(name="--baz"),
                value=300,
            ),
        ]
    )


def test_limited_choice_default_success(argument_collection_0, argument_collection_1, argument_collection_2):
    validator = LimitedChoice()  # Mutually-exclusive functionality.
    validator(argument_collection_0)  # no tokens
    validator(argument_collection_1)  # 1 token

    validator = LimitedChoice(2)
    validator(argument_collection_2)  # 2 tokens
    with pytest.raises(ValueError):
        validator(argument_collection_0)

    validator = LimitedChoice(2, allow_none=True)
    validator(argument_collection_0)


def test_limited_choice_failure_1(argument_collection_2):
    validator = LimitedChoice()
    with pytest.raises(ValueError):
        # 2 supplied tokens, but we only allow 1
        validator(argument_collection_2)


def test_limited_choice_failure_2(argument_collection_2, argument_collection_3):
    validator = LimitedChoice(2)
    validator(argument_collection_2)
    with pytest.raises(ValueError):
        validator(argument_collection_3)


def test_limited_choice_default_min_max(
    argument_collection_0, argument_collection_1, argument_collection_2, argument_collection_3
):
    validator = LimitedChoice(1, 2)
    with pytest.raises(ValueError):
        validator(argument_collection_0)
    validator(argument_collection_1)
    validator(argument_collection_2)
    with pytest.raises(ValueError):
        validator(argument_collection_3)


def test_limited_choice_invalid_min_max():
    """Minimum value must be less than maximum value."""
    with pytest.raises(ValueError):
        LimitedChoice(2, 1)


def test_limited_choice_all_or_none(argument_collection_0, argument_collection_1, argument_collection_3):
    """All arguments in the group must be supplied."""
    all_or_none(argument_collection_0)  # none
    all_or_none(argument_collection_3)  # all

    with pytest.raises(ValueError):
        all_or_none(argument_collection_1)  # 1 out of 3


def test_bind_group_validator_limited_choice(app):
    @app.command
    def foo(
        *,
        car: Annotated[bool, Parameter(group=Group("Vehicle", validator=LimitedChoice()))] = False,
        motorcycle: Annotated[bool, Parameter(group="Vehicle")] = False,
    ):
        pass

    with pytest.raises(ValidationError) as e:
        app("foo --car --motorcycle", exit_on_error=False)

    assert str(e.value) == "Invalid values for group Vehicle. Mutually exclusive arguments: {--car, --motorcycle}"

    app("foo")
    app("foo --car")
    app("foo --motorcycle")


def test_bind_group_validator_limited_choice_name_override(app):
    @app.command
    def foo(
        *,
        car: Annotated[bool, Parameter(group=Group("Vehicle", validator=LimitedChoice()))] = False,
        motorcycle: Annotated[bool, Parameter(name="--bike", group="Vehicle")] = False,
    ):
        pass

    with pytest.raises(ValidationError) as e:
        app("foo --car --bike", exit_on_error=False)

    assert str(e.value) == "Invalid values for group Vehicle. Mutually exclusive arguments: {--car, --bike}"


def test_group_validator_complete_argument_collection(app, mocker):
    custom_validator = mocker.MagicMock()
    group = Group("Vehicle", validator=(custom_validator,))

    @app.default
    def default(
        *,
        car: Annotated[bool, Parameter(group=group)] = False,
        motorcycle: Annotated[bool, Parameter(group=group)] = False,
    ):
        pass

    app([])

    custom_validator.assert_called_once()
    argument_collection_names = [x.name for x in custom_validator.call_args_list[0][0][0]]
    assert argument_collection_names == ["--car", "--motorcycle"]


def test_limited_choice_negative_flag_error_message(app):
    """Test for Issue #631: Error message should show the actual flag the user typed.

    When a mutually exclusive validation error occurs, the error message should display
    the exact flags the user provided, not alternative names for the same parameter.

    This tests that negative flags (--neg) appear in error messages when used,
    rather than showing the positive flag name (--affirm).
    """
    group = Group(show=False, validator=LimitedChoice())

    @app.default
    def cmd(
        *,
        param: Annotated[bool, Parameter(name=("--affirm", "-a"), negative=("--neg", "-n"), group=group)] = False,
        opt: Annotated[int, Parameter(group=group)] = 0,
    ):
        pass

    # Test with negative flag
    with pytest.raises(ValidationError) as exc_info:
        app("--neg --opt 10", exit_on_error=False)

    error_message = str(exc_info.value)
    assert "--neg" in error_message
    assert "--opt" in error_message
    assert "--affirm" not in error_message

    # Test with positive flag
    with pytest.raises(ValidationError) as exc_info:
        app("--affirm --opt 10", exit_on_error=False)

    error_message = str(exc_info.value)
    assert "--affirm" in error_message
    assert "--opt" in error_message
    assert "--neg" not in error_message

    # Test with short negative flag
    with pytest.raises(ValidationError) as exc_info:
        app("-n --opt 10", exit_on_error=False)

    error_message = str(exc_info.value)
    assert "-n" in error_message
    assert "--opt" in error_message

    # Test with short positive flag
    with pytest.raises(ValidationError) as exc_info:
        app("-a --opt 10", exit_on_error=False)

    error_message = str(exc_info.value)
    assert "-a" in error_message
    assert "--opt" in error_message


@pytest.mark.parametrize(
    "validator, cmd, expected",
    [
        (
            LimitedChoice(min=1, max=1),
            "",
            "Received 0 arguments. Exactly 1 of {--car, --truck, --bike} must be specified.",
        ),
        (
            LimitedChoice(min=1, max=1),
            "--car --bike",
            "Received 2 arguments: {--car, --bike}. Exactly 1 of {--car, --truck, --bike} must be specified.",
        ),
        (
            LimitedChoice(min=2, max=2),
            "--no-car",
            "Received 1 argument: {--no-car}. Exactly 2 of {--car, --truck, --bike} must be specified.",
        ),
        (
            LimitedChoice(min=2, max=3),
            "--car",
            "Received 1 argument: {--car}. At least 2 of {--car, --truck, --bike} must be specified.",
        ),
        (
            LimitedChoice(min=1, max=2),
            "--car --truck --bike",
            "Received 3 arguments: {--car, --truck, --bike}. "
            "Between 1 and 2 of {--car, --truck, --bike} must be specified.",
        ),
        (
            LimitedChoice(min=0, max=2),
            "--car --truck --bike",
            "Received 3 arguments: {--car, --truck, --bike}. At most 2 of {--car, --truck, --bike} may be specified.",
        ),
        (
            LimitedChoice(min=2, max=2, allow_none=True),
            "--truck",
            "Received 1 argument: {--truck}. Exactly 2 (or none) of {--car, --truck, --bike} must be specified.",
        ),
    ],
)
def test_limited_choice_count_error_message(app, validator, cmd, expected):
    """The error names the requirement and the group's options (#1059)."""
    vehicle = Group("Vehicle", validator=validator)

    @app.default
    def main(
        *,
        car: Annotated[bool, Parameter(group=vehicle)] = False,
        truck: Annotated[bool, Parameter(group=vehicle)] = False,
        bike: Annotated[bool, Parameter(group=vehicle)] = False,
    ):
        pass

    with pytest.raises(ValidationError) as e:
        app(cmd, exit_on_error=False)

    assert str(e.value) == f"Invalid values for group Vehicle. {expected}"


def test_limited_choice_count_error_message_aliases(app):
    """Each option is listed with all of its positive names, and never its negatives."""
    mode = Group("Mode", validator=LimitedChoice(min=1, max=1))

    @app.default
    def main(
        *,
        formatted_list: Annotated[bool, Parameter(name=("--list", "-l"), group=mode)] = False,
        file_path: Annotated[bool, Parameter(alias="-f", group=mode)] = False,
    ):
        pass

    with pytest.raises(ValidationError) as e:
        app("-l -f", exit_on_error=False)

    assert str(e.value) == (
        "Invalid values for group Mode. Received 2 arguments: {-l, -f}. "
        "Exactly 1 of {--list/-l, --file-path/-f} must be specified."
    )


def test_limited_choice_count_error_message_nested_alias_deduplicated(app):
    """An alias shared by every parent name is listed once."""
    contact = Group("Contact", validator=LimitedChoice(min=1, max=1))

    @dataclass
    class User:
        email: Annotated[str | None, Parameter(alias="-e", group=contact)] = None
        phone: Annotated[str | None, Parameter(group=contact)] = None

    @app.default
    def main(*, user: Annotated[User | None, Parameter(name=("--user", "--u"))] = None):
        pass

    with pytest.raises(ValidationError) as e:
        app("", exit_on_error=False)

    assert str(e.value) == (
        "Invalid values for group Contact. Received 0 arguments. "
        "Exactly 1 of {--user.email/-e/--u.email, --user.phone/--u.phone} must be specified."
    )


def _auth_class(kind, group=None):
    """A class with 2 optional fields."""
    annotation = Annotated[str | None, Parameter(group=group)] if group else str | None
    if kind == "pydantic":
        pydantic = pytest.importorskip("pydantic")
        return pydantic.create_model("Auth", token=(annotation, None), password=(annotation, None))
    return make_dataclass("Auth", [("token", annotation, None), ("password", annotation, None)])


@pytest.mark.parametrize("kind", ["dataclass", "pydantic"])
@pytest.mark.parametrize(
    "validator, fields, expected",
    [
        (LimitedChoice(), "token", None),
        (LimitedChoice(), "token password", "Mutually exclusive arguments: {--token, --password}"),
        (LimitedChoice(1), "", "Received 0 arguments. Exactly 1 of {--token, --password} must be specified."),
        (LimitedChoice(1), "password", None),
        (LimitedChoice(1, 2), "", "Received 0 arguments. At least 1 of {--token, --password} must be specified."),
        (all_or_none, "", None),
        (all_or_none, "token", "Missing argument: --password"),
        (all_or_none, "token password", None),
    ],
)
def test_limited_choice_class_fields(app, kind, validator, fields, expected):
    """Fields that are assigned to the group individually are separate options."""
    group = Group("Auth", validator=validator)
    auth_class = _auth_class(kind, group)

    @app.default
    def main(*, auth: Annotated[auth_class | None, Parameter(name="*")] = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    tokens = [f"--{field}=x" for field in fields.split()]
    if expected is None:
        app(tokens, exit_on_error=False)
    else:
        with pytest.raises(ValidationError) as e:
            app(tokens, exit_on_error=False)
        assert str(e.value) == f"Invalid values for group Auth. {expected}"


@pytest.mark.parametrize("kind", ["dataclass", "pydantic"])
@pytest.mark.parametrize(
    "validator, cmd, expected",
    [
        (LimitedChoice(), "--auth", None),
        (LimitedChoice(), "--auth --guest", "Mutually exclusive arguments: {--auth, --guest}"),
        (LimitedChoice(), "--auth.token=x --guest", "Mutually exclusive arguments: {--auth.token, --guest}"),
        (
            LimitedChoice(1),
            "",
            "Received 0 arguments. Exactly 1 of {--auth, --guest} must be specified.",
        ),
        (all_or_none, "--auth --guest", None),
        (all_or_none, "--no-auth --guest", None),
        (all_or_none, "--auth=null --guest", None),
        (all_or_none, "--auth", "Missing argument: --guest"),
        (all_or_none, "--auth.token=x --guest", "Missing argument: --auth.password"),
    ],
)
def test_limited_choice_class_supplied_whole(app, kind, validator, cmd, expected):
    """A value for the whole class counts once, and stands for all of its fields."""
    group = Group("Auth", validator=validator)
    auth_class = _auth_class(kind)

    @app.default
    def main(
        *,
        auth: Annotated[auth_class | bool | None, Parameter(group=group)] = None,  # pyright: ignore[reportInvalidTypeForm]
        guest: Annotated[bool, Parameter(group=group)] = False,
    ):
        pass

    if expected is None:
        app(cmd, exit_on_error=False)
    else:
        with pytest.raises(ValidationError) as e:
            app(cmd, exit_on_error=False)
        assert str(e.value) == f"Invalid values for group Auth. {expected}"


@pytest.mark.parametrize("kind", ["dataclass", "pydantic"])
def test_limited_choice_class_fields_in_other_group(app, kind):
    """A class is a single option if none of its fields are in the group."""
    group = Group("Auth", validator=LimitedChoice())
    auth_class = _auth_class(kind, Group("Credentials"))

    @app.default
    def main(
        *,
        auth: Annotated[auth_class | None, Parameter(group=group)] = None,  # pyright: ignore[reportInvalidTypeForm]
        guest: Annotated[bool, Parameter(group=group)] = False,
    ):
        pass

    app("--auth.token=x --auth.password=y", exit_on_error=False)
    with pytest.raises(ValidationError) as e:
        app("--auth.token=x --guest", exit_on_error=False)
    assert str(e.value) == "Invalid values for group Auth. Mutually exclusive arguments: {--auth.token, --guest}"


@pytest.mark.parametrize("kind", ["dataclass", "pydantic"])
@pytest.mark.parametrize(
    "validator, cmd, expected",
    [
        (LimitedChoice(), "--token=x", None),
        (LimitedChoice(), "--token=x --password=y", None),
        (LimitedChoice(1), "--token=x --password=y", None),
        (LimitedChoice(1), "", "Received 0 arguments. Exactly 1 of {--token, --password} must be specified."),
        (all_or_none, "", None),
        (all_or_none, "--token=x", "Missing argument: --password"),
        (all_or_none, "--token=x --password=y", None),
    ],
)
def test_limited_choice_only_class_in_group(app, kind, validator, cmd, expected):
    """A class is a single option, even if nothing else is in the group; ``all_or_none`` requires its fields."""
    group = Group("Auth", validator=validator)
    auth_class = _auth_class(kind)

    @app.default
    def main(
        *,
        auth: Annotated[auth_class | None, Parameter(name="*", group=group)] = None,  # pyright: ignore[reportInvalidTypeForm]
    ):
        pass

    if expected is None:
        app(cmd, exit_on_error=False)
    else:
        with pytest.raises(ValidationError) as e:
            app(cmd, exit_on_error=False)
        assert str(e.value) == f"Invalid values for group Auth. {expected}"


@pytest.mark.parametrize("kind", ["dataclass", "pydantic"])
@pytest.mark.parametrize(
    "name, choices",
    [(None, "--auth, --guest"), ("*", "--token, --password, --guest")],
)
def test_limited_choice_class_is_one_option(app, kind, name, choices):
    """A class next to another option counts once, however many of its fields are given."""
    group = Group("Auth", validator=LimitedChoice(1))
    auth_class = _auth_class(kind)

    @app.default
    def main(
        *,
        auth: Annotated[auth_class | None, Parameter(name=name, group=group)] = None,  # pyright: ignore[reportInvalidTypeForm]
        guest: Annotated[bool, Parameter(group=group)] = False,
    ):
        pass

    prefix = "--" if name == "*" else "--auth."
    app(f"{prefix}token=x {prefix}password=y", exit_on_error=False)
    app("--guest", exit_on_error=False)

    with pytest.raises(ValidationError) as e:
        app(f"{prefix}token=x --guest", exit_on_error=False)
    assert str(e.value) == (
        f"Invalid values for group Auth. Received 2 arguments: {{{prefix}token, --guest}}. "
        f"Exactly 1 of {{{choices}}} must be specified."
    )


@pytest.mark.parametrize(
    "validator, cmd, expected",
    [
        (LimitedChoice(), "--auth.login.user=x", None),
        (LimitedChoice(), "--auth.login.user=x --auth.login.password=y", None),
        (LimitedChoice(1), "--auth", None),
        (LimitedChoice(), "--auth.login.user=x --auth.token=y", None),
        (all_or_none, "--auth", None),
        (all_or_none, "--auth.token=y", "Missing arguments: ['--auth.login.password', '--auth.login.user']"),
    ],
)
def test_limited_choice_nested_class(app, validator, cmd, expected):
    """A class counts once, including its nested classes; ``all_or_none`` requires the innermost fields."""
    group = Group("Auth", validator=validator)

    @dataclass
    class Login:
        user: str | None = None
        password: str | None = None

    @dataclass
    class Auth:
        token: str | None = None
        login: Login | None = None

    @app.default
    def main(*, auth: Annotated[Auth | bool | None, Parameter(group=group)] = None):
        pass

    if expected is None:
        app(cmd, exit_on_error=False)
    else:
        with pytest.raises(ValidationError) as e:
            app(cmd, exit_on_error=False)
        assert str(e.value) == f"Invalid values for group Auth. {expected}"


def test_limited_choice_unpacked_kwargs(app):
    """``**kwargs`` has no name of its own, so its keys are listed."""
    group = Group("Auth", validator=LimitedChoice(1))

    class Auth(TypedDict, total=False):
        token: str
        password: str

    @app.default
    def main(
        *,
        guest: Annotated[bool, Parameter(group=group)] = False,
        **kwargs: Annotated[Unpack[Auth], Parameter(group=group)],  # pyright: ignore[reportGeneralTypeIssues]
    ):
        pass

    with pytest.raises(ValidationError) as e:
        app("", exit_on_error=False)
    assert str(e.value) == (
        "Invalid values for group Auth. Received 0 arguments. "
        "Exactly 1 of {--guest, --token, --password} must be specified."
    )
