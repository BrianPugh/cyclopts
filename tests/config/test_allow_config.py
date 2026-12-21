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
    path.write_text('[tool.myapp.release]\ntag = "config"\n')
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


@pytest.mark.parametrize("tokens, meta_user", [([], "default"), (["--user=cli"], "cli")])
def test_allow_config_false_meta_does_not_claim_command_key(tokens, meta_user):
    """A CLI-only meta parameter leaves a same-named command key to the command."""
    app = App()

    @app.command
    def login(*, user: str = "default"):
        return user

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(allow_leading_hyphen=True)], user: CliOnly = "default"):
        app.config = Dict({"login": {"user": "config"}})
        return user, run(app, tokens)

    assert run(app.meta, [*tokens, "login"]) == (meta_user, "config")


def test_allow_config_false_meta_key_errors():
    """The key errors even when the config is assigned after the meta parameters are parsed."""
    app = App()

    @app.default
    def main(*, title: str = "default"):
        return title

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(allow_leading_hyphen=True)], directory: CliOnly = "default"):
        app.config = Dict({"directory": "config", "title": "config"})
        return run(app, tokens)

    with pytest.raises(UnknownOptionError, match=r"\[directory\]"):
        run(app.meta)


def test_allow_config_false_meta_up_front_config():
    """The meta app's own pass over an inherited config leaves a CLI-only meta key to the command."""
    app = App(config=Dict({"user": "config"}))

    @app.default
    def main(*, user: str = "default"):
        return user

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(allow_leading_hyphen=True)], user: CliOnly = "default"):
        return user, run(app, tokens)

    assert run(app.meta) == ("default", "config")


def test_allow_config_false_meta_up_front_config_errors():
    app = App(config=Dict({"directory": "config"}))

    @app.default
    def main(*, title: str = "default"):
        return title

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(allow_leading_hyphen=True)], directory: CliOnly = "default"):
        return run(app, tokens)

    with pytest.raises(UnknownOptionError, match=r"\[directory\]"):
        run(app.meta)


@pytest.mark.parametrize("allow_unknown", [False, True])
def test_allow_config_false_meta_key_not_captured_by_kwargs(allow_unknown):
    """A command's ``**kwargs`` doesn't capture a CLI-only meta parameter's key."""
    app = App()

    @app.default
    def main(**kwargs: str):
        return kwargs

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(allow_leading_hyphen=True)], directory: CliOnly = "default"):
        app.config = Dict({"directory": "config", "title": "config"}, allow_unknown=allow_unknown)
        return run(app, tokens)

    if allow_unknown:
        assert run(app.meta) == {"title": "config"}
    else:
        with pytest.raises(UnknownOptionError, match=r"\[directory\]"):
            run(app.meta)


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


@pytest.mark.parametrize("kwargs", [False, True])
def test_allow_config_false_pydantic_alias(kwargs):
    class Model(BaseModel):
        tag: CliOnly = Field(default="default", alias="tagAlias")

    app = App(config=Dict({"model": {"tagAlias": "config"}}))

    def main(*, model: Model | None = None):
        return model

    def main_with_kwargs(*, model: Model | None = None, **kwargs: str):
        return model

    app.default(main_with_kwargs if kwargs else main)

    with pytest.raises(CycloptsError, match=r"cannot be set from a config; got key \[model\]\[tagAlias\]"):
        run(app)


def test_pydantic_alias_preferred_over_kwargs():
    class Model(BaseModel):
        tag: str = Field(default="default", alias="tagAlias")

    app = App(config=Dict({"model": {"tagAlias": "config"}}))

    @app.default
    def main(*, model: Model | None = None, **kwargs: str):
        return model, kwargs

    model, kwargs = run(app)
    assert model is not None and model.tag == "config"
    assert kwargs == {}
