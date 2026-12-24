import textwrap
from dataclasses import dataclass
from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from cyclopts import App, CycloptsError, Parameter, UnknownOptionError
from cyclopts.config import Dict, Env, Toml

CliOnly = Annotated[str, Parameter(allow_config=False)]


@dataclass
class Release:
    title: str = "default"
    tag: CliOnly = "default"


def run(app, tokens=()):
    return app(list(tokens), exit_on_error=False, print_error=False, result_action="return_value")


@pytest.mark.parametrize("tokens", [[], ["--tag=cli"]])
def test_allow_config_false_errors(tokens):
    app = App(config=Dict({"tag": "config"}, source="my-source"))

    @app.default
    def main(*, tag: CliOnly = "default"):
        return tag

    with pytest.raises(CycloptsError) as e:
        run(app, tokens)
    assert str(e.value) == 'Parameter --tag cannot be set from a config; got key [tag] from "my-source".'


def test_allow_config_false_allow_unknown_ignores():
    app = App(config=Dict({"tag": "config", "title": "config"}, allow_unknown=True))

    @app.default
    def main(*, tag: CliOnly = "default", title: str = "default"):
        return tag, title

    assert run(app) == ("default", "config")
    assert run(app, ["--tag=cli"]) == ("cli", "config")


def test_allow_config_false_toml(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        textwrap.dedent(
            """\
            [tool.myapp.release]
            tag = "config"
            """
        )
    )
    app = App(config=Toml(path, root_keys=("tool", "myapp")))

    @app.command
    def release(*, tag: CliOnly = "default"):
        return tag

    with pytest.raises(CycloptsError, match=r"got key \[tool\]\[myapp\]\[release\]\[tag\]"):
        run(app, ["release"])


def test_allow_config_false_not_captured_by_kwargs():
    app = App(config=Dict({"tag": "config", "other": "config"}, allow_unknown=True))

    @app.default
    def main(*, tag: CliOnly = "default", **kwargs: str):
        return tag, kwargs

    assert run(app) == ("default", {"other": "config"})


def test_allow_config_default_parameter_opt_in():
    app = App(
        default_parameter=Parameter(allow_config=False),
        config=Dict({"tag": "config", "title": "config"}, allow_unknown=True),
    )

    @app.default
    def main(*, tag: str = "default", title: Annotated[str, Parameter(allow_config=True)] = "default"):
        return tag, title

    assert run(app) == ("default", "config")


def test_allow_config_false_dataclass_field():
    app = App(config=Dict({"release": {"title": "config", "tag": "config"}}, allow_unknown=True))

    @app.default
    def main(*, release: Release | None = None):
        return release

    assert run(app) == Release("config", "default")
    assert run(app, ["--release.tag=cli"]) == Release("config", "cli")


def test_allow_config_false_inherited_by_fields():
    app = App(config=Dict({"release": {"title": "config"}}))

    @app.default
    def main(*, release: Annotated[Release | None, Parameter(allow_config=False)] = None):
        return release

    with pytest.raises(CycloptsError, match=r"Parameter --release\.title cannot be set from a config"):
        run(app)


def test_allow_config_false_env(monkeypatch):
    monkeypatch.setenv("APP_TAG", "derived")
    app = App(config=Env("APP_"))

    @app.default
    def main(*, tag: Annotated[str, Parameter(allow_config=False, env_var="EXPLICIT_TAG")] = "default"):
        return tag

    assert run(app) == "default"
    monkeypatch.setenv("EXPLICIT_TAG", "explicit")
    assert run(app) == "explicit"


def test_allow_config_false_json_object(monkeypatch):
    """A JSON object's fields are only restricted when it comes from a config source."""
    app = App(config=Env("APP_"))

    @app.default
    def main(*, release: Annotated[Release | None, Parameter(env_var="EXPLICIT_RELEASE")] = None):
        return release

    value = '{"tag": "json"}'
    assert run(app, ["--release", value]) == Release(tag="json")

    monkeypatch.setenv("EXPLICIT_RELEASE", value)
    assert run(app) == Release(tag="json")
    monkeypatch.delenv("EXPLICIT_RELEASE")

    monkeypatch.setenv("APP_RELEASE", value)
    with pytest.raises(CycloptsError, match=r"Parameter --release\.tag cannot be set from a config"):
        run(app)


def test_allow_config_false_env_help(console):
    app = App(name="app", config=Env("APP_"))

    @app.default
    def main(*, tag: CliOnly = "default", title: str = "default"):
        pass

    with console.capture() as capture:
        app("--help", console=console, result_action="return_value")
    actual = capture.get()
    assert "APP_TITLE" in actual
    assert "APP_TAG" not in actual


def meta_app(main, config, *, up_front):
    """App with a CLI-only meta ``user``; ``config`` is set on the app or assigned inside the meta function."""
    app = App(config=config if up_front else None)
    app.default(main)

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(allow_leading_hyphen=True)], user: CliOnly = "default"):
        if not up_front:
            app.config = config
        return user, run(app, tokens)

    return app


def main_user(*, user: str = "default"):
    return user


def main_title(*, title: str = "default"):
    return title


def main_kwargs(**kwargs: str):
    return kwargs


@pytest.mark.parametrize("up_front", [True, False])
@pytest.mark.parametrize("tokens, meta_user", [([], "default"), (["--user=cli"], "cli")])
def test_allow_config_false_meta_does_not_claim_command_key(up_front, tokens, meta_user):
    """A CLI-only meta parameter leaves a same-named command key to the command."""
    app = meta_app(main_user, Dict({"user": "config"}), up_front=up_front)
    assert run(app.meta, tokens) == (meta_user, "config")


@pytest.mark.parametrize("up_front", [True, False])
@pytest.mark.parametrize("main, expected", [(main_title, "config"), (main_kwargs, {"title": "config"})])
@pytest.mark.parametrize("allow_unknown", [False, True])
def test_allow_config_false_meta_key_unknown_to_command(up_front, main, expected, allow_unknown):
    """A CLI-only meta key the command doesn't declare is unknown, even to a ``**kwargs`` catch-all."""
    app = meta_app(main, Dict({"user": "config", "title": "config"}, allow_unknown=allow_unknown), up_front=up_front)
    if allow_unknown:
        assert run(app.meta) == ("default", expected)
    else:
        with pytest.raises(UnknownOptionError, match=r"\[user\]"):
            run(app.meta)


@pytest.mark.parametrize("up_front", [True, False])
def test_allow_config_false_meta_env_not_captured_by_kwargs(monkeypatch, up_front):
    """A CLI-only meta parameter's env var doesn't fall through to a command's ``**kwargs``."""
    monkeypatch.setenv("APP_USER", "env")
    monkeypatch.setenv("APP_TITLE", "env")
    app = meta_app(main_kwargs, Env("APP_"), up_front=up_front)
    assert run(app.meta) == ("default", {"title": "env"})


def test_allow_config_true_field_overrides_parent():
    app = App(config=Dict({"paths": {"title": "config", "tag": "config"}}, allow_unknown=True))

    @dataclass
    class Paths:
        title: Annotated[str, Parameter(allow_config=True)] = "default"
        tag: str = "default"

    @app.default
    def main(*, paths: Annotated[Paths | None, Parameter(allow_config=False)] = None):
        return paths

    assert run(app) == Paths("config", "default")


class AliasModel(BaseModel):
    tag: str = Field(default="default", alias="tagAlias")


class CliOnlyAliasModel(BaseModel):
    tag: CliOnly = Field(default="default", alias="tagAlias")


def main_alias(*, model: CliOnlyAliasModel | None = None):
    return model


def main_alias_kwargs(*, model: CliOnlyAliasModel | None = None, **kwargs: str):
    return model


@pytest.mark.parametrize("main", [main_alias, main_alias_kwargs])
def test_allow_config_false_pydantic_alias(main):
    app = App(config=Dict({"model": {"tagAlias": "config"}}))
    app.default(main)

    with pytest.raises(CycloptsError, match=r"cannot be set from a config; got key \[model\]\[tagAlias\]"):
        run(app)


def test_pydantic_alias_preferred_over_kwargs():
    app = App(config=Dict({"model": {"tagAlias": "config"}}))

    @app.default
    def main(*, model: AliasModel | None = None, **kwargs: str):
        return model, kwargs

    assert run(app) == (AliasModel(tagAlias="config"), {})


def main_allowed_first(*, a: AliasModel | None = None, b: CliOnlyAliasModel | None = None, **kwargs: str):
    return a, b, kwargs


def main_cli_only_first(*, b: CliOnlyAliasModel | None = None, a: AliasModel | None = None, **kwargs: str):
    return a, b, kwargs


@pytest.mark.parametrize("main", [main_allowed_first, main_cli_only_first])
def test_allow_config_false_alias_key_scoped_to_its_parameter(main):
    """An aliased key under one parameter never sets a same-named aliased field of another."""
    app = App(config=Dict({"a": {"tagAlias": "config"}}))
    app.default(main)
    assert run(app) == (AliasModel(tagAlias="config"), None, {})

    app = App(config=Dict({"b": {"tagAlias": "config"}}))
    app.default(main)
    with pytest.raises(CycloptsError, match=r"cannot be set from a config; got key \[b\]\[tagAlias\]"):
        run(app)
