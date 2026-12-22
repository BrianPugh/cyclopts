"""Field-level ``Parameter`` metadata on ``NamedTuple`` fields must be honored.

Regression tests for https://github.com/BrianPugh/cyclopts/issues/1136
"""

from typing import Annotated, NamedTuple
from unittest.mock import Mock

import pytest

from cyclopts import Group, Parameter
from cyclopts.exceptions import ValidationError


def _positive(type_, value):
    if value <= 0:
        raise ValueError("Value must be greater than zero.")


def test_namedtuple_field_parameter_validator(app, assert_parse_args):
    validator = Mock()

    class Options(NamedTuple):
        width: Annotated[int, Parameter(validator=validator)] = 1280

    @app.default
    def foo(options: Annotated[Options, Parameter(name="*")] = Options()):  # noqa: B008
        pass

    assert_parse_args(foo, "--width 10", options=Options(10))
    validator.assert_called_once_with(int, 10)


def test_namedtuple_field_parameter_validator_rejects(app):
    class Options(NamedTuple):
        width: Annotated[int, Parameter(validator=_positive)] = 1280

    @app.default
    def foo(options: Annotated[Options, Parameter(name="*")] = Options()):  # noqa: B008
        pass

    with pytest.raises(ValidationError):
        app("--width 0", exit_on_error=False)


def test_namedtuple_field_parameter_group_and_help(app, console):
    output_group = Group("Output")

    class Options(NamedTuple):
        width: Annotated[int, Parameter(group=output_group, help="Output width in pixels.")] = 1280

    @app.default
    def foo(options: Annotated[Options, Parameter(name="*")] = Options()):  # noqa: B008
        pass

    with console.capture() as capture:
        app.help_print([], console=console)
    out = capture.get()
    assert "Output" in out
    assert "Output width in pixels." in out
