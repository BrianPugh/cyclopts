import pytest

from cyclopts import CommandCollisionError


def test_command_collision(app):
    @app.command
    def foo():
        pass

    with pytest.raises(CommandCollisionError):

        @app.command
        def foo():  # noqa: F811
            pass

    with pytest.raises(CommandCollisionError):

        @app.command(name="foo")
        def bar():
            pass


def test_command_collision_meta(app):
    @app.command
    def foo():
        pass

    with pytest.raises(CommandCollisionError):

        @app.meta.command
        def foo():  # noqa: F811
            pass

    with pytest.raises(CommandCollisionError):

        @app.meta.command(name="foo")
        def bar():
            pass


def test_command_collision_default(app):
    """Cannot register multiple functions to default."""

    @app.default
    def foo():
        pass

    with pytest.raises(CommandCollisionError):

        @app.default
        def bar():
            pass


@pytest.mark.parametrize(
    "meta_name,meta_alias,local_name,local_alias",
    [
        ("deploy", None, "deploy", None),
        ("deploy", "d", "d", None),
        ("d", None, "deploy", "d"),
    ],
)
def test_command_collision_meta_registered_first(app, meta_name, meta_alias, local_name, local_alias):
    """A command colliding with an earlier meta command raises, as the reverse order does."""
    app.meta.command(lambda: None, name=meta_name, alias=meta_alias)

    with pytest.raises(CommandCollisionError):
        app.command(lambda: None, name=local_name, alias=local_alias)


def test_command_collision_meta_registered_first_lazy(app):
    app.meta.command(lambda: None, name="deploy")

    with pytest.raises(CommandCollisionError):
        app.command("os.path:join", name="deploy")


def test_command_collision_meta_flags_reassigned(app):
    """The meta copies the help/version flags, so reassigning them on the parent is not a collision."""
    app.meta.command(lambda: None, name="deploy")

    app.help_flags = ["--help", "-h"]
    app.version_flags = ["--version"]

    assert app.parse_commands(["-h"])[0] == ("-h",)
    assert app.parse_commands(["--version"])[0] == ("--version",)


def test_command_collision_meta_only_help_flag(app):
    """A help flag set only on the meta is a real command that a later registration would shadow."""
    app.meta.help_flags = ["usage"]

    with pytest.raises(CommandCollisionError):
        app.command(lambda: None, name="usage")
