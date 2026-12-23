"""Test TOML configuration with lists of dataclasses and TypedDict.

This addresses GitHub issue #507 for TOML config files.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from textwrap import dedent
from typing import Literal, TypedDict

from cyclopts.config import Toml


@dataclass
class User:
    name: str
    age: int
    region: Literal["us", "ca"] = "us"


class Config(TypedDict):
    name: str
    value: int


@dataclass
class Release:
    version: str
    day: date
    built_at: datetime


def test_toml_list_of_dataclasses(app, tmp_path, assert_parse_args):
    """Test list of dataclasses from TOML config."""
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            [[users]]
            name = "alice"
            age = 22
            region = "us"

            [[users]]
            name = "bob"
            age = 33
            region = "ca"
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(users: list[User]):
        pass

    # Parse with empty args, config should provide the users
    assert_parse_args(main, "", [User("alice", 22, "us"), User("bob", 33, "ca")])


def test_toml_list_of_dataclasses_with_cli_override(app, tmp_path, assert_parse_args):
    """Test that CLI arguments override TOML config for list of dataclasses."""
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            [[users]]
            name = "alice"
            age = 22
            region = "us"
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(users: list[User]):
        pass

    # CLI should override config
    assert_parse_args(
        main,
        '--users \'{"name": "charlie", "age": 40, "region": "ca"}\'',
        [User("charlie", 40, "ca")],
    )


def test_toml_empty_list_of_dataclasses(app, tmp_path, assert_parse_args):
    """Test empty list of dataclasses from TOML."""
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            users = []
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(users: list[User] = None):  # pyright: ignore
        pass

    assert_parse_args(main, "", [])


def test_toml_single_dataclass_in_list(app, tmp_path, assert_parse_args):
    """Test single dataclass item in TOML list."""
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            [[users]]
            name = "alice"
            age = 30
            region = "us"
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(users: list[User]):
        pass

    assert_parse_args(main, "", [User("alice", 30, "us")])


def test_toml_list_of_typeddict(app, tmp_path, assert_parse_args):
    """Test list of TypedDict from TOML config."""
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            [[configs]]
            name = "config1"
            value = 10

            [[configs]]
            name = "config2"
            value = 20

            [[configs]]
            name = "config3"
            value = 30
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(configs: list[Config]):
        pass

    assert_parse_args(
        main,
        "",
        [
            {"name": "config1", "value": 10},
            {"name": "config2", "value": 20},
            {"name": "config3", "value": 30},
        ],
    )


def test_toml_nested_dataclass_structure(app, tmp_path, assert_parse_args):
    """Test nested dataclass structure from TOML."""

    @dataclass
    class Address:
        street: str
        city: str
        country: str = "US"

    @dataclass
    class Person:
        name: str
        age: int
        address: Address

    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            [[people]]
            name = "alice"
            age = 25

            [people.address]
            street = "123 Main St"
            city = "New York"
            country = "US"

            [[people]]
            name = "bob"
            age = 30

            [people.address]
            street = "456 Oak Ave"
            city = "Toronto"
            country = "CA"
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(people: list[Person]):
        pass

    expected = [
        Person("alice", 25, Address("123 Main St", "New York", "US")),
        Person("bob", 30, Address("456 Oak Ave", "Toronto", "CA")),
    ]

    assert_parse_args(main, "", expected)


def test_toml_list_of_dataclasses_with_nested_list_field(app, tmp_path, assert_parse_args):
    """Collection-typed fields inside each array-of-tables element survive the JSON round-trip."""

    @dataclass
    class Tag:
        label: str

    @dataclass
    class Item:
        name: str
        tags: list[Tag]
        scores: list[int]

    config_fn = tmp_path / "config.toml"
    config_fn.write_text(
        dedent(
            """\
            [[items]]
            name = "a"
            scores = [1, 2]

            [[items.tags]]
            label = "x"

            [[items.tags]]
            label = "y"
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(items: list[Item]):
        pass

    assert_parse_args(main, "", [Item("a", [Tag("x"), Tag("y")], [1, 2])])


def test_toml_mixed_config_and_cli(app, tmp_path, assert_parse_args):
    """Test mixing TOML config with additional CLI arguments."""
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            [[users]]
            name = "alice"
            age = 22
            region = "us"
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(users: list[User], verbose: bool = False):
        pass

    # Config provides users, CLI provides verbose flag
    assert_parse_args(main, "--verbose", users=[User("alice", 22, "us")], verbose=True)


def test_toml_inline_table_list(app, tmp_path, assert_parse_args):
    """Test TOML inline table syntax for list of dataclasses."""
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            users = [
                { name = "alice", age = 22, region = "us" },
                { name = "bob", age = 33, region = "ca" }
            ]
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(users: list[User]):
        pass

    assert_parse_args(main, "", [User("alice", 22, "us"), User("bob", 33, "ca")])


def test_toml_list_with_native_dates(app, tmp_path, assert_parse_args):
    """TOML dates inside of a list's elements are not JSON serializable."""
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            holidays = [[2024-12-25, "Christmas"]]

            [[releases]]
            version = "1.0"
            day = 2024-01-02
            built_at = 2024-01-02T03:04:05Z
            """
        )
    )

    app.config = Toml(config_fn)

    @app.default
    def main(releases: list[Release], holidays: list[tuple[date, str]]):
        pass

    assert_parse_args(
        main,
        "",
        [Release("1.0", date(2024, 1, 2), datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC))],
        [(date(2024, 12, 25), "Christmas")],
    )
