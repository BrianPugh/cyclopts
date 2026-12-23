from textwrap import dedent

import pytest

from cyclopts import App, CycloptsError, UnknownOptionError
from cyclopts.config._yaml import Yaml


def test_config_yaml(tmp_path):
    fn = tmp_path / "test.yaml"
    fn.write_text(
        dedent(
            """\
            foo:
                key1: foo1
                key2: foo2

                function1:
                    key1: bar1
                    key2: bar2
            """
        )
    )
    config = Yaml(fn)
    assert config.config == {
        "foo": {
            "key1": "foo1",
            "key2": "foo2",
            "function1": {
                "key1": "bar1",
                "key2": "bar2",
            },
        }
    }


def test_config_yaml_default_encoding_reads_non_ascii(tmp_path):
    """Non-ASCII content round-trips through the default encoding.

    Written and read with the same (default) encoding, so this is
    platform-independent -- the default is the locale encoding on Python <3.15
    (e.g. cp1252 on Windows) and UTF-8 on Python >=3.15 per PEP 686.
    """
    fn = tmp_path / "test.yaml"
    fn.write_text("name: café\n")
    config = Yaml(fn)
    assert config.config == {"name": "café"}


def test_config_yaml_explicit_encoding(tmp_path):
    """An explicit ``encoding`` reads a file written in that (non-UTF-8) encoding."""
    fn = tmp_path / "test.yaml"
    fn.write_text("name: café\n", encoding="latin-1")
    config = Yaml(fn, encoding="latin-1")
    assert config.config == {"name": "café"}


@pytest.mark.parametrize("contents", ["", "# only a comment\n"])
def test_config_yaml_empty_document(tmp_path, contents):
    """An empty (or comments-only) YAML file is an empty config, not a crash."""
    fn = tmp_path / "test.yaml"
    fn.write_text(contents)

    config = Yaml(fn)
    assert config.config == {}

    app = App(config=config, result_action="return_value")

    @app.default
    def main(x: int = 7):
        return x

    assert app([], exit_on_error=False) == 7


def test_config_yaml_non_mapping_document(tmp_path):
    """A YAML document that is not a mapping raises a clean CycloptsError."""
    fn = tmp_path / "test.yaml"
    fn.write_text("- a\n- b\n")

    app = App(config=Yaml(fn, source="test.yaml"), result_action="return_value")

    @app.default
    def main(x: int = 7):
        return x

    with pytest.raises(CycloptsError) as e:
        app([], exit_on_error=False)

    assert str(e.value) == 'Configuration in "test.yaml" must be a mapping, but got list.'


def test_config_yaml_non_string_keys(tmp_path):
    """YAML reads unquoted keys like ``80`` as integers; they bind like their string form."""
    fn = tmp_path / "test.yaml"
    fn.write_text(
        dedent(
            """\
            ports: {80: web, 443: tls}
            limits: {2024: {1: 10}}
            """
        )
    )

    app = App(config=Yaml(fn), result_action="return_value")

    @app.default
    def main(ports: dict[str, str], limits: dict[str, dict[str, int]]):
        return ports, limits

    assert app([], exit_on_error=False) == (
        {"80": "web", "443": "tls"},
        {"2024": {"1": 10}},
    )


def test_config_yaml_non_string_command_key(tmp_path):
    """An unquoted numeric key selects the command of that name."""
    fn = tmp_path / "test.yaml"
    fn.write_text("2024:\n  x: 3\n")

    app = App(config=Yaml(fn), result_action="return_value")

    @app.command(name="2024")
    def year(x: int = 7):
        return x

    assert app(["2024"], exit_on_error=False) == 3


def test_config_yaml_unknown_non_string_key(tmp_path):
    """An unknown key that isn't a string raises a clean UnknownOptionError."""
    fn = tmp_path / "test.yaml"
    fn.write_text("5: 2\n")

    app = App(config=Yaml(fn, source="test.yaml"), result_action="return_value")

    @app.default
    def main(x: int = 7):
        return x

    with pytest.raises(UnknownOptionError) as e:
        app([], exit_on_error=False, print_error=False)

    assert str(e.value) == 'Unknown option: "[5]" from test.yaml.'
