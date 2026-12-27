"""Tests for cyclopts.docs.base helpers."""

import pytest

from cyclopts import App
from cyclopts.docs.base import usage_display_chain
from cyclopts.docs.markdown import generate_markdown_docs
from cyclopts.docs.rst import generate_rst_docs


def test_usage_display_chain_none_returns_chain_unchanged():
    chain = ["cli", "files", "cp"]
    assert usage_display_chain(chain, None) is chain


def test_usage_display_chain_empty_chain_returns_single_element_list():
    assert usage_display_chain([], "uv run cli") == ["uv run cli"]


def test_usage_display_chain_replaces_root_only():
    chain = ["cli", "files", "cp"]
    assert usage_display_chain(chain, "uv run cli") == ["uv run cli", "files", "cp"]


def test_usage_display_chain_does_not_mutate_input():
    chain = ["cli", "files"]
    usage_display_chain(chain, "uv run cli")
    assert chain == ["cli", "files"]


def test_usage_display_chain_empty_string_drops_root():
    assert usage_display_chain(["cli", "files"], "") == ["files"]
    assert usage_display_chain(["cli"], "") == []
    assert usage_display_chain([], "") == []


def test_usage_display_chain_root_name_substitutes_at_root():
    # No usage_name override and an empty chain: root_name is used.
    assert usage_display_chain([], None, "myapp") == ["myapp"]


def test_usage_display_chain_root_name_ignored_for_subcommands():
    # A non-empty chain is a subcommand path with no root token to fix up.
    chain = ["cli", "files"]
    assert usage_display_chain(chain, None, "myapp") is chain


def test_usage_display_chain_usage_name_wins_over_root_name():
    # An explicit override takes precedence over root_name substitution.
    assert usage_display_chain([], "uv run cli", "myapp") == ["uv run cli"]


@pytest.fixture
def underscore_app():
    app = App(name="myapp")
    app.command(db := App(name="data_base", help="Database commands."))

    @app.command(name="run_all")
    def run_all():
        """Run everything."""

    @db.command(name="drop_all")
    def drop_all():
        """Drop every table."""

    @db.command
    def migrate():
        """Migrate the schema."""

    return app


@pytest.mark.parametrize("generate_docs", [generate_markdown_docs, generate_rst_docs])
@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"commands_filter": ["run_all"]}, {"Run everything."}),
        ({"commands_filter": ["run-all"]}, {"Run everything."}),
        ({"commands_filter": ["data_base"]}, {"Drop every table.", "Migrate the schema."}),
        ({"commands_filter": ["data_base.drop_all"]}, {"Drop every table."}),
        ({"exclude_commands": ["run_all"]}, {"Drop every table.", "Migrate the schema."}),
        ({"exclude_commands": ["data_base"]}, {"Run everything."}),
        ({"exclude_commands": ["data_base.drop_all"]}, {"Run everything.", "Migrate the schema."}),
    ],
)
def test_filters_match_command_names_with_underscores(underscore_app, generate_docs, kwargs, expected):
    docs = generate_docs(underscore_app, **kwargs)
    descriptions = {"Run everything.", "Drop every table.", "Migrate the schema."}
    assert {d for d in descriptions if d in docs} == expected
