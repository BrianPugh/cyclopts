import json
import sys
from collections.abc import MutableSequence, MutableSet
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import datetime
from textwrap import dedent
from typing import Annotated, Any, Literal, NamedTuple

import pydantic
import pytest
from pydantic import (
    AfterValidator,
    AliasChoices,
    AnyUrl,
    BaseModel,
    ByteSize,
    ConfigDict,
    Field,
    HttpUrl,
    PositiveInt,
    SecretBytes,
    SecretStr,
    model_validator,
    validate_call,
)
from pydantic import ValidationError as PydanticValidationError
from pydantic.alias_generators import to_camel
from pydantic_core import core_schema

from cyclopts import CoercionError, MissingArgumentError, Parameter, UnknownOptionError, ValidationError, convert
from cyclopts.config import Dict
from cyclopts.utils import parse_version


# Modified from https://docs.pydantic.dev/latest/#pydantic-examples
class Outfit(BaseModel):
    body: str
    head: str
    has_socks: bool


class User(BaseModel):
    id: PositiveInt
    name: str = Field(default="John Doe")
    signup_ts: datetime | None
    tastes: dict[str, PositiveInt]
    outfit: Outfit | None = None


def test_pydantic_error_msg(app, console):
    @app.command
    @validate_call
    def foo(value: PositiveInt):
        print(value)

    assert app["foo"].default_command == foo

    # foo(1)
    with pytest.raises(PydanticValidationError):
        foo(-1)

    with console.capture() as capture, pytest.raises(ValidationError):
        app(["foo", "-1"], error_console=console, exit_on_error=False, print_error=True)

    actual = capture.get()

    expected_prefix = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Invalid value "-1" for VALUE. 1 validation error for               │
        │ constrained-int                                                    │
        │   Input should be greater than 0 [type=greater_than,               │
        │ input_value=-1, input_type=int]                                    │
        │     For further information visit                                  │
        """
    )

    assert actual.startswith(expected_prefix)


def test_pydantic_validator_called_once(app):
    class M(BaseModel):
        x: list = Field(default_factory=list)

        @model_validator(mode="after")
        def fill(self):
            self.x.append("validator called")
            return self

    @app.default
    def default(
        m: Annotated[M, Field(default_factory=M)],
    ):
        assert m.x == ["foo", "validator called"]

    app(["foo"])


def test_pydantic_error_from_function_body(app):
    @app.command
    def foo(value: int):
        # id=-1 is not a valid PositiveError
        User(id=-1, signup_ts=None, tastes={})

    with pytest.raises(PydanticValidationError):
        app(["foo", "-1"])


def test_bind_pydantic_basemodel(app, assert_parse_args):
    @app.command
    def foo(user: User):
        pass

    external_data = {
        "id": 123,
        "signup_ts": "2019-06-01 12:22",
        "tastes": {
            "wine": 9,
            b"cheese": 7,
            "cabbage": "1",
        },
        "outfit": {
            "body": "t-shirt",
            "head": "baseball-cap",
            "has_socks": True,
        },
    }

    assert_parse_args(
        foo,
        'foo --user.id=123 --user.signup-ts="2019-06-01 12:22" --user.tastes.wine=9 --user.tastes.cheese=7 --user.tastes.cabbage=1 --user.outfit.body=t-shirt --user.outfit.head=baseball-cap --user.outfit.has-socks',
        User(**external_data),
    )


def test_bind_pydantic_basemodel_from_json(app, assert_parse_args, monkeypatch):
    @app.command
    def foo(user: Annotated[User, Parameter(env_var="USER")]):
        pass

    external_data = {
        "id": 123,
        "signup_ts": "2019-06-01 12:22",
        "tastes": {
            "wine": 9,
            "cheese": 7,
            "cabbage": "1",
        },
        "outfit": {
            "body": "t-shirt",
            "head": "baseball-cap",
            "has_socks": True,
        },
    }

    monkeypatch.setenv("USER", json.dumps(external_data))

    assert_parse_args(
        foo,
        'foo --user.id=123 --user.signup-ts="2019-06-01 12:22" --user.tastes.wine=9 --user.tastes.cheese=7 --user.tastes.cabbage=1 --user.outfit.body=t-shirt --user.outfit.head=baseball-cap --user.outfit.has-socks',
        User(**external_data),
    )


def test_bind_pydantic_basemodel_help(app, console):
    @app.default
    def foo(user: User):
        pass

    with console.capture() as capture:
        app("--help", console=console)
    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_pydantic --user.tastes [OPTIONS] USER.ID USER.SIGNUP-TS\x20
        [ARGS]

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  USER.ID --user.id        [required]                             │
        │    USER.NAME --user.name    [default: John Doe]                    │
        │ *  USER.SIGNUP-TS           [required]                             │
        │      --user.signup-ts                                              │
        │ *  --user.tastes            [required]                             │
        │    --user.outfit.body STR                                          │
        │    --user.outfit.head STR                                          │
        │    --user.outfit.has-socks                                         │
        │      --user.outfit                                                 │
        │      .no-has-socks                                                 │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert actual == expected


def test_bind_pydantic_basemodel_missing_arg(app, console):
    """Partially defining an Outfit should raise a MissingArgumentError."""

    @app.command
    def foo(user: User):
        pass

    with console.capture() as capture, pytest.raises(MissingArgumentError):
        app.parse_args(
            'foo --user.id=123 --user.signup-ts="2019-06-01 12:22" --user.tastes.wine=9 --user.tastes.cheese=7 --user.tastes.cabbage=1 --user.outfit.body=t-shirt',
            error_console=console,
            exit_on_error=False,
        )

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Command "foo" parameter --user.outfit.head requires an argument.   │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_pydantic_alias_1(app, console, assert_parse_args):
    class User(BaseModel):
        model_config = ConfigDict(
            # A callable that takes a field name and returns an alias for it.
            alias_generator=to_camel,
            # Whether an aliased field may be populated by its name as given by the model attribute, as well as the alias.
            # e.g. for this model, both "user_name=" and "userName=" should work.
            populate_by_name=True,
            # Whether to build models and look up discriminators of tagged unions using python object attributes.
            from_attributes=True,
        )

        user_name: str
        "Name of user."

        age_in_years: int
        "Age of user in years."

    @app.command
    def foo(user: User):
        pass

    with console.capture() as capture:
        app("foo --help", console=console)

    actual = capture.get()

    expected = dedent(
        """\
        Usage: test_pydantic foo USER.USER-NAME USER.AGE-IN-YEARS

        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  USER.USER-NAME         Name of user. [required]                 │
        │      --user.user-name                                              │
        │      --user.username                                               │
        │ *  USER.AGE-IN-YEARS      Age of user in years. [required]         │
        │      --user.age-in-years                                           │
        │      --user.ageinyears                                             │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected

    # Test both the new canonical form and legacy form work
    assert_parse_args(
        foo,
        "foo --user.user-name='Bob Smith' --user.age-in-years=100",
        user=User(user_name="Bob Smith", age_in_years=100),
    )

    assert_parse_args(
        foo,
        "foo --user.username='Alice Jones' --user.ageinyears=50",
        user=User(user_name="Alice Jones", age_in_years=50),
    )


def test_pydantic_validate_by_name(app, assert_parse_args):
    """Field-name CLI options are registered when ``validate_by_name`` is set.

    https://github.com/BrianPugh/cyclopts/issues/908

    pydantic 2.11 split ``validate_by_name`` out of ``populate_by_name``. A model
    that configures ``validate_by_name=True`` accepts its field names during
    validation, so cyclopts must register the field-name CLI option even though
    ``populate_by_name`` is unset.
    """

    class Model(BaseModel):
        model_config = ConfigDict(validate_by_name=True)

        full_name: str = Field(alias="userName")

    @app.default
    def main(model: Model):
        pass

    # The field name (the thing ``validate_by_name=True`` opts into).
    assert_parse_args(main, "--model.full_name Alice", model=Model(userName="Alice"))

    # The alias continues to work.
    assert_parse_args(main, "--model.user-name Alice", model=Model(userName="Alice"))


def test_pydantic_validate_by_alias_false(app, assert_parse_args):
    """When ``validate_by_alias=False``, the alias is not registered as a CLI option.

    https://github.com/BrianPugh/cyclopts/issues/908

    ``validate_by_alias=False`` tells pydantic to reject the alias during validation
    (it implies ``validate_by_name=True``), so only the field-name CLI option should
    be registered; the alias form must not silently parse into a value the model then
    rejects.
    """

    class Model(BaseModel):
        model_config = ConfigDict(validate_by_alias=False)

        full_name: str = Field(alias="userName")

    @app.default
    def main(model: Model):
        pass

    # The field name is accepted.
    assert_parse_args(main, "--model.full_name Alice", model=Model.model_validate({"full_name": "Alice"}))

    # The alias is not registered, since the model would reject it during validation.
    with pytest.raises(UnknownOptionError):
        app.parse_args("--model.user-name Alice", exit_on_error=False)


@pytest.mark.parametrize(
    "config",
    [
        {"validate_by_alias": False},
        {"populate_by_name": True, "validate_by_alias": False},
        {"populate_by_name": False, "validate_by_alias": False},
        {"populate_by_name": True, "validate_by_name": False},
        {"populate_by_name": True, "validate_by_name": False, "validate_by_alias": True},
    ],
)
def test_pydantic_alias_config_registers_accepted_names(config):
    """CLI names match exactly what the model accepts, under pydantic's config precedence.

    https://github.com/BrianPugh/cyclopts/issues/1009

    pydantic 2.14+ no longer writes the normalized ``validate_by_*`` values back into
    ``model_config``, so cyclopts has to apply the same precedence itself (an explicit
    ``validate_by_name`` beats ``populate_by_name``, which forces ``validate_by_alias``).
    """
    from cyclopts.field_info import get_field_infos

    class Model(BaseModel):
        model_config = ConfigDict(**config)

        full_name: str = Field(alias="userName")

    accepted = set()
    for key in ("full_name", "userName"):
        try:
            Model.model_validate({key: "x"})
        except PydanticValidationError:
            continue
        accepted.add(key)

    names = get_field_infos(Model)["full_name"].names
    assert accepted == {name for name in names if name in ("full_name", "userName")}


@pytest.mark.parametrize(
    "env_var",
    [
        '{"storage_class": "longhorn"}',
        '{"storageclass": "longhorn"}',  # Legacy form of camelCase alias
        # check for incorrectly parsing "null" as a string
        '{"storage_class": "longhorn", "limit": null}',
        # Test the actual Pydantic camelCase alias
        '{"storageClass": "longhorn"}',
    ],
)
def test_pydantic_alias_env_var_json(app, assert_parse_args, monkeypatch, env_var):
    """
    https://github.com/BrianPugh/cyclopts/issues/332
    """
    monkeypatch.setenv("SPEC", env_var)

    class BaseK8sModel(BaseModel):
        model_config = ConfigDict(
            alias_generator=to_camel,
            populate_by_name=True,
            from_attributes=True,
        )

    class Spec(BaseK8sModel):
        storage_class: str
        limit: int | None = None

    @app.default
    def run(spec: Annotated[Spec, Parameter(env_var="SPEC")]) -> None:
        pass

    assert_parse_args(run, "", Spec(storage_class="longhorn"))


def test_parameter_decorator_pydantic_nested_1(app, console):
    """
    https://github.com/BrianPugh/cyclopts/issues/320

    See Also
    --------
        test_parameter_decorator_dataclass_nested_1
    """

    class S3Path(BaseModel):
        bucket: Annotated[str, Parameter()]
        key: str

    @Parameter(name="*")  # Flatten namespace.
    class S3CliParams(BaseModel):
        path: Annotated[S3Path, Parameter(name="*")]
        region: Annotated[str, Parameter(name="area")]

    @app.command
    def action(*, s3_path: S3CliParams):
        pass

    with console.capture() as capture:
        app("action --help", console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_pydantic action --bucket STR --key STR --area STR

        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  --bucket STR  [required]                                        │
        │ *  --key STR     [required]                                        │
        │ *  --area STR    [required]                                        │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert actual == expected


def test_pydantic_field_description(app, console):
    """Test that pydantic Field.description is used for help text."""

    class UserModel(BaseModel):
        # Simple case - Field.description should be used
        name: str = Field(description="User name.")

        # Parameter(help=...) takes precedence over Field
        name_with_param: Annotated[
            str,
            Parameter(help="User name with Parameter help."),
        ] = "Jane Doe"

        # Field description in Annotated should be used
        name_with_field_in_annotated: Annotated[
            str,
            Field(description="Description from Field in Annotated."),
        ] = "John Doe"

        # Another simple case
        age: int = Field(description="User age in years.")

    @app.default
    def main(user: UserModel):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()
    # Debugging output removed to avoid cluttering test outputs
    # If needed, use: logging.debug(f"Actual help content: {actual}")

    # Verify that Field.description is used for help text
    assert "User name." in actual

    # Verify that Parameter(help=...) takes precedence
    assert "User name with Parameter help." in actual

    # Verify that Field.description is used from Annotated as well
    assert "Description from Field in Annotated." in actual

    # Verify the other description is present
    assert "User age in years." in actual


def test_pydantic_annotated_field_discriminator(app, assert_parse_args, console):
    """From https://github.com/BrianPugh/cyclopts/issues/377"""

    class DatasetImage(pydantic.BaseModel):
        type: Literal["image"] = "image"
        path: str
        resolution: tuple[int, int]

    class DatasetVideo(pydantic.BaseModel):
        type: Literal["video"] = "video"
        path: str
        resolution: tuple[int, int]
        fps: int

    Dataset = Annotated[DatasetImage | DatasetVideo, pydantic.Field(discriminator="type")]

    @dataclass
    class Config:
        dataset: Dataset  # pyright: ignore[reportInvalidTypeForm]

    @app.default
    def main(
        config: Annotated[Config | None, Parameter(name="*")] = None,
    ):
        pass

    assert_parse_args(
        main,
        "--dataset.type=image --dataset.path foo.png --dataset.resolution 640 480",
        Config(DatasetImage(path="foo.png", resolution=(640, 480))),
    )
    assert_parse_args(
        main,
        "--dataset.type=video --dataset.path foo.mp4 --dataset.resolution 640 480 --dataset.fps 30",
        Config(DatasetVideo(path="foo.mp4", resolution=(640, 480), fps=30)),
    )

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_pydantic [ARGS]

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ DATASET.TYPE               [choices: image, video]                 │
        │   --dataset.type                                                   │
        │ DATASET.PATH                                                       │
        │   --dataset.path                                                   │
        │ DATASET.RESOLUTION                                                 │
        │   --dataset.resolution                                             │
        │ DATASET.FPS --dataset.fps                                          │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert actual == expected


def test_pydantic_annotated_field_discriminator_basemodel_container(app, assert_parse_args):
    """Regression test for https://github.com/BrianPugh/cyclopts/issues/726

    Discriminated unions should work when the container is also a pydantic.BaseModel.
    """

    class DatasetImage(pydantic.BaseModel):
        type: Literal["image"] = "image"
        path: str

    class DatasetVideo(pydantic.BaseModel):
        type: Literal["video"] = "video"
        path: str
        fps: int

    class Config(pydantic.BaseModel):
        dataset: Annotated[DatasetImage | DatasetVideo, pydantic.Field(discriminator="type")]

    @app.default
    def main(
        config: Annotated[Config | None, Parameter(name="*")] = None,
    ):
        pass

    assert_parse_args(
        main,
        "--dataset.type=image --dataset.path foo.png",
        Config(dataset=DatasetImage(path="foo.png")),
    )
    assert_parse_args(
        main,
        "--dataset.type=video --dataset.path foo.mp4 --dataset.fps 30",
        Config(dataset=DatasetVideo(path="foo.mp4", fps=30)),
    )


def test_pydantic_annotated_field_discriminator_list(app, assert_parse_args):
    """Regression test for https://github.com/BrianPugh/cyclopts/issues/785

    list[DiscriminatedUnion] fields in a BaseModel should not crash with
    ``ValueError: Cannot Union types that consume different numbers of tokens``.
    """

    class Cat(pydantic.BaseModel):
        dead_birds: int
        dead_rats: int
        type: Literal["cat"] = "cat"

    class Dog(pydantic.BaseModel):
        type: Literal["dog"] = "dog"

    Animal = Annotated[Cat | Dog, pydantic.Field(discriminator="type")]

    class Home(pydantic.BaseModel):
        animals: list[Animal]  # pyright: ignore[reportInvalidTypeForm]

    @app.default
    def main(
        home: Annotated[Home | None, Parameter(name="*")] = None,
    ):
        pass

    # Single dog
    assert_parse_args(
        main,
        """--animals '{"type": "dog"}'""",
        Home(animals=[Dog()]),
    )

    # Single cat
    assert_parse_args(
        main,
        """--animals '{"type": "cat", "dead_birds": 1, "dead_rats": 2}'""",
        Home(animals=[Cat(dead_birds=1, dead_rats=2)]),
    )

    # Multiple animals
    assert_parse_args(
        main,
        """--animals '{"type": "dog"}' --animals '{"type": "cat", "dead_birds": 3, "dead_rats": 4}'""",
        Home(animals=[Dog(), Cat(dead_birds=3, dead_rats=4)]),
    )


def test_pydantic_roundtrip_json_with_aliases(app, assert_parse_args, monkeypatch):
    """
    Test that Pydantic's own JSON serialization (which uses aliases by default)
    can be round-tripped through cyclopts environment variable loading.

    This ensures that if a user saves a Pydantic model to JSON and then loads it
    back through cyclopts, it works correctly.
    """
    import json

    class BaseK8sModel(BaseModel):
        model_config = ConfigDict(
            alias_generator=to_camel,
            populate_by_name=True,
            from_attributes=True,
        )

    class DatabaseConfig(BaseK8sModel):
        host: str = "localhost"
        port: int = 5432
        connection_timeout: int = 30
        max_pool_size: int = 10

    class Spec(BaseK8sModel):
        storage_class: str
        enable_caching: bool = True
        database_config: DatabaseConfig | None = None
        api_key: str | None = None

    # Create a Pydantic model instance with data
    original_spec = Spec(
        storage_class="fast-ssd",
        enable_caching=False,
        database_config=DatabaseConfig(host="db.example.com", port=3306, connection_timeout=60, max_pool_size=50),
        api_key="secret123",
    )

    # Serialize to JSON using Pydantic's model_dump_json with by_alias=True
    # This will use the camelCase aliases
    json_str = original_spec.model_dump_json(by_alias=True)

    # Verify the JSON has the expected camelCase structure
    json_data = json.loads(json_str)
    expected_json = {
        "storageClass": "fast-ssd",
        "enableCaching": False,
        "databaseConfig": {"host": "db.example.com", "port": 3306, "connectionTimeout": 60, "maxPoolSize": 50},
        "apiKey": "secret123",
    }
    assert json_data == expected_json

    # Now set this as environment variable and parse with cyclopts
    monkeypatch.setenv("SPEC", json_str)

    @app.default
    def run(spec: Annotated[Spec, Parameter(env_var="SPEC")]) -> None:
        pass

    # Should parse back to the exact same object
    assert_parse_args(run, "", original_spec)


@pytest.mark.parametrize(
    "dataclass_decorator",
    [
        dataclass,
        pydantic.dataclasses.dataclass,
    ],
)
def test_pydantic_annotated_field_discriminator_dataclass(app, assert_parse_args, dataclass_decorator):
    """Pydantic discriminator should work, even if the union'd types are not pydantic.BaseModel."""

    @dataclass_decorator
    class DatasetImage:
        type: Literal["image"]
        path: str
        resolution: tuple[int, int]

    @dataclass_decorator
    class DatasetVideo:
        type: Literal["video"]
        path: str
        resolution: tuple[int, int]
        fps: int

    Dataset = Annotated[DatasetImage | DatasetVideo, pydantic.Field(discriminator="type")]

    @dataclass_decorator
    class Config:
        dataset: Dataset  # pyright: ignore[reportInvalidTypeForm]

    @app.default
    def main(
        config: Annotated[Config | None, Parameter(name="*")] = None,
    ):
        pass

    assert_parse_args(
        main,
        "--dataset.type=image --dataset.path foo.png --dataset.resolution 640 480",
        Config(DatasetImage(type="image", path="foo.png", resolution=(640, 480))),  # pyright: ignore
    )
    assert_parse_args(
        main,
        "--dataset.type=video --dataset.path foo.mp4 --dataset.resolution 640 480 --dataset.fps 30",
        Config(DatasetVideo(type="video", path="foo.mp4", resolution=(640, 480), fps=30)),  # pyright: ignore
    )


def test_pydantic_annotated_field_discriminator_missing_argument(app):
    """Regression test for https://github.com/BrianPugh/cyclopts/issues/725

    Missing required field in a discriminated union should raise MissingArgumentError,
    not an IndexError.
    """

    @dataclass
    class Cat:
        rainbow: bool
        type: Literal["cat"]

    @dataclass
    class Dog:
        type: Literal["dog"]

    @dataclass
    class AnimalParameter:
        animal: Annotated[Cat | Dog, pydantic.Field(discriminator="type")]

    @app.default
    def main(animal_parameter: Annotated[AnimalParameter, Parameter(name="*")]):
        pass

    with pytest.raises(MissingArgumentError) as exc_info:
        app(["--animal.type", "cat"], exit_on_error=False)

    assert exc_info.value.argument is not None
    assert exc_info.value.argument.parameter.name == ("--animal.rainbow",)


def test_pydantic_discriminated_union_in_list_sibling_field(app):
    """Regression test for follow-up to issue #785 surfaced during PR #789 review.

    When a pydantic BaseModel contains both a ``list[DiscriminatedUnion]`` field
    and a sibling field that's provided on the CLI, a missing nested field inside
    the list element's JSON must raise a ValidationError naming the nested path,
    not a bogus MissingArgumentError on the populated sibling.
    """

    class AnimalBase(pydantic.BaseModel):
        name: str

    class Cat(AnimalBase):
        dead_birds: int
        dead_rats: int
        type: Literal["cat"] = "cat"

    class Dog(AnimalBase):
        type: Literal["dog"] = "dog"

    Animal = Annotated[Cat | Dog, pydantic.Field(discriminator="type")]

    class Home(pydantic.BaseModel):
        animals: list[Animal]  # pyright: ignore[reportInvalidTypeForm]
        name: str

    @app.default
    def main(*, home: Home):
        pass

    with pytest.raises(ValidationError) as exc_info:
        app(
            ["--home.animals", '{"type": "dog"}', "--home.name", "ISS"],
            exit_on_error=False,
        )

    message = str(exc_info.value)
    assert "animals" in message
    assert "name" in message
    assert not isinstance(exc_info.value, MissingArgumentError)


def test_pydantic_discriminated_union_in_list_sibling_field_success(app, assert_parse_args):
    """Happy-path counterpart to ``test_pydantic_discriminated_union_in_list_sibling_field``.

    When a list-element's JSON provides all required fields (including those
    inherited from a common base), it must parse successfully alongside a
    sibling field on the parent model.
    """

    class AnimalBase(pydantic.BaseModel):
        name: str

    class Cat(AnimalBase):
        dead_birds: int
        dead_rats: int
        type: Literal["cat"] = "cat"

    class Dog(AnimalBase):
        type: Literal["dog"] = "dog"

    Animal = Annotated[Cat | Dog, pydantic.Field(discriminator="type")]

    class Home(pydantic.BaseModel):
        animals: list[Animal]  # pyright: ignore[reportInvalidTypeForm]
        name: str

    @app.default
    def main(*, home: Home):
        pass

    assert_parse_args(
        main,
        """--home.animals '{"type": "dog", "name": "Rex"}' --home.name "ISS" """,
        home=Home(animals=[Dog(name="Rex")], name="ISS"),
    )


def test_pydantic_list_empty_flag(app, assert_parse_args):
    """Regression test for https://github.com/BrianPugh/cyclopts/issues/572"""

    @Parameter(name="*")
    class Config(BaseModel):
        urls: Annotated[
            list[str] | None,
            Field(default=None, description="Optional list of URLs"),
            Parameter(
                consume_multiple=True,
            ),
        ]

    @app.default
    def command(config: Config | None = None):
        pass

    assert_parse_args(command, "--empty-urls", Config(urls=[]))


def test_pydantic_list_with_value(app, assert_parse_args):
    @Parameter(name="*")
    class Config(BaseModel):
        urls: Annotated[
            list[str] | None,
            Field(default=None, description="Optional list of URLs"),
            Parameter(
                consume_multiple=True,
            ),
        ]

    @app.default
    def command(config: Config | None = None):
        pass

    assert_parse_args(
        command,
        "--urls http://example.com http://example2.com",
        Config(
            urls=["http://example.com", "http://example2.com"],
        ),
    )


def test_pydantic_list_omitted(app, assert_parse_args):
    @Parameter(name="*")
    class Config(BaseModel):
        urls: Annotated[
            list[str] | None,
            Field(default=None, description="Optional list of URLs"),
            Parameter(
                consume_multiple=True,
            ),
        ]

    @app.default
    def command(config: Config | None = None):
        pass

    assert_parse_args(command, "")


def test_pydantic_nested_list_json(app):
    """Test that nested lists with JSON-serialized dicts are correctly parsed.

    Regression test for issue where JSON dict strings in lists were not being
    deserialized, causing Pydantic validation errors.
    Related to https://github.com/BrianPugh/cyclopts/issues/507
    """

    class SimpleConfig(BaseModel):
        bar: str

    class NestedConfig(BaseModel):
        foo: str
        simple_list: list[SimpleConfig]

    @app.command
    def nested_cmd(config: NestedConfig) -> NestedConfig:
        return config

    result = app(
        [
            "nested-cmd",
            "--config",
            '{"foo": "test", "simple_list": [{"bar": "simple1"}]}',
        ],
        exit_on_error=False,
    )

    assert result == NestedConfig(
        foo="test",
        simple_list=[SimpleConfig(bar="simple1")],
    )


def test_pydantic_list_of_models_with_nested_list_json(app, assert_parse_args):
    """Regression test for https://github.com/BrianPugh/cyclopts/issues/953

    A ``list[Model]`` bound from a single JSON token must preserve a nested
    collection-of-models field instead of silently dropping it.
    """

    class Bucket(BaseModel):
        bid: str
        amt: str

    class Alloc(BaseModel):
        partner: str
        buckets: list[Bucket]

    @app.default
    def main(*, allocs: list[Alloc] | None = None):
        pass

    assert_parse_args(
        main,
        ["--allocs", '[{"partner": "p1", "buckets": [{"bid": "b1", "amt": "10"}]}]'],
        allocs=[Alloc(partner="p1", buckets=[Bucket(bid="b1", amt="10")])],
    )


def test_pydantic_list_of_models_json_alias_key(app, assert_parse_args):
    """A JSON element of a ``list[Model]`` may use the pydantic alias as its key."""

    class Model(BaseModel):
        model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
        my_field: str

    @app.default
    def main(*, xs: list[Model] | None = None):
        pass

    assert_parse_args(main, ["--xs", '[{"myField": "v"}]'], xs=[Model(my_field="v")])


@pytest.mark.parametrize("as_list", [False, True], ids=["single", "list"])
def test_pydantic_json_null_for_nested_model_and_collection_fields(app, assert_parse_args, as_list):
    class Inner(BaseModel):
        a: str

    class Outer(BaseModel):
        inner: Inner | None
        tags: list[str] | None = None

    annotation = list[Outer] if as_list else Outer

    @app.default
    def main(*, xs: annotation | None = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    payload = '{"inner": null, "tags": null}'
    expected = Outer(inner=None, tags=None)
    if as_list:
        assert_parse_args(main, ["--xs", f"[{payload}]"], xs=[expected])
    else:
        assert_parse_args(main, ["--xs", payload], xs=expected)


def test_pydantic_list_of_models_json_choices_enforced(app, assert_parse_args):
    """``Parameter(choices=)`` on a model field is checked for elements bound from JSON."""

    class Model(BaseModel):
        color: Annotated[str, Parameter(choices=["red", "blue"])]

    @app.default
    def main(*, xs: list[Model] | None = None):
        pass

    assert_parse_args(main, ["--xs", '[{"color": "red"}]'], xs=[Model(color="red")])

    with pytest.raises(CoercionError) as exc_info:
        app(["--xs", '[{"color": "green"}]'], exit_on_error=False)

    assert "[xs][color]" in str(exc_info.value)


@pytest.mark.parametrize(
    "token, exception",
    [
        ('[{"buckets": []}]', MissingArgumentError),
        ('[{"partner": "p1", "buckets": [{}]}]', ValidationError),
    ],
    ids=["element-level", "nested-level"],
)
def test_pydantic_list_of_models_json_missing_required(app, token, exception):
    """A field missing at the element level is caught by cyclopts; one missing deeper is caught by pydantic."""

    class Bucket(BaseModel):
        bid: str

    class Alloc(BaseModel):
        partner: str
        buckets: list[Bucket]

    @app.default
    def main(*, allocs: list[Alloc] | None = None):
        pass

    with pytest.raises(exception):
        app(["--allocs", token], exit_on_error=False)


def test_pydantic_secretstr_from_env(app, assert_parse_args, monkeypatch):
    """Test that Pydantic SecretStr works with environment variables.

    Regression test for https://github.com/BrianPugh/cyclopts/issues/619
    """
    monkeypatch.setenv("SOME_SECRET", "cycloptsIsAmazing")

    class ScriptSettings(BaseModel):
        some_secret: Annotated[SecretStr, Parameter(env_var="SOME_SECRET")]

    @app.command
    def test_cmd(s: Annotated[ScriptSettings, Parameter(name="*")]):
        pass

    assert_parse_args(
        test_cmd,
        "test-cmd",
        ScriptSettings(some_secret=SecretStr("cycloptsIsAmazing")),
    )


@pytest.mark.parametrize(
    "secret_type,value,expected_value",
    [
        (SecretStr, "mySecretValue", SecretStr("mySecretValue")),
        (SecretBytes, "mySecretBytes", SecretBytes(b"mySecretBytes")),
    ],
)
def test_pydantic_secret_explicit_value(app, assert_parse_args, secret_type, value, expected_value):
    """Test that Pydantic secret types work with explicit CLI values.

    Regression test for https://github.com/BrianPugh/cyclopts/issues/619
    """

    class ScriptSettings(BaseModel):
        some_secret: secret_type  # pyright: ignore[reportInvalidTypeForm]

    @app.command
    def test_cmd(s: Annotated[ScriptSettings, Parameter(name="*")]):
        pass

    assert_parse_args(
        test_cmd,
        f"test-cmd --some-secret {value}",
        ScriptSettings(some_secret=expected_value),
    )


def test_pydantic_url_field(app, assert_parse_args):
    """Pydantic URL types are a single value; their self-referencing ``__init__`` recursed forever.

    Regression test for https://github.com/BrianPugh/cyclopts/issues/1046
    """

    @Parameter(name="*")
    class Settings(BaseModel):
        url: AnyUrl
        timeout: int = 60

    @app.default
    def main(*, settings: Settings):
        pass

    assert_parse_args(main, "--url https://example.com", settings=Settings(url=AnyUrl("https://example.com")))


def test_pydantic_url_parameter(app, assert_parse_args):
    @app.default
    def main(url: HttpUrl, urls: list[HttpUrl] | None = None, optional: AnyUrl | None = None):
        pass

    assert_parse_args(
        main,
        "https://a.com --urls https://b.com --urls https://c.com --optional https://d.com",
        HttpUrl("https://a.com"),
        [HttpUrl("https://b.com"), HttpUrl("https://c.com")],
        AnyUrl("https://d.com"),
    )


def test_pydantic_url_help(app, console):
    @app.default
    def main(*, url: AnyUrl):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    assert "--url ANYURL" in capture.get()


class Person:
    """Mimics ``pydantic.NameEmail``: ``__init__`` takes fields, but pydantic validates a single string."""

    def __init__(self, name: str, email: str):
        self.name = name
        self.email = email

    def __eq__(self, other):
        return (self.name, self.email) == (other.name, other.email)

    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        def parse(value):
            if isinstance(value, cls):
                return value
            name, email = value.rstrip(">").split(" <")
            return cls(name, email)

        return core_schema.no_info_plain_validator_function(parse)


def test_pydantic_custom_schema_type_uses_type_adapter(app, assert_parse_args):
    """A standalone custom-schema type converts like pydantic would, not through its constructor."""

    @app.default
    def main(*, person: Person, size: ByteSize):
        pass

    assert_parse_args(main, "--person 'John <j@x.com>' --size 1KB", person=Person("John", "j@x.com"), size=1000)


def test_pydantic_custom_schema_type_accepts_keys(app, assert_parse_args):
    @app.default
    def main(*, person: Annotated[Person, Parameter(accepts_keys=True)]):
        pass

    assert_parse_args(main, "--person.name John --person.email j@x.com", person=Person("John", "j@x.com"))


def test_pydantic_custom_schema_type_converter(app, assert_parse_args):
    def converter(type_, tokens):
        return type_(*tokens[0].value.split(","))

    @app.default
    def main(*, person: Annotated[Person, Parameter(converter=converter)]):
        pass

    assert_parse_args(main, "--person John,j@x.com", person=Person("John", "j@x.com"))


def test_pydantic_custom_schema_type_env_var(app, assert_parse_args, monkeypatch):
    monkeypatch.setenv("SIZE", "2KiB")

    @app.default
    def main(*, size: Annotated[ByteSize, Parameter(env_var="SIZE")]):
        pass

    assert_parse_args(main, "", size=2048)


@pytest.mark.parametrize(
    "cmd,name",
    [
        ("--url ftp://example.com", "--url"),
        ("ftp://example.com", "URL"),
        ("", "URL_VAR from env"),
    ],
)
def test_pydantic_custom_schema_type_error_message(app, monkeypatch, cmd, name):
    monkeypatch.setenv("URL_VAR", "ftp://example.com")

    @app.default
    def main(url: Annotated[HttpUrl, Parameter(env_var="URL_VAR")]):
        pass

    with pytest.raises(CoercionError) as e:
        app(cmd, exit_on_error=False)

    assert str(e.value) == (
        f'Invalid value for {name}: unable to convert "ftp://example.com" into HttpUrl. '
        "URL scheme should be 'http' or 'https'."
    )


def test_pydantic_custom_schema_type_error_message_without_argument():
    with pytest.raises(CoercionError) as e:
        convert(HttpUrl, ["ftp://example.com"])

    e.value.verbose = False
    assert str(e.value) == (
        "Unable to convert \"ftp://example.com\" into HttpUrl. URL scheme should be 'http' or 'https'."
    )


def test_pydantic_custom_schema_type_error_message_value_error():
    """A custom validator's ``ValueError`` message drops pydantic's prefix and isn't double-punctuated."""

    class Version:
        @classmethod
        def __get_pydantic_core_schema__(cls, source, handler):
            return core_schema.no_info_plain_validator_function(cls._validate)

        @staticmethod
        def _validate(value):
            raise ValueError("version must look like 1.2.3.")

    with pytest.raises(CoercionError) as e:
        convert(Version, ["abc"])

    e.value.verbose = False
    assert str(e.value) == 'Unable to convert "abc" into Version. Version must look like 1.2.3.'


def test_pydantic_custom_schema_type_without_pydantic_imported(app, assert_parse_args, monkeypatch):
    """Non-pydantic libraries (e.g. ``whenever``) may define the hook; don't import pydantic for them."""

    class Tag:
        def __init__(self, value: str):
            self.value = value

        def __eq__(self, other):
            return self.value == other.value

        @classmethod
        def __get_pydantic_core_schema__(cls, source, handler):
            raise AssertionError("pydantic should not be used")

    monkeypatch.delitem(sys.modules, "pydantic")

    @app.default
    def main(*, tag: Tag):
        pass

    assert_parse_args(main, "--tag foo", tag=Tag("foo"))
    assert "pydantic" not in sys.modules


def test_pydantic_inheritance_simple(app, console):
    """Test that Field descriptions from base pydantic model are inherited by derived model."""

    class BaseModelCustom(BaseModel):
        """Base pydantic model."""

        base_field: int = Field(default=42, description="Field from base pydantic model")

    class DerivedModel(BaseModelCustom):
        """Derived pydantic model."""

        derived_field: str = Field(default="test", description="Field from derived pydantic model")

    @app.default
    def main(params: DerivedModel):
        pass

    with console.capture() as capture:
        app("--help", console=console)

    actual = capture.get()

    # Check that both base and derived field descriptions are present
    assert "Field from base pydantic model" in actual
    assert "Field from derived pydantic model" in actual


def test_stdlib_dataclass_command_default_factory(app, assert_parse_args):
    """Stdlib dataclass commands with a ``default_factory`` must not be pydantic-validated against the sentinel.

    With pydantic installed, the unfilled ``default_factory`` sentinel
    (``_HAS_DEFAULT_FACTORY``) was passed to ``pydantic.TypeAdapter.validate_python``,
    raising a ValidationError even though the user provided no tokens.

    https://github.com/BrianPugh/cyclopts/issues/857
    """

    @app.command
    @dataclass
    class Test:
        numbers: list[int] = field(default_factory=lambda: [1, 2, 3])

        def __call__(self) -> str:
            return str(self.numbers)

    assert_parse_args(Test, "test")

    assert app(["test"], result_action=("call_if_callable", "return_value"), exit_on_error=False) == "[1, 2, 3]"


def test_pydantic_basemodel_command_default_factory(app, assert_parse_args):
    """BaseModel commands with a ``default_factory`` must not be validated against the sentinel.

    Pydantic's generated ``__signature__`` reuses dataclasses'
    ``_HAS_DEFAULT_FACTORY`` sentinel as the default for ``default_factory``
    fields, which was passed to ``pydantic.TypeAdapter.validate_python``,
    raising a ValidationError even though the user provided no tokens.

    https://github.com/BrianPugh/cyclopts/issues/857
    """

    @app.command
    class Test(BaseModel):
        numbers: list[int] = Field(default_factory=lambda: [1, 2, 3])

        def __call__(self) -> str:
            return str(self.numbers)

    assert_parse_args(Test, "test")

    assert app(["test"], result_action=("call_if_callable", "return_value"), exit_on_error=False) == "[1, 2, 3]"


def test_attrs_nested_factory(app, assert_parse_args):
    """Attrs fields with a ``factory`` must not have a substituted ``None`` default pydantic-validated.

    ``_attrs_field_infos`` substituted ``default=None`` for factory fields; with
    pydantic installed, that ``None`` was passed to
    ``pydantic.TypeAdapter.validate_python`` against the field's real annotation
    (e.g. ``list[int]``), raising a ValidationError even though the user provided
    no tokens.

    https://github.com/BrianPugh/cyclopts/issues/857
    """
    import attrs

    @attrs.define
    class Config:
        numbers: list[int] = attrs.field(factory=lambda: [1, 2, 3])

    @app.command
    def cmd(config: Config | None = None):
        pass

    assert_parse_args(cmd, "cmd")
    assert_parse_args(cmd, "cmd --config.numbers=5", Config(numbers=[5]))


def test_attrs_command_factory(app, assert_parse_args):
    """Attrs commands with a ``factory`` must not be pydantic-validated against the ``NOTHING`` sentinel.

    Attrs' generated ``__init__`` signature uses ``attrs.NOTHING`` as the default for
    factory fields; with pydantic installed it was passed to
    ``pydantic.TypeAdapter.validate_python``, raising a ValidationError even though
    the user provided no tokens.

    https://github.com/BrianPugh/cyclopts/issues/857
    """
    import attrs

    @app.command
    @attrs.define
    class Test:
        numbers: list[int] = attrs.field(factory=lambda: [1, 2, 3])

        def __call__(self) -> str:
            return str(self.numbers)

    assert_parse_args(Test, "test")

    assert app(["test"], result_action=("call_if_callable", "return_value"), exit_on_error=False) == "[1, 2, 3]"


def test_pydantic_empty_dict_config_value(app, assert_parse_args):
    """An empty dict config value constructs an all-defaults model instead of raising MissingArgumentError."""
    from cyclopts.config import Dict

    class Options(BaseModel):
        threshold: int = 5

    app.config = (Dict({"options": {}}),)

    @app.default
    def main(options: Options):
        pass

    assert_parse_args(main, "", Options(threshold=5))


def test_pydantic_dict_of_models_with_several_required_fields(app):
    """``--models.x.a`` takes one token, however many the whole model needs."""

    class Config(BaseModel):
        models: dict[str, _TwoFieldModel]

    @app.default
    def main(*, config: Annotated[Config, Parameter(name="*")]):
        return config

    actual = app("--models.x.a 1 --models.x.b 2 --models.y.a=3 --models.y.b=4", exit_on_error=False)
    assert actual == Config(models={"x": _TwoFieldModel(a=1, b=2), "y": _TwoFieldModel(a=3, b=4)})


def test_pydantic_default_factory_help(app, console):
    """Zero-arg ``default_factory`` values render in help, consistent with dataclass/attrs.

    Factories that require validated data cannot be invoked during introspection,
    so those fields show no default.
    """

    class Config(BaseModel):
        numbers: list[int] = Field(default_factory=lambda: [1, 2, 3])
        derived: int = Field(default_factory=lambda data: len(data["numbers"]))

    @app.command
    def nested(config: Config | None = None):
        pass

    @app.command
    class Direct(BaseModel):
        numbers: list[int] = Field(default_factory=lambda: [1, 2, 3])

    for cmd in ("nested --help", "direct --help"):
        with console.capture() as capture:
            app(cmd, console=console)
        actual = capture.get()
        assert "[default: [1, 2, 3]]" in actual
        assert "factory" not in actual


@pytest.mark.parametrize(
    "cmd_str, expected_a",
    [
        ("--outer.inner='{\"a\": 2}'", 2),
        ("--outer.inner={}", 1),
    ],
)
def test_pydantic_nested_model_field_from_cli_json(app, cmd_str, expected_a):
    """A JSON object supplied to a nested model field binds like a top-level one."""

    class Inner(BaseModel):
        a: int = 1

    class Outer(BaseModel):
        inner: Inner = Inner()

    @app.default
    def main(outer: Outer):
        return outer

    assert app(cmd_str, result_action="return_value") == Outer(inner=Inner(a=expected_a))


def test_pydantic_config_null_non_nullable_model():
    """A config ``null`` for a non-nullable model names the value instead of a JSON decode error."""
    from cyclopts import App
    from cyclopts.config import Dict

    class Model(BaseModel):
        first: str

    app = App(config=Dict({"x": None}), result_action="return_value")

    @app.default
    def main(x: Model):
        return x

    with pytest.raises(CoercionError, match='unable to convert "null"'):
        app([], exit_on_error=False)


class _FlagModel(BaseModel):
    a: int
    b: int = 2


@pytest.mark.parametrize("hint", [_FlagModel | bool, bool | _FlagModel])
@pytest.mark.parametrize(
    "cmd,expected",
    [
        ("--x", True),
        ("--no-x", False),
        ("--x=true", True),
        ("--x false", False),
        ("--x.a 1", _FlagModel(a=1)),
    ],
)
def test_pydantic_union_bool_flag(app, assert_parse_args, hint, cmd, expected):
    """A union of ``bool`` and a pydantic model acts as a flag when given no keys (#990)."""

    @app.default
    def default(*, x: hint = False):  # pyright: ignore
        pass

    assert_parse_args(default, cmd, x=expected)


@pytest.mark.parametrize("cmd", ["--x --x.a 1", "--x.a 1 --x", "--no-x --x.a 1", "--x=false --x.a 1"])
def test_pydantic_union_bool_flag_mixed_with_keys(app, cmd):
    """A bool value alongside ``--x.<field>`` is rejected, not silently dropped."""

    @app.default
    def default(*, x: _FlagModel | bool = False):
        pass

    with pytest.raises(CoercionError):
        app.parse_args(cmd, print_error=False, exit_on_error=False)


@pytest.mark.parametrize("cmd,expected", [("--x", True), ("--no-x", False)])
def test_pydantic_union_bool_required_flag(app, assert_parse_args, cmd, expected):
    @app.default
    def default(*, x: _FlagModel | bool):
        pass

    assert_parse_args(default, cmd, x=expected)


def test_pydantic_union_bool_flag_runs_annotation_validators(app):
    def reject_true(value):
        if value is True:
            raise ValueError("bare flag not allowed")
        return value

    @app.default
    def default(*, x: Annotated[_FlagModel | bool, AfterValidator(reject_true)] = False):
        pass

    with pytest.raises(ValidationError, match="bare flag not allowed"):
        app.parse_args("--x", print_error=False, exit_on_error=False)


class _FlagOuter(BaseModel):
    inner: _FlagModel | bool = False


@pytest.mark.parametrize(
    "cmd,expected",
    [
        ("--x.inner", True),
        ("--x.no-inner", False),
        ("--x.inner=false", False),
        ("--x.inner false", False),
        ("""--x '{"inner": false}'""", False),
        ("""--x '{"inner": true}'""", True),
        ("--x.inner.a 1", _FlagModel(a=1)),
    ],
)
def test_pydantic_nested_union_bool_flag(app, assert_parse_args, cmd, expected):
    """A nested ``Model | bool`` field acts as a flag when given no keys, like a top-level one."""

    @app.default
    def default(*, x: _FlagOuter = _FlagOuter()):  # noqa: B008
        pass

    assert_parse_args(default, cmd, x=_FlagOuter(inner=expected))


@pytest.mark.parametrize("cmd", ["--x.inner --x.inner.a 1", "--x.no-inner --x.inner.a 1"])
def test_pydantic_nested_union_bool_flag_mixed_with_keys(app, cmd):
    @app.default
    def default(*, x: _FlagOuter = _FlagOuter()):  # noqa: B008
        pass

    with pytest.raises(CoercionError, match="Cannot combine"):
        app.parse_args(cmd, print_error=False, exit_on_error=False)


@pytest.mark.parametrize(
    "config,cmd,expected",
    [
        ({"x": {"inner": False}}, [], False),
        ({"x": {"inner": {"a": 3}}}, ["--x.no-inner"], False),
        ({"x": {"inner": False}}, ["--x.inner.a", "3"], _FlagModel(a=3)),
    ],
)
def test_pydantic_nested_union_bool_flag_across_sources(config, cmd, expected):
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict(config), result_action="return_value")

    @app.default
    def main(*, x: _FlagOuter = _FlagOuter()):  # noqa: B008
        return x

    assert app(cmd, exit_on_error=False) == _FlagOuter(inner=expected)


def test_pydantic_json_dict_false_accepts_json_object(app):
    """``json_dict=False`` on a pydantic model still accepts a JSON object, like a dataclass does."""

    class Model(BaseModel):
        a: int = 1

    @app.default
    def main(x: Annotated[Model, Parameter(json_dict=False)] = Model()):  # noqa: B008
        return x

    assert app(["--x", '{"a": 2}'], exit_on_error=False) == Model(a=2)


class _SourceModel(BaseModel):
    a: int = 0
    b: int = 0


def test_pydantic_json_merges_fields_from_other_source():
    """A JSON object for a plain model still merges with field values from another source."""
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict({"x": {"b": 2}}), result_action="return_value")

    @app.default
    def main(*, x: _SourceModel = _SourceModel()):  # noqa: B008
        return x

    assert app(["--x", '{"a": 1}'], exit_on_error=False) == _SourceModel(a=1, b=2)


@pytest.mark.parametrize("config", [{"x": {"b": 2}}, {"x": {"a": 5, "b": 2}}])
def test_pydantic_json_dict_false_json_merges_fields_from_other_source(config):
    """``json_dict=False`` still decodes a JSON object for a model, so it merges like one."""
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict(config), result_action="return_value")

    @app.default
    def main(*, x: Annotated[_SourceModel, Parameter(json_dict=False)] = _SourceModel()):  # noqa: B008
        return x

    assert app(["--x", '{"a": 1}'], exit_on_error=False) == _SourceModel(a=1, b=2)


def test_pydantic_env_var_json_merges_cli_field(monkeypatch):
    from cyclopts import App

    app = App(result_action="return_value")

    @app.default
    def main(*, x: Annotated[_SourceModel, Parameter(env_var="X")] = _SourceModel()):  # noqa: B008
        return x

    monkeypatch.setenv("X", '{"b": 2}')
    assert app(["--x.a", "1"], exit_on_error=False) == _SourceModel(a=1, b=2)


class _SourceAliasModel(BaseModel):
    model_config = pydantic.ConfigDict(populate_by_name=True)

    full_name: str = Field("default", alias="userName")


def test_pydantic_cli_json_alias_beats_config_field_name():
    """CLI JSON keyed by an alias still takes precedence over config keyed by the field name."""
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict({"x": {"full_name": "CONFIG"}}), result_action="return_value")

    @app.default
    def main(*, x: _SourceAliasModel = _SourceAliasModel(userName="default")):  # noqa: B008
        return x

    assert app(["--x", '{"userName": "CLI"}'], exit_on_error=False).full_name == "CLI"


class _ChoiceModel(BaseModel):
    values: Annotated[list[int], Parameter(choices=["1", "2"])] = []
    count: Annotated[int, Parameter(choices=["1", "2"])] = 1


@pytest.mark.parametrize(
    "payload,expected",
    [
        ('{"values": [1, 2]}', _ChoiceModel(values=[1, 2])),
        ('{"count": 2}', _ChoiceModel(count=2)),
    ],
)
def test_pydantic_json_list_and_choice_fields(payload, expected):
    from cyclopts import App

    app = App(result_action="return_value")

    @app.default
    def main(*, x: _ChoiceModel = _ChoiceModel()):  # noqa: B008
        return x

    assert app(["--x", payload], exit_on_error=False) == expected


@pytest.mark.parametrize("payload", ['{"values": [1, 3]}', '{"count": 3}'])
def test_pydantic_json_values_checked_against_choices(payload):
    from cyclopts import App

    app = App(result_action="return_value")

    @app.default
    def main(*, x: _ChoiceModel = _ChoiceModel()):  # noqa: B008
        return x

    with pytest.raises(CoercionError, match="Choose from"):
        app(["--x", payload], exit_on_error=False)


class _AliasOuter(BaseModel):
    inner: _SourceAliasModel = _SourceAliasModel(userName="default")  # noqa: B008


def test_pydantic_nested_cli_json_alias():
    from cyclopts import App

    app = App(result_action="return_value")

    @app.default
    def main(*, x: _AliasOuter = _AliasOuter()):  # noqa: B008
        return x

    assert app(["--x.inner", '{"userName": "Alice"}'], exit_on_error=False).inner.full_name == "Alice"


@pydantic.dataclasses.dataclass
class _PydanticDataclass:
    a: int


class _TwoFieldModel(BaseModel):
    a: int
    b: int


class _ListFieldModel(BaseModel):
    vals: list[int]


@pytest.mark.parametrize(
    "hint",
    [
        _FlagModel | bool,
        bool | _FlagModel,
        _PydanticDataclass | bool,
        _TwoFieldModel | bool,
        _ListFieldModel | bool,
        _FlagModel | int,
    ],
)
@pytest.mark.parametrize("value", [[1], [True], [1, 2], [{"a": 1}]])
def test_pydantic_config_array_for_model_union(hint, value):
    """A config array errors when no keyless member takes one; the TypeAdapter never builds the model from it."""
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint = None):  # pyright: ignore[reportInvalidTypeForm]
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_pydantic_config_array_for_nested_model_union():
    from cyclopts import App
    from cyclopts.config import Dict

    @dataclass
    class Outer:
        inner: _FlagModel | bool = False

    app = App(config=Dict({"x": {"inner": [1]}}), result_action="return_value")

    @app.default
    def main(*, x: Outer = Outer()):  # noqa: B008
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)

    app.config = Dict({"x": {"inner": {"a": 1}}})
    assert app([], exit_on_error=False) == Outer(inner=_FlagModel(a=1))


def test_pydantic_config_array_of_tables_for_model():
    """A 1-element array of tables (TOML ``[[x]]``) still binds a plain model."""
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict({"x": [{"a": 1}]}), result_action="return_value")

    @app.default
    def main(x: _FlagModel | None = None):
        return x

    assert app([], exit_on_error=False) == _FlagModel(a=1)


def test_pydantic_dict_value_from_array():
    """A ``dict[str, Model]`` value given as an array still binds, from config and from CLI JSON."""
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict({"x": {"k": [1]}}), result_action="return_value")

    @app.default
    def main(x: dict[str, _FlagModel] | None = None):
        return x

    assert app([], exit_on_error=False) == {"k": _FlagModel(a=1)}
    app.config = ()
    assert app(["--x", '{"k": [1]}'], exit_on_error=False) == {"k": _FlagModel(a=1)}


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (dict[str, list[str]], {"k": ["a", "b"], "j": ["[1]"]}, {"k": ["a", "b"], "j": ["[1]"]}),
        (dict[str, list[int] | None], {"k": [1, 2], "j": [], "i": None}, {"k": [1, 2], "j": [], "i": None}),
        (dict[str, list[int | None]], {"k": [1, None], "j": [None]}, {"k": [1, None], "j": [None]}),
        (dict[str, tuple[int, int]], {"k": [1, 2]}, {"k": (1, 2)}),
        (dict[str, MutableSequence[int]], {"k": [1]}, {"k": [1]}),
        (dict[str, list[tuple[int, int]]], {"k": [[1, 2], [3, 4]]}, {"k": [(1, 2), (3, 4)]}),
        (dict[str, list[_FlagModel]], {"k": [{"a": 1}, {"a": 2}]}, {"k": [_FlagModel(a=1), _FlagModel(a=2)]}),
        (dict[str, dict[str, list[int]]], {"k": {"j": [1, 2]}}, {"k": {"j": [1, 2]}}),
        (dict[str, _ListFieldModel], {"k": {"vals": [1, 2]}}, {"k": _ListFieldModel(vals=[1, 2])}),
        (dict[str, int | list[int]], {"k": [1, 2], "j": 3}, {"k": [1, 2], "j": 3}),
        (dict[str, Any], {"k": ["a", "b"], "j": "c"}, {"k": ["a", "b"], "j": "c"}),
    ],
)
def test_pydantic_config_array_in_dict_field(hint, value, expected):
    """An array below a key of a ``dict`` field keeps all of its elements."""
    from cyclopts import App
    from cyclopts.config import Dict

    Config = pydantic.create_model("Config", d=(hint, ...))
    app = App(config=Dict({"config": {"d": value}}), result_action="return_value")

    @app.default
    def main(*, config: Config):  # pyright: ignore[reportInvalidTypeForm]
        return config

    assert app([], exit_on_error=False).d == expected


@pytest.mark.parametrize(
    "hint, tokens, expected",
    [
        (dict[str, list[str]], "--config.d.k a --config.d.j b --config.d.k c", {"k": ["a", "c"], "j": ["b"]}),
        (dict[str, tuple[int, int]], "--config.d.k 1 2", {"k": (1, 2)}),
        (dict[str, list[bool]], "--config.d.k --config.d.no-k", {"k": [True, False]}),
    ],
)
def test_pydantic_cli_multiple_values_in_dict_field(app, hint, tokens, expected):
    Config = pydantic.create_model("Config", d=(hint, ...))

    @app.default
    def main(*, config: Config):  # pyright: ignore[reportInvalidTypeForm]
        return config

    assert app(tokens, exit_on_error=False).d == expected


class _PointTuple(NamedTuple):
    x: int
    y: int


class _ModelFromArray(BaseModel):
    x: int
    y: int

    @model_validator(mode="before")
    @classmethod
    def _from_array(cls, value):
        return {"x": value[0], "y": value[1]} if isinstance(value, list) else value


@pytest.mark.parametrize("source", ["cli", "env"])
@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (list[int], "[1, 2]", [1, 2]),
        (set[int] | None, "[1, 2]", {1, 2}),
        (list[_FlagModel], '[{"a": 1}, {"a": 2}]', [_FlagModel(a=1), _FlagModel(a=2)]),
        (list[list[int]], "[[1, 2], [3]]", [[1, 2], [3]]),
        (list[list[int]], "[1, 2]", [[1, 2]]),
        (list[list[int] | int], "[1, 2]", [[1, 2]]),
        (list[tuple[int, int]], "[[1, 2], [3, 4]]", [(1, 2), (3, 4)]),
        (list[tuple[int, int]], "[1, 2]", [(1, 2)]),
        (list[tuple[tuple[int, int], tuple[int, int]]], "[[0, 0], [1, 1]]", [((0, 0), (1, 1))]),
        (list[pydantic.RootModel[list[int]]], "[1, 2]", [pydantic.RootModel[list[int]]([1, 2])]),
        (list[_PointTuple], "[1, 2]", [_PointTuple(1, 2)]),
        (list[_ModelFromArray], "[1, 2]", [_ModelFromArray(x=1, y=2)]),
        (list[Any], "[1, 2]", [[1, 2]]),
    ],
)
def test_pydantic_json_array_for_list_field(app, monkeypatch, source, hint, value, expected):
    """A JSON array holds the elements of a list field, like it does for a dataclass."""

    class Config(BaseModel):
        items: Annotated[hint, Parameter(env_var="ITEMS")]  # pyright: ignore[reportInvalidTypeForm]

    @app.default
    def main(*, config: Config):  # pyright: ignore[reportInvalidTypeForm]
        return config

    tokens = ["--config.items", value]
    if source == "env":
        monkeypatch.setenv("ITEMS", value)
        tokens = []
    assert app(tokens, exit_on_error=False).items == expected


@pytest.mark.parametrize(
    "hint, tokens, expected",
    [
        (list[int], ["[1, 2]", "[3]"], [1, 2, 3]),
        (dict[str, list[int]], ["[1, 2]", "[3]"], {"k": [1, 2, 3]}),
    ],
)
def test_pydantic_repeated_json_arrays(app, hint, tokens, expected):
    Config = pydantic.create_model("Config", items=(hint, ...))

    @app.default
    def main(*, config: Config):  # pyright: ignore[reportInvalidTypeForm]
        return config

    name = "--config.items.k" if isinstance(expected, dict) else "--config.items"
    assert app([x for token in tokens for x in (name, token)], exit_on_error=False).items == expected


class _Shapes(BaseModel):
    name: str
    ports: list[int]
    sizes: list[tuple[int, int]] = []
    nested: list[list[int] | int] = []


@pytest.mark.parametrize(
    "hint, key", [(_Shapes, ""), (pydantic.create_model("Outer", x=(dict[str, _Shapes], ...)), ".x.a")]
)
def test_pydantic_json_array_split_only_where_rejected(app, hint, key):
    """Splitting the array of one field leaves the arrays that other fields accept as an element."""

    @app.default
    def main(*, config: hint):  # pyright: ignore[reportInvalidTypeForm]
        return config

    values = {"name": "n", "ports": "[80, 443]", "sizes": "[1, 2]", "nested": "[3, 4]"}
    tokens = [token for name, value in values.items() for token in (f"--config{key}.{name}", value)]
    actual = app(tokens, exit_on_error=False)
    actual = actual.x["a"] if key else actual
    assert actual == _Shapes(name="n", ports=[80, 443], sizes=[(1, 2)], nested=[[3, 4]])


class _Range(BaseModel):
    ids: list[int]
    span: Annotated[list[Any], Field(min_length=2)]


class _Ids(BaseModel):
    ids: list[int]


def test_pydantic_json_array_split_in_model_union(app):
    """Every rejected array is split, so that the union doesn't fall back to a member without the field."""

    @app.default
    def main(*, config: _Range | _Ids):
        return config

    actual = app(["--config.ids", "[7, 8]", "--config.span", "[1, 2]"], exit_on_error=False)
    assert actual == _Range(ids=[7, 8], span=[1, 2])


def test_pydantic_cli_invalid_json_element_in_dict_field(app):
    """Text which only looks like JSON reaches pydantic as it is."""
    Config = pydantic.create_model("Config", d=(dict[str, list[int]], ...))

    @app.default
    def main(*, config: Config):  # pyright: ignore[reportInvalidTypeForm]
        return config

    with pytest.raises(ValidationError, match=r"input_value='\[1'"):
        app(["--config.d.k", "[1"], exit_on_error=False)


class _ListRoot(pydantic.RootModel[list[int]]):
    pass


@pytest.mark.parametrize("hint", [_ListRoot, _ListRoot | bool])
def test_pydantic_config_array_for_root_model(hint):
    """A ``RootModel`` over a list still takes a config array."""
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict({"x": [1, 2]}), result_action="return_value")

    @app.default
    def main(x: hint = None):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([], exit_on_error=False) == _ListRoot([1, 2])


@pytest.mark.parametrize(
    "value, expected",
    [(True, True), (False, False), ({"a": 1}, _FlagModel(a=1))],
)
def test_pydantic_config_model_or_bool(value, expected):
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: _FlagModel | bool = False):
        return x

    assert app([], exit_on_error=False) == expected


# Validating a python-name keyed dict against aliased fields needs ``by_name`` on ``validate_python``.
requires_by_name = pytest.mark.skipif(
    parse_version(pydantic.__version__) < (2, 11), reason="validate_python(by_name=...) needs pydantic>=2.11"
)


class _AliasRequired(BaseModel):
    a: int = Field(alias="bee")


class _AliasDefault(BaseModel):
    a: int = Field(default=0, alias="bee")


class _ValidationAlias(BaseModel):
    a: int = Field(default=0, validation_alias="bee")


class _AliasChoicesModel(BaseModel):
    a: int = Field(default=0, validation_alias=AliasChoices("bee", "bumble"))


class _PopulateByNameModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    a: int = Field(default=0, alias="bee")


class _BeeInner(BaseModel):
    z: int = Field(default=0, alias="zed")


class _BeeOuter(BaseModel):
    inner: _BeeInner = _BeeInner()
    a: int = Field(default=0, alias="bee")


@requires_by_name
@pytest.mark.parametrize(
    "model, name, expected",
    [
        (_AliasDefault, "bee", 3),
        (_ValidationAlias, "a", 3),
        (_AliasChoicesModel, "a", 3),
        (_PopulateByNameModel, "bee", 3),
        (_PopulateByNameModel, "a", 3),
    ],
)
def test_pydantic_alias_default_config_cli(app, model, name, expected):
    """A field alias under pydantic's default config (validate by alias only) keeps its CLI value."""

    @app.default
    def main(*, m: model):  # pyright: ignore[reportInvalidTypeForm]
        return m

    assert app(["--m." + name, "3"], exit_on_error=False).a == expected


@requires_by_name
def test_pydantic_alias_default_config_required(app):
    @app.default
    def main(*, m: _AliasRequired):
        return m

    assert app(["--m.bee", "3"], exit_on_error=False) == _AliasRequired(bee=3)


@requires_by_name
def test_pydantic_alias_default_config_config_source(app):
    from cyclopts.config import Dict

    app.config = Dict({"m": {"bee": 3}})

    @app.default
    def main(*, m: _AliasDefault = _AliasDefault()):  # noqa: B008
        return m

    assert app([], exit_on_error=False) == _AliasDefault(bee=3)


@requires_by_name
def test_pydantic_alias_default_config_nested(app):
    @app.default
    def main(*, m: _BeeOuter):
        return m

    assert app(["--m.bee", "3", "--m.inner.zed", "4"], exit_on_error=False) == _BeeOuter(bee=3, inner=_BeeInner(zed=4))


@requires_by_name
def test_pydantic_alias_default_config_json(app):
    """A keyless JSON value is keyed by the alias, which stays valid."""

    @app.default
    def main(*, m: _AliasDefault):
        return m

    assert app(["--m", '{"bee": 3}'], exit_on_error=False) == _AliasDefault(bee=3)


def test_pydantic_repeatable_bool_flag_list(app):
    """Repeatable boolean flag collections on Pydantic models should collect scalar implicit values."""

    class Config(BaseModel):
        flags: list[bool] = Field(default_factory=list)

    @app.default
    def main(cfg: Config):
        return cfg

    assert app(["--cfg.flags", "--cfg.no-flags", "--cfg.flags"], exit_on_error=False) == Config(
        flags=[True, False, True]
    )
    assert app(["--cfg", '{"flags": []}'], exit_on_error=False) == Config(flags=[])


def test_pydantic_iterable_field_with_null_elements(app):
    """Null elements in JSON or config lists on Pydantic models should append None instead of extending."""

    class Config(BaseModel):
        items: list[int | None] = Field(default_factory=list)

    @app.default
    def main(cfg: Config):
        return cfg

    assert app(["--cfg", '{"items": [1, null, 2]}'], exit_on_error=False) == Config(items=[1, None, 2])
    app.config = Dict({"cfg": {"items": [1, None, 2]}})
    assert app([], exit_on_error=False) == Config(items=[1, None, 2])


def test_pydantic_abstract_collection_fields(app):
    """Abstract collection annotations on Pydantic models should serialize as lists in _json()."""

    class Config(BaseModel):
        seq: MutableSequence[int] = Field(default_factory=list)
        mset: MutableSet[str] = Field(default_factory=set)
        tags: AbstractSet[str] = Field(default_factory=set)

    @app.default
    def main(cfg: Config):
        return cfg

    result = app(
        [
            "--cfg.seq",
            "1",
            "--cfg.seq",
            "2",
            "--cfg.mset",
            "a",
            "--cfg.mset",
            "b",
            "--cfg.tags",
            "x",
            "--cfg.tags",
            "y",
        ],
        exit_on_error=False,
    )
    assert list(result.seq) == [1, 2]
    assert set(result.mset) == {"a", "b"}
    assert set(result.tags) == {"x", "y"}


def test_pydantic_list_field_empty_config_table(app):
    """An empty config table for a list field holds no elements."""

    class Config(BaseModel):
        items: list[int] = Field(default_factory=lambda: [1])

    @app.default
    def main(cfg: Config):
        return cfg

    app.config = Dict({"cfg": {"items": {}}})
    assert app([], exit_on_error=False) == Config(items=[])


@pytest.mark.parametrize(
    "hint, expected",
    [
        (list[int], []),
        (set[int], set()),
        (tuple[int, ...], ()),
        (tuple[list[int], ...], ()),
        (MutableSet[int], set()),
    ],
)
def test_pydantic_iterable_field_empty_list(app, hint, expected):
    """An empty list from a config or JSON holds no elements, whatever the collection type."""

    class Config(BaseModel):
        items: hint  # pyright: ignore[reportInvalidTypeForm]

    @app.default
    def main(cfg: Config):
        return cfg

    assert app(["--cfg", '{"items": []}'], exit_on_error=False).items == expected
    app.config = Dict({"cfg": {"items": []}})
    assert app([], exit_on_error=False).items == expected


@pytest.mark.parametrize(
    "hint",
    [
        list[Any],
        list[list[int]],
        list[Annotated[list[int], Field(max_length=2)]],
        list[list[int] | int],
        list[list[int] | None],
    ],
)
@pytest.mark.parametrize("value", [[[1, 2], [3]], [[1, 2]], [[]]])
def test_pydantic_nested_list_field_keeps_nesting(app, hint, value):
    """Each inner list is a single element of the outer list."""

    class Config(BaseModel):
        items: hint  # pyright: ignore[reportInvalidTypeForm]

    @app.default
    def main(cfg: Config):
        return cfg

    assert app(["--cfg", json.dumps({"items": value})], exit_on_error=False).items == value
    app.config = Dict({"cfg": {"items": value}})
    assert app([], exit_on_error=False).items == value


class _TagAliasModel(BaseModel):
    tag: str = Field(default="default", alias="tagAlias")


@pytest.mark.parametrize("target", ["a", "b"])
def test_pydantic_config_alias_key_any_parameter(target):
    """A config key using a field alias sets the field of the parameter it is nested under, wherever it's declared."""
    from cyclopts import App
    from cyclopts.config import Dict

    app = App(config=Dict({target: {"tagAlias": "config"}}), result_action="return_value")

    @app.default
    def main(*, verbose: bool = False, a: _TagAliasModel | None = None, b: _TagAliasModel | None = None):
        return a, b

    a, b = app([], exit_on_error=False)
    assert (a, b) == (
        (_TagAliasModel(tagAlias="config"), None) if target == "a" else (None, _TagAliasModel(tagAlias="config"))
    )
