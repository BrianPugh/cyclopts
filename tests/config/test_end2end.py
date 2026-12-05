from textwrap import dedent
from typing import Annotated

from cyclopts import App, Parameter
from cyclopts.config import Dict, Env, Toml


def test_config_end2end(app, tmp_path, assert_parse_args):
    config_fn = tmp_path / "config.toml"

    config_fn.write_text(
        dedent(
            """\
            [tool.cyclopts]
            key1 = "foo1"
            key2 = "foo2"
            list1 = []
            dict1 = {}

            [tool.cyclopts.function1]
            key3 = "bar1"
            key4 = "bar2"
            """
        )
    )

    app.config = Toml(config_fn, root_keys=["tool", "cyclopts"])

    @app.default
    def default(key1, key2, *, list1: list[int], dict1: dict[str, int]):
        pass

    @app.command
    def function1(key3, key4):
        pass

    assert_parse_args(default, "foo", key1="foo", key2="foo2", list1=[], dict1={})
    assert_parse_args(default, "foo --key2=fizz", key1="foo", key2="fizz", list1=[], dict1={})
    assert_parse_args(default, "foo --list1 1", key1="foo", key2="foo2", list1=[1], dict1={})
    assert_parse_args(function1, "function1 --key4=fizz", key3="bar1", key4="fizz")


def test_config_env_repeated(app, monkeypatch, assert_parse_args):
    monkeypatch.setenv("FOO", "bar")

    app.config = Env()

    @app.default
    def default(foo: Annotated[str, Parameter(env_var="FOO")]):
        pass

    assert_parse_args(default, "", "bar")


def test_config_env_help(app, assert_parse_args, console):
    """Special-case for :class:`.config.Env` to get added to help-page."""
    app.config = Env()

    @app.default
    def default(foo: Annotated[str, Parameter(env_var="BAR")]):
        pass

    with console.capture() as capture:
        app(["--help"], console=console)

    actual = capture.get()
    expected = dedent(
        """\
        Usage: test_end2end FOO

        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help (-h)  Display this message and exit.                        │
        │ --version    Display application version.                          │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Parameters ───────────────────────────────────────────────────────╮
        │ *  FOO --foo  [env var: BAR, FOO] [required]                       │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert actual == expected


def test_config_command_alias_reads_command_name(app, tmp_path, monkeypatch, assert_parse_args):
    """A command invoked by its alias reads the config keys and env vars of its name."""
    config_fn = tmp_path / "config.toml"
    config_fn.write_text("[deploy]\nreplicas = 5\n")
    monkeypatch.setenv("APP_DEPLOY_TIMEOUT", "30")
    app.config = (Toml(config_fn), Env("APP_"))

    @app.command(alias="d")
    def deploy(*, replicas: int = 1, timeout: int = 10):
        pass

    assert_parse_args(deploy, "deploy", replicas=5, timeout=30)
    assert_parse_args(deploy, "d", replicas=5, timeout=30)


def test_config_nested_command_alias_reads_command_name(app, monkeypatch, assert_parse_args):
    monkeypatch.setenv("APP_DB_MIGRATE_STEPS", "3")
    app.config = Env("APP_")
    db = App(name="db")
    app.command(db, alias="database")

    @db.command(alias="m")
    def migrate(*, steps: int = 0):
        pass

    assert_parse_args(migrate, "db migrate", steps=3)
    assert_parse_args(migrate, "database m", steps=3)


def test_config_env_help_command_alias(app, console):
    """The help page of an aliased command lists the env var that is actually read."""
    app.config = Env("APP_")

    @app.command(alias="d")
    def deploy(*, replicas: int = 1):
        pass

    with console.capture() as capture:
        app(["d", "--help"], console=console)

    assert "APP_DEPLOY_REPLICAS" in capture.get()
    assert "APP_D_REPLICAS" not in capture.get()


def test_config_meta_alias_shadowing_local_command_reads_command_name(app, monkeypatch):
    """A meta alias that shadows a local command does not change the name the meta command reads."""
    monkeypatch.setenv("APP_DEPLOY_REPLICAS", "5")
    monkeypatch.setenv("APP_D_REPLICAS", "9")
    app.config = Env("APP_")
    app.result_action = "return_value"

    @app.meta.command(alias="d")
    def deploy(*, replicas: int = 1):
        return replicas

    @app.command(name="d")
    def local(*, replicas: int = 1):
        return -replicas

    assert app("deploy") == 5
    assert app("d") == 5


def test_config_app_registered_twice_reads_first_name(app, assert_parse_args):
    """An App registered under several names by separate ``command`` calls reads config under the first name."""
    app.config = Dict({"db": {"migrate": {"steps": 3}}, "legacy": {"migrate": {"steps": 9}}})
    db = App(name="db")
    app.command(db)
    app.command(db, name="legacy")

    @db.command
    def migrate(*, steps: int = 0):
        pass

    assert_parse_args(migrate, "db migrate", steps=3)
    assert_parse_args(migrate, "legacy migrate", steps=3)
