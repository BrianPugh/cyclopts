import sys
from dataclasses import InitVar, dataclass, field
from textwrap import dedent
from typing import Annotated

import pytest

import cyclopts
from cyclopts import Parameter
from cyclopts.exceptions import (
    ArgumentOrderError,
    CoercionError,
    MissingArgumentError,
    UnknownOptionError,
    UnusedCliTokensError,
)


@dataclass
class User:
    id: int
    name: str = "John Doe"
    tastes: dict[str, int] = field(default_factory=dict)


def test_bind_dataclass(app, assert_parse_args, console):
    @app.command
    def foo(some_number: int, user: User):
        pass

    external_data = {
        "id": 123,
        # "name" is purposely missing.
        "tastes": {
            "wine": 9,
            "cheese": 7,
            "cabbage": 1,
        },
    }
    assert_parse_args(
        foo,
        "foo 100 --user.id=123 --user.tastes.wine=9 --user.tastes.cheese=7 --user.tastes.cabbage=1",
        100,
        User(**external_data),
    )


def test_bind_dataclass_missing_all_arguments(app, assert_parse_args, console):
    """We expect to see the first subargument (--user.id) in the error message,
    not the root "--user".
    """

    @app.default
    def default(some_number: int, user: User):
        pass

    with console.capture() as capture, pytest.raises(MissingArgumentError):
        app("123", error_console=console, exit_on_error=False)
    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Parameter --user.id requires an argument.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_bind_dataclass_recursive(app, assert_parse_args, console, normalize_trailing_whitespace):
    @dataclass
    class Wheel:
        diameter: int
        "Diameter of wheel in inches."

    @dataclass
    class Engine:
        cylinders: int
        "Number of cylinders the engine has."

        hp: Annotated[float, Parameter(name=("horsepower", "p"))]
        "Amount of horsepower the engine can generate."

        diesel: bool = False
        "If this engine consumes diesel, instead of gasoline."

    @dataclass
    class Car:
        name: str
        "The name/model of the car."

        mileage: float
        "How many miles the car has driven."

        engine: Annotated[Engine, Parameter(name="*", group="Engine")] = field(kw_only=True)  # pyright: ignore
        "The kind of engine the car is using."

        wheel: Wheel
        "The kind of wheels the car is using."

        n_axles: int = 2
        "Number of axles the car has."

    @app.command
    def build(*, license_plate: str, car: Car):
        """Build a car.

        Parameters
        ----------
        license_plate: str
            License plate identifier to give to car.
        car: Car
            Car specifications.
        """

    assert_parse_args(
        build,
        "build --car.name=ford --car.mileage=500 --car.cylinders=4 --car.p=200 --car.wheel.diameter=18 --license-plate=ABCDEFG",
        car=Car(
            name="ford",
            mileage=500,
            engine=Engine(cylinders=4, hp=200),
            wheel=Wheel(diameter=18),
        ),
        license_plate="ABCDEFG",
    )

    with console.capture() as capture:
        app("build --help", console=console)

    actual = capture.get()

    expected = dedent(
        """\
        Usage: test_bind_dataclasses build --license-plate STR --car.name STR
        --car.mileage FLOAT --car.cylinders INT --car.horsepower FLOAT
        --car.wheel.diameter INT [OPTIONS]

        Build a car.

        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  --license-plate STR       License plate identifier to give to   │
        │                              car. [required]                       │
        │ *  --car.name STR            The name/model of the car. [required] │
        │ *  --car.mileage FLOAT       How many miles the car has driven.    │
        │                              [required]                            │
        │ *  --car.wheel.diameter INT  Diameter of wheel in inches.          │
        │                              [required]                            │
        │    --car.n-axles INT         Number of axles the car has.          │
        │                              [default: 2]                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Engine ───────────────────────────────────────────────────────────╮
        │ *  --car.cylinders INT       Number of cylinders the engine has.   │
        │                              [required]                            │
        │ *  --car.horsepower --car.p  Amount of horsepower the engine can   │
        │      FLOAT                   generate. [required]                  │
        │    --car.diesel              If this engine consumes diesel,       │
        │      --car.no-diesel         instead of gasoline. [default: False] │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert normalize_trailing_whitespace(actual) == expected


def test_bind_dataclass_recursive_missing_arg(app, assert_parse_args, console):
    """The ``engine`` parameter itself is optional, but if specified it has 2 required fields."""

    @dataclass
    class Engine:
        cylinders: int
        hp: float = 100

    @dataclass
    class Car:
        name: str
        mileage: float
        engine: Annotated[Engine, Parameter(name="*", group="Engine")] = field(default_factory=lambda: Engine(8, 500))

    @app.command
    def build(*, license_plate: str, car: Car):
        pass

    # Specifying a complete engine works.
    assert_parse_args(
        build,
        "build --car.name=ford --car.mileage=500 --car.cylinders=4 --car.hp=200 --license-plate=ABCDEFG",
        car=Car(name="ford", mileage=500, engine=Engine(cylinders=4, hp=200)),
        license_plate="ABCDEFG",
    )

    # Specifying NO engine works.
    assert_parse_args(
        build,
        "build --car.name=ford --car.mileage=500 --license-plate=ABCDEFG",
        car=Car(name="ford", mileage=500),
        license_plate="ABCDEFG",
    )

    # Partially defining an engine does NOT work.
    with console.capture() as capture, pytest.raises(MissingArgumentError):
        app.parse_args(
            "build --car.name=ford --car.mileage=500 --car.hp=200 --license-plate=ABCDEFG",
            error_console=console,
            exit_on_error=False,
        )

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Command "build" parameter --car.cylinders requires an argument.    │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


@pytest.mark.parametrize(
    "cmd",
    [
        "'Bob Smith' 30",
        "--nickname='Bob Smith' --player.years-young=30",
    ],
)
def test_bind_dataclass_double_name_override_no_hyphen(app, assert_parse_args, console, cmd):
    @dataclass
    class User:
        # Beginning with "--" will completely override the parenting parameter name.
        name: Annotated[str, Parameter(name="--nickname")]
        # Not beginning with "--" will tack it on to the parenting parameter name.
        age: Annotated[int, Parameter(name="years-young")]

    @app.default
    def main(user: Annotated[User, Parameter(name="player")]):  # but what about without --?
        print(user)

    assert_parse_args(main, cmd, user=User("Bob Smith", 30))


@pytest.mark.parametrize(
    "cmd_str",
    [
        "100 200",
        "--a 100 --bar 200",
        "--bar 200 100",
    ],
)
def test_bind_dataclass_positionally(app, assert_parse_args, cmd_str, console):
    @dataclass
    class Config:
        a: int = field()  # intentionally empty field to make sure stuff doesn't assume this field has a default.
        """Docstring for a."""

        b: Annotated[int, Parameter(name="bar")] = 2
        """This is the docstring for python parameter "b"."""

    @app.default
    def my_default_command(config: Annotated[Config, Parameter(name="*")]):
        print(f"{config=}")

    assert_parse_args(my_default_command, cmd_str, Config(a=100, b=200))

    with console.capture() as capture:
        app("build --help", console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_bind_dataclasses A [ARGS]

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  A --a      Docstring for a. [required]                          │
        │    BAR --bar  This is the docstring for python parameter "b".      │
        │               [default: 2]                                         │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert actual == expected


def test_bind_dataclass_default_factory_help(app, console):
    @dataclass
    class Config:
        a: int = field(default_factory=lambda: 5)
        """Docstring for a."""

    @app.default
    def my_default_command(config: Annotated[Config | None, Parameter(name="*")] = None):
        print(f"{config=}")

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_bind_dataclasses [ARGS]

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ A --a  Docstring for a. [default: 5]                               │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert actual == expected


def test_bind_dataclass_positionally_with_keyword_only_exception_no_default(app, assert_parse_args):
    @dataclass
    class Config:
        a: int = 1
        """Docstring for a."""

        b: Annotated[int, Parameter(name="bar")] = 2
        """This is the docstring for python parameter "b"."""

        c: int = field(kw_only=True)  # pyright: ignore

    @app.default
    def my_default_command(foo, config: Annotated[Config, Parameter(name="*")], bar):
        print(f"{config=}")

    expected = ("v1", Config(100, 200, c=300), "v2")
    assert_parse_args(my_default_command, "v1 100 200 v2 --c=300", *expected)
    assert_parse_args(my_default_command, "--c=300 v1 100 200 v2", *expected)
    with pytest.raises(MissingArgumentError):
        app.parse_args("v1 100 200 300 v2", exit_on_error=False)
    with pytest.raises(ArgumentOrderError):
        app.parse_args("v1 --a=100 200 300 v2", exit_on_error=False)
    with pytest.raises(ArgumentOrderError):
        app.parse_args("v1 --bar=v2 100 200 --c=300", exit_on_error=False)


def test_bind_dataclass_positionally_with_keyword_only_exception_with_default(app, assert_parse_args):
    @dataclass
    class Config:
        a: int = 1
        """Docstring for a."""

        b: Annotated[int, Parameter(name="bar")] = 2
        """This is the docstring for python parameter "b"."""

        c: int = field(default=5, kw_only=True)  # pyright: ignore

    @app.default
    def my_default_command(config: Annotated[Config | None, Parameter(name="*")] = None):
        print(f"{config=}")

    with pytest.raises(UnusedCliTokensError):
        app.parse_args("100 200 300", exit_on_error=False)


def test_bind_dataclass_tuple_in_var_args(app, assert_parse_args):
    @dataclass
    class Square:
        center: tuple[float, float]
        side_length: float

    @app.default
    def my_default_command(*squares: Square):
        pass

    assert_parse_args(my_default_command, "10 20 30", Square(center=(10.0, 20.0), side_length=30.0))


def test_bind_dataclass_with_alias_attribute(app, assert_parse_args):
    """https://github.com/BrianPugh/cyclopts/issues/505"""

    @Parameter(name="*", negative=False)
    @dataclass
    class DataclassParameters:
        with_alias: Annotated[
            bool,
            Parameter(
                alias="-a",
                help="Parameter that uses alias.",
            ),
        ] = False

        with_iterable: Annotated[
            bool, Parameter(["--with-iterable", "-i"], help="Parameter that uses an iterable as name.")
        ] = False

    @app.default
    def main(*, params: DataclassParameters | None = None) -> None:
        pass

    assert_parse_args(main, "-a", params=DataclassParameters(with_alias=True, with_iterable=False))
    assert_parse_args(main, "--with-alias", params=DataclassParameters(with_alias=True, with_iterable=False))


def test_bind_dataclass_star_parameter_better_error_message(app, console):
    """Test that Parameter(name="*") raises ValueError at app setup time when parameter has no default."""

    @Parameter(name="*")
    @dataclass
    class Foo:
        bar: int = 12

    def cmd(foo: Foo):
        print(foo)

    expected_message = (
        r'Parameter "foo" in function .* has all optional values, uses Parameter\(name="\*"\), but itself has no default value\. Consider either:\n'
        r'    1\) If immutable, providing a default value "foo: Foo = Foo\(\)"\n'
        r'    2\) Otherwise, declaring it optional like "foo: Foo \| None = None" and instantiating the foo object in the function body:\n'
        r"           if foo is None:\n"
        r"               foo = Foo\(\)"
    )

    with pytest.raises(ValueError, match=expected_message):
        app.default(cmd)


def test_bind_dataclass_star_parameter_error_message_annotated(app):
    """The no-default error names the class, not ``Annotated``, when ``Parameter(name="*")`` is in the hint."""

    @dataclass
    class Foo:
        bar: int = 12

    def cmd(foo: Annotated[Foo, Parameter(name="*")]):
        print(foo)

    with pytest.raises(ValueError, match=r'providing a default value "foo: Foo = Foo\(\)"'):
        app.default(cmd)


def test_bind_dataclass_with_varargs_consume_all(app, assert_parse_args):
    """Test dataclass with *args field that consumes all remaining tokens."""

    @dataclass
    class FileProcessor:
        output: str
        inputs: tuple[str, ...]

    @app.default
    def process(config: Annotated[FileProcessor, Parameter(name="*")]):
        pass

    assert_parse_args(
        process,
        "out.txt in1.txt in2.txt in3.txt",
        config=FileProcessor(output="out.txt", inputs=("in1.txt", "in2.txt", "in3.txt")),
    )


def test_dataclass_field_metadata_help(app, console):
    """Test that dataclass Field metadata={"help": "..."} is used for help text."""

    @dataclass
    class Config:
        name: str = field(default="default", metadata={"help": "Help from metadata."})

        age: Annotated[int, Parameter(help="Parameter help takes precedence.")] = field(
            default=25, metadata={"help": "This metadata help is ignored."}
        )

        count: int = field(default=10)
        """Docstring for count."""

        size: int = field(default=5, metadata={"help": "Metadata help overrides docstring."})
        """This docstring is ignored."""

    @app.default
    def main(config: Config):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    assert "Help from metadata." in actual

    assert "Parameter help takes precedence." in actual
    assert "This metadata help is ignored." not in actual

    assert "Docstring for count." in actual

    assert "Metadata help overrides docstring." in actual
    assert "This docstring is ignored." not in actual


def test_bind_dataclass_direct_parent_match_issue_647(app, assert_parse_args):
    """Test that --foo bar baz correctly converts to Foo(name="bar", age=25).

    Previously, parent arguments with children would match directly (e.g., --foo),
    consume tokens, but then fail to properly construct the object because
    children had no tokens. The fix allows parent arguments to convert their
    tokens as positional arguments to the structured type.

    See: https://github.com/BrianPugh/cyclopts/issues/647
    """

    @dataclass
    class Foo:
        name: str
        age: int

    @app.default
    def cmd(*, foo: Annotated[Foo, Parameter()] = Foo(name="default", age=0)):  # noqa: B008
        return foo

    # This should work: directly provide values after parent name (positional-style)
    assert_parse_args(cmd, "--foo bar 25", foo=Foo(name="bar", age=25))

    # This should also still work: explicit nested keys
    assert_parse_args(cmd, "--foo.name baz --foo.age 30", foo=Foo(name="baz", age=30))

    # No arguments should use the function default (tested separately)
    _, bound, _ = app.parse_args("", print_error=False, exit_on_error=False)
    assert "foo" not in bound.arguments
    result = cmd(**bound.arguments)
    assert result == Foo(name="default", age=0)


def test_bind_dataclass_kw_only_with_accepts_keys_false_issue_648(app, assert_parse_args):
    """Test that kw_only dataclass with accepts_keys=False works.

    When a dataclass is kw_only=True, it cannot accept positional arguments.
    With accepts_keys=False, Cyclopts should still pass values as keyword arguments.

    See: https://github.com/BrianPugh/cyclopts/issues/648
    """

    @dataclass(kw_only=True)
    class Foo:
        name: str

    @app.default
    def cmd(*, foo: Annotated[Foo, Parameter(accepts_keys=False)]) -> Foo:
        return foo

    assert_parse_args(cmd, "--foo Alice", foo=Foo(name="Alice"))


@pytest.mark.skipif(sys.version_info < (3, 14), reason="Requires Python 3.14+ for field(doc=...)")
def test_dataclass_field_doc_parameter_help(app, console):
    """Test that Python 3.14's dataclass field(doc=...) parameter is used for help text."""

    @dataclass
    class Config:
        name: str = field(default="default", doc="Help from doc parameter.")  # type: ignore[call-arg]

        age: Annotated[int, Parameter(help="Parameter help takes precedence.")] = field(
            default=25,
            doc="This doc is ignored.",  # type: ignore[call-arg]
        )

        count: int = field(default=10, doc="Doc parameter help.")  # type: ignore[call-arg]

        size: int = field(
            default=5,
            metadata={"help": "Metadata help takes precedence over doc."},
            doc="This doc is ignored.",  # type: ignore[call-arg]
        )

        height: int = field(default=8)
        """Docstring for height."""

        width: int = field(default=12, doc="Doc parameter overrides docstring.")  # type: ignore[call-arg]
        """This docstring is ignored."""

    @app.default
    def main(config: Config):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    assert "Help from doc parameter." in actual

    assert "Parameter help takes precedence." in actual
    assert "This doc is ignored." not in actual

    assert "Doc parameter help." in actual

    assert "Metadata help takes precedence" in actual

    assert "Docstring for height." in actual

    assert "Doc parameter overrides docstring." in actual
    assert "This docstring is ignored." not in actual


def test_dataclass_inheritance_simple(app, console):
    """Test that docstrings from base dataclass are inherited by derived class.

    Regression test for: https://github.com/BrianPugh/cyclopts/issues/691
    """

    @dataclass
    class BaseClass:
        """Base class."""

        some_arg: int = 42
        """BaseClass.some_arg docstring."""

    @dataclass
    class DerivedClass(BaseClass):
        """Derived class."""

        some_other_arg: str = "some_other_arg default value"
        """DerivedClass.some_other_arg docstring."""

    @app.default
    def main(params: DerivedClass):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    # Check that both base and derived docstrings are present
    assert "BaseClass.some_arg docstring." in actual
    assert "DerivedClass.some_other_arg docstring." in actual


def test_dataclass_inheritance_multi_level(app, console):
    """Test that docstrings propagate through multiple inheritance levels."""

    @dataclass
    class GrandparentClass:
        """Grandparent class."""

        grandparent_field: int = 1
        """Grandparent field doc."""

    @dataclass
    class ParentClass(GrandparentClass):
        """Parent class."""

        parent_field: int = 2
        """Parent field doc."""

    @dataclass
    class ChildClass(ParentClass):
        """Child class."""

        child_field: int = 3
        """Child field doc."""

    @app.default
    def main(params: ChildClass):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    # Check that all three levels of docstrings are present
    assert "Grandparent field doc." in actual
    assert "Parent field doc." in actual
    assert "Child field doc." in actual


def test_dataclass_inheritance_override_docstring(app, console):
    """Test that derived class can override base class docstrings."""

    @dataclass
    class BaseClass:
        """Base class."""

        shared_field: int = 1
        """Base docstring."""

    @dataclass
    class DerivedClass(BaseClass):
        """Derived class."""

        shared_field: int = 2
        """Derived docstring overrides base."""

        new_field: str = "new"
        """New field in derived."""

    @app.default
    def main(params: DerivedClass):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    # Derived class docstring should take precedence
    assert "Derived docstring overrides base." in actual
    assert "Base docstring." not in actual
    assert "New field in derived." in actual


def test_dataclass_inheritance_with_parameter_name_star(app, console, normalize_trailing_whitespace):
    """Test inheritance with Parameter(name='*') works correctly."""

    @dataclass
    class BaseConfig:
        """Base configuration."""

        verbose: bool = False
        """Enable verbose output."""

    @dataclass
    class ExtendedConfig(BaseConfig):
        """Extended configuration."""

        debug: bool = False
        """Enable debug mode."""

    @app.default
    def main(config: Annotated[ExtendedConfig | None, Parameter(name="*")] = None):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    # Both base and derived docstrings should be present
    assert "Enable verbose output." in actual
    assert "Enable debug mode." in actual


def test_dataclass_inheritance_no_docstrings_in_derived(app, console):
    """Test that base docstrings work even if derived class has no docstrings."""

    @dataclass
    class BaseClass:
        """Base class."""

        base_field: int = 1
        """Base field documentation."""

    @dataclass
    class DerivedClass(BaseClass):
        """Derived class."""

        # No docstring for this field
        derived_field: int = 2

    @app.default
    def main(params: DerivedClass):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    # Base docstring should be present
    assert "Base field documentation." in actual


def test_bind_dataclass_with_parameter_alias_issue_696(app, assert_parse_args, console):
    """Test that user class with parameter alias generates correct arguments.

    https://github.com/BrianPugh/cyclopts/issues/696

    When using a user class as a parameter with an alias, the generated
    arguments should use the class attribute names, not the parameter alias.

    For example, parameter `source` with alias `from`, and class attribute `server`:
    - Should generate: --source.server, --from.server
    - Should NOT generate: --source.from, --from.from
    """

    @dataclass
    class Source:
        server: str
        port: int = 8080

    @app.default
    def main(source: Annotated[Source, Parameter(name="source", alias="from")]):
        return source

    # Check the help output to see what arguments are generated
    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    # Should have the correct arguments
    assert "--source.server" in actual, "Missing --source.server"
    assert "--from.server" in actual, "Missing --from.server"

    # Should NOT have the incorrect arguments (using parameter alias as attribute name)
    assert "--source.from" not in actual, "Incorrectly generated --source.from"
    assert "--from.from" not in actual, "Incorrectly generated --from.from"

    # Test with --source.server (should work)
    assert_parse_args(
        main,
        "--source.server=localhost --source.port=9000",
        source=Source(server="localhost", port=9000),
    )

    # Test with --from.server (should work)
    assert_parse_args(
        main,
        "--from.server=localhost --from.port=9000",
        source=Source(server="localhost", port=9000),
    )

    # Test mixed usage (should work)
    assert_parse_args(
        main,
        "--source.server=localhost --from.port=9000",
        source=Source(server="localhost", port=9000),
    )


def test_bind_dataclass_default_parameter_consume_multiple_propagates(assert_parse_args):
    """``default_parameter`` settings should propagate to inner dataclass fields.

    Previously ``name_transform`` propagated correctly, but ``consume_multiple`` did
    not unless the inner class field was explicitly annotated.

    https://github.com/BrianPugh/cyclopts/issues/841
    """
    app = cyclopts.App(
        result_action="return_value",
        default_parameter=Parameter(consume_multiple=True),
    )

    @dataclass
    class Inner:
        names: list[str]

    @app.command
    def cmd(office: str, /, *, inner: Inner):
        pass

    actual_command, actual_bind, _ = app.parse_args(
        "cmd my_office --inner.names name1 name2",
        print_error=False,
        exit_on_error=False,
    )
    assert actual_command == cmd
    assert actual_bind.args == ("my_office",)
    assert actual_bind.kwargs == {"inner": Inner(names=["name1", "name2"])}


def test_bind_dataclass_accepts_keys_default_factory(app, assert_parse_args):
    """Explicit ``accepts_keys=True`` on a dataclass with a ``default_factory`` field.

    The field was registered twice — once via ``_dataclass_field_infos`` (factory
    resolved) and once via ``signature_parameters(hint.__init__)`` (raw
    ``_HAS_DEFAULT_FACTORY`` sentinel) — and the mismatch raised a bare
    ``NotImplementedError``.

    https://github.com/BrianPugh/cyclopts/issues/857
    """

    @dataclass
    class Config:
        numbers: list[int] = field(default_factory=lambda: [1, 2, 3])

    @app.command
    def cmd(config: Annotated[Config | None, Parameter(accepts_keys=True)] = None):
        pass

    assert_parse_args(cmd, "cmd")
    assert_parse_args(cmd, "cmd --config.numbers=5", Config(numbers=[5]))


def test_bind_dataclass_init_false(app, assert_parse_args, console):
    """Fields with ``init=False`` must not be exposed on the CLI or invoke their factory at introspection."""
    factory_calls = 0

    def make_cache() -> list[int]:
        nonlocal factory_calls
        factory_calls += 1
        return []

    @dataclass
    class Config:
        host: str
        port: int = 8080
        url: str = field(init=False)
        tag: str = field(init=False, default="v1")
        cache: list[int] = field(init=False, default_factory=make_cache)

        def __post_init__(self):
            self.url = f"http://{self.host}:{self.port}"

    @app.default
    def main(cfg: Config):
        return cfg

    with console.capture() as capture:
        app("--help", console=console)
    help_text = capture.get()
    assert "--cfg.url" not in help_text
    assert "--cfg.tag" not in help_text
    assert "--cfg.cache" not in help_text
    assert factory_calls == 0

    expected = Config(host="localhost", port=8080)
    assert_parse_args(main, "--cfg.host localhost", cfg=expected)
    assert_parse_args(main, "localhost", cfg=expected)

    with pytest.raises(UnknownOptionError):
        app("--cfg.host localhost --cfg.url http://override", exit_on_error=False)
    with pytest.raises(UnknownOptionError):
        app("--cfg.host localhost --cfg.tag v2", exit_on_error=False)

    @dataclass
    class WithCustomNew:
        host: str
        cache: int = field(init=False, default=1)

        def __new__(cls, *args, **kwargs):
            return super().__new__(cls)

    new_app = cyclopts.App(result_action="return_value")

    @new_app.default
    def new_main(cfg: WithCustomNew):
        return cfg

    assert new_app("--cfg.host localhost", exit_on_error=False) == WithCustomNew(host="localhost")
    with pytest.raises(UnknownOptionError):
        new_app("--cfg.host localhost --cfg.cache 2", exit_on_error=False)


def test_bind_dataclass_init_false_collections_and_config(app, assert_parse_args):
    """``init=False`` fields must not count toward ``token_count`` or be required/accepted by config sources."""

    @dataclass
    class Pair:
        a: int
        b: int
        total: int = field(init=False)

        def __post_init__(self):
            self.total = self.a + self.b

    @app.command
    def items_cmd(items: list[Pair]):
        return items

    @app.command
    def pair_cmd(pair: Annotated[Pair, Parameter(accepts_keys=False)]):
        return pair

    assert_parse_args(items_cmd, "items-cmd --items 1 2 --items 3 4", items=[Pair(1, 2), Pair(3, 4)])
    assert_parse_args(items_cmd, 'items-cmd --items \'{"a": 1, "b": 2}\'', items=[Pair(1, 2)])
    assert_parse_args(pair_cmd, "pair-cmd --pair 1 2", pair=Pair(1, 2))

    def cfg_cmd(pair: Pair):
        return pair

    cfg_app = cyclopts.App(config=cyclopts.config.Dict({"pair": {"a": 1, "b": 2}}), result_action="return_value")
    cfg_app.default(cfg_cmd)
    assert cfg_app([], exit_on_error=False) == Pair(1, 2)

    bad_cfg_app = cyclopts.App(
        config=cyclopts.config.Dict({"pair": {"a": 1, "b": 2, "total": 9}}),
        result_action="return_value",
    )
    bad_cfg_app.default(cfg_cmd)
    with pytest.raises(UnknownOptionError):
        bad_cfg_app([], exit_on_error=False)


def test_bind_pydantic_dataclass_init_false(app, console):
    """Pydantic dataclasses route through ``_dataclass_field_infos`` and must also skip ``init=False`` fields."""
    pydantic = pytest.importorskip("pydantic")

    @pydantic.dataclasses.dataclass
    class Config:
        a: int
        b: int = field(init=False)

        def __post_init__(self):
            self.b = self.a * 10

    @app.default
    def main(cfg: Config):
        return cfg

    with console.capture() as capture:
        app("--help", console=console)
    assert "--cfg.b" not in capture.get()

    result = app("--cfg.a 5", exit_on_error=False)
    assert result == Config(a=5)
    assert result.b == 50

    with pytest.raises(UnknownOptionError):
        app("--cfg.a 5 --cfg.b 99", exit_on_error=False)

    @pydantic.dataclasses.dataclass
    class State:
        cache: int = field(init=False, default=7)

    state_app = cyclopts.App(result_action="return_value")

    @state_app.default
    def state_main(cfg: State):
        return cfg

    assert state_app("--cfg={}", exit_on_error=False) == State()
    with pytest.raises(CoercionError):
        state_app("--cfg='{\"cache\": 9}'", exit_on_error=False)


def test_bind_dataclass_all_init_false_empty_object(app, assert_parse_args):
    """A dataclass whose fields are all ``init=False`` remains a structured type for ``{}`` and union/config binding."""

    @dataclass
    class State:
        cache: int = field(init=False, default=7)

    @dataclass
    class DefaultedInitVarState:
        seed: InitVar[str] = "def"
        cache: int = field(init=False, default=7)

        def __post_init__(self, seed: str):
            self.seen = seed

    @dataclass
    class CustomInitOtherArg:
        cache: int = field(init=False, default=7)

        def __init__(self, x: str):
            self.x = x

        def __eq__(self, other: object) -> bool:
            return isinstance(other, CustomInitOtherArg) and self.x == other.x

    @dataclass
    class CustomInitWithDefault:
        cache: int = field(init=False, default=7)

        def __init__(self, x: str = "def"):
            self.x = x

        def __eq__(self, other: object) -> bool:
            return isinstance(other, CustomInitWithDefault) and self.x == other.x

    @app.command
    def single(cfg: State):
        return cfg

    @app.command
    def defaulted_initvar(cfg: DefaultedInitVarState):
        return cfg

    @app.command
    def custom_other_arg(cfg: CustomInitOtherArg):
        return cfg

    @app.command
    def custom_with_default(cfg: CustomInitWithDefault):
        return cfg

    @app.command
    def union_str(cfg: State | str):
        return cfg

    @app.command
    def union_dict(cfg: State | dict[str, int]):
        return cfg

    assert_parse_args(single, "single --cfg={}", cfg=State())
    initvar_res = app("defaulted-initvar --cfg={}", exit_on_error=False)
    assert initvar_res == DefaultedInitVarState()
    assert initvar_res.seen == "def"
    with pytest.raises(CoercionError):
        app("defaulted-initvar --cfg='{\"cache\": 1}'", exit_on_error=False)
    cfg_initvar = cyclopts.App(config=cyclopts.config.Dict({"cfg": {}}), result_action="return_value")
    cfg_initvar.default(defaulted_initvar)
    cfg_initvar_res = cfg_initvar([], exit_on_error=False)
    assert cfg_initvar_res == DefaultedInitVarState()
    assert cfg_initvar_res.seen == "def"
    assert_parse_args(custom_other_arg, "custom-other-arg --cfg=hello", cfg=CustomInitOtherArg("hello"))
    assert_parse_args(custom_with_default, "custom-with-default --cfg=hello", cfg=CustomInitWithDefault("hello"))
    with pytest.raises(CoercionError):
        app("single --cfg='{\"cache\": 9}'", exit_on_error=False)
    with pytest.raises(CoercionError) as exc_info:
        app("single --cfg=bogus", exit_on_error=False)
    assert exc_info.value.target_type is State

    assert_parse_args(union_str, "union-str --cfg={}", cfg=State())
    assert_parse_args(union_dict, "union-dict --cfg={}", cfg=State())
    assert_parse_args(union_dict, "union-dict --cfg.a=1", cfg={"a": 1})
    assert_parse_args(union_dict, "union-dict --cfg='{\"a\": 1}'", cfg={"a": 1})

    cfg_single = cyclopts.App(config=cyclopts.config.Dict({"cfg": {}}), result_action="return_value")
    cfg_single.default(single)
    assert cfg_single([], exit_on_error=False) == State()

    cfg_list = cyclopts.App(config=cyclopts.config.Dict({"items": [{}]}), result_action="return_value")

    @cfg_list.default
    def list_cmd(items: list[State]):
        return items

    assert cfg_list([], exit_on_error=False) == [State()]

    for target in (union_str, union_dict):
        cfg_union = cyclopts.App(config=cyclopts.config.Dict({"cfg": {}}), result_action="return_value")
        cfg_union.default(target)
        assert cfg_union([], exit_on_error=False) == State()


def test_bind_dataclass_fieldless_and_custom_init_unchanged(app, assert_parse_args):
    """Fieldless dataclasses and ``@dataclass(init=False)`` with custom ``__init__`` preserve existing behavior."""

    @dataclass
    class Empty:
        pass

    @dataclass(init=False)
    class CustomInit:
        def __init__(self, value: str):
            self.value = value

        def __eq__(self, other: object) -> bool:
            return isinstance(other, CustomInit) and self.value == other.value

    @dataclass(init=False)
    class CustomInitWithField:
        value: str = field(init=False)

        def __init__(self, value: str):
            self.value = value

        def __eq__(self, other: object) -> bool:
            return isinstance(other, CustomInitWithField) and self.value == other.value

    @dataclass
    class PlainCustomInit:
        value: str = field(init=False)

        def __init__(self, value: str):
            self.value = value

        def __eq__(self, other: object) -> bool:
            return isinstance(other, PlainCustomInit) and self.value == other.value

    class InheritedCustomInit(PlainCustomInit):
        pass

    @dataclass(init=False)
    class InheritedInitFalseCustom(PlainCustomInit):
        pass

    @dataclass
    class CustomInitKwargs:
        value: str = field(init=False)

        def __init__(self, **kwargs: str):
            self.value = kwargs["value"]

        def __eq__(self, other: object) -> bool:
            return isinstance(other, CustomInitKwargs) and self.value == other.value

    @app.command
    def empty_list(cfg: Empty | list[int]):
        return cfg

    @app.command
    def custom_cmd(cfg: CustomInit):
        return cfg

    @app.command
    def custom_field_cmd(cfg: CustomInitWithField):
        return cfg

    @app.command
    def plain_custom_cmd(cfg: PlainCustomInit):
        return cfg

    @app.command
    def inherited_custom_cmd(cfg: InheritedCustomInit):
        return cfg

    @app.command
    def inherited_init_false_cmd(cfg: InheritedInitFalseCustom):
        return cfg

    @app.command
    def custom_kwargs_cmd(cfg: CustomInitKwargs):
        return cfg

    assert_parse_args(empty_list, "empty-list --cfg=[1,2]", cfg=[1, 2])
    assert_parse_args(custom_cmd, "custom-cmd --cfg=abc", cfg=CustomInit("abc"))
    for cmd_fn, cmd_name, cls in (
        (custom_field_cmd, "custom-field-cmd", CustomInitWithField),
        (plain_custom_cmd, "plain-custom-cmd", PlainCustomInit),
        (inherited_custom_cmd, "inherited-custom-cmd", InheritedCustomInit),
        (inherited_init_false_cmd, "inherited-init-false-cmd", InheritedInitFalseCustom),
        (custom_kwargs_cmd, "custom-kwargs-cmd", CustomInitKwargs),
    ):
        assert_parse_args(cmd_fn, f"{cmd_name} --cfg=abc", cfg=cls(value="abc"))
        assert_parse_args(cmd_fn, f'{cmd_name} --cfg=\'{{"value": "abc"}}\'', cfg=cls(value="abc"))
        assert_parse_args(cmd_fn, f"{cmd_name} --cfg.value=abc", cfg=cls(value="abc"))

    cfg_app = cyclopts.App(config=cyclopts.config.Dict({"cfg": [1, 2]}), result_action="return_value")

    @cfg_app.default
    def empty_int(cfg: Empty | int):
        return cfg

    with pytest.raises(CoercionError):
        cfg_app([], exit_on_error=False)
