"""Tests for RST documentation generation."""

from typing import Literal

import pytest

from cyclopts import App
from cyclopts.docs.markdown import generate_markdown_docs
from cyclopts.docs.rst import generate_rst_docs


def test_generate_rst_docs_simple_app():
    """Test basic RST documentation generation for a simple app."""
    app = App(name="myapp", help="A simple CLI application")

    @app.default
    def main(name: str, verbose: bool = False):
        """Main command.

        Parameters
        ----------
        name : str
            Your name.
        verbose : bool
            Enable verbose output.
        """
        pass

    docs = app.generate_docs(output_format="rst")

    assert "=====\nmyapp\n=====" in docs  # Level 1 heading with matching markers
    assert "myapp" in docs
    assert "A simple CLI application" in docs

    assert "myapp NAME" in docs  # Usage without "Usage:" prefix
    assert "::" in docs  # Literal block marker
    assert "myapp" in docs

    assert "``NAME, --name``" in docs or "name, --name" in docs.lower()
    assert "Your name" in docs
    assert "``VERBOSE, --verbose" in docs or "verbose, --verbose" in docs.lower()
    assert "Enable verbose output" in docs


def test_generate_rst_docs_with_commands():
    """Test RST documentation generation with subcommands."""
    app = App(name="myapp", help="CLI with commands")

    @app.command
    def serve(port: int = 8000):
        """Start the server.

        Parameters
        ----------
        port : int
            Port number.
        """
        pass

    @app.command
    def build(output: str = "./dist"):
        """Build the project.

        Parameters
        ----------
        output : str
            Output directory.
        """
        pass

    docs = app.generate_docs(output_format="rst")

    # Check main structure - heading markers match title length
    assert "=====\nmyapp\n=====" in docs  # Level 1 heading
    assert "myapp" in docs
    assert "CLI with commands" in docs

    # Check commands are documented as sections (not in a list)
    assert "myapp serve" in docs
    assert "myapp build" in docs
    assert "Start the server" in docs
    assert "Build the project" in docs


def test_generate_rst_docs_recursive():
    """Test recursive RST documentation generation."""
    app = App(name="myapp", help="Main app")

    sub = App(name="db", help="Database operations")

    @sub.command
    def migrate(dry_run: bool = False):
        """Run database migrations.

        Parameters
        ----------
        dry_run : bool
            Simulate migrations without applying.
        """
        pass

    app.command(sub)

    docs = app.generate_docs(output_format="rst", recursive=True)

    # Check main app - heading markers match title length
    assert "=====\nmyapp\n=====" in docs
    assert "myapp" in docs

    # Check subcommand is documented as a section
    assert "myapp db" in docs
    assert "Database operations" in docs

    # Check nested command
    assert "migrate" in docs
    assert "Run database migrations" in docs


def test_generate_rst_docs_with_options():
    """Test RST documentation with various parameter types."""
    app = App(name="myapp", help="App with options")

    @app.default
    def main(
        name: str,
        count: int = 1,
        verbose: bool = False,
        output: str | None = None,
        choice: Literal["a", "b", "c"] = "a",
    ):
        """Main command with various options.

        Parameters
        ----------
        name : str
            User name.
        count : int
            Number of iterations.
        verbose : bool
            Enable verbose mode.
        output : Optional[str]
            Output file path.
        choice : str
            Selection choice.
        """
        pass

    docs = app.generate_docs(output_format="rst")

    # Check parameters
    assert "User name" in docs
    assert "Number of iterations" in docs
    assert "Enable verbose mode" in docs
    assert "Output file path" in docs
    assert "Selection choice" in docs

    # Check defaults and choices
    assert "Default:" in docs
    assert "Choices:" in docs or "choices:" in docs.lower()


def test_generate_rst_docs_option_without_description():
    """An option without a description or metadata must not run into the next option."""
    app = App(name="myapp")

    @app.command
    def build(*, tag: str | None = None, output: str | None = None, jobs: int = 4):
        """Build it.

        Parameters
        ----------
        output
            Where to write.
        """

    docs = app.generate_docs(output_format="rst")

    assert "``--tag STR``\n\n``--output STR``\n    Where to write.\n\n``--jobs INT``\n    Default: ``4``\n" in docs


def test_generate_rst_docs_heading_levels():
    """Test RST documentation with different heading levels."""
    app = App(name="myapp", help="Test app")

    @app.command
    def cmd():
        """A command."""
        pass

    # Test with different heading levels
    docs1 = app.generate_docs(output_format="rst", heading_level=1)
    assert "=====\nmyapp\n=====" in docs1  # Level 1 uses = (matching title length)

    docs2 = app.generate_docs(output_format="rst", heading_level=2)
    assert "myapp\n-----" in docs2  # Level 2 uses - (no overline)
    assert "=====" not in docs2  # Should not have level 1 markers

    docs3 = app.generate_docs(output_format="rst", heading_level=3)
    assert "myapp\n^^^^^" in docs3  # Level 3 uses ^


def test_generate_rst_docs_hidden_commands():
    """Test RST documentation with hidden commands."""
    app = App(name="myapp", help="App with hidden commands")

    @app.command
    def visible():
        """Visible command."""
        pass

    @app.command(show=False)
    def hidden():
        """Hidden command."""
        pass

    # Without include_hidden
    docs = app.generate_docs(output_format="rst", include_hidden=False)
    assert "visible" in docs
    # Check that the hidden command is not documented (not in Commands section)
    assert "myapp hidden" not in docs  # Hidden command should not appear as a section

    # With include_hidden
    docs_with_hidden = app.generate_docs(output_format="rst", include_hidden=True)
    assert "visible" in docs_with_hidden
    assert "myapp hidden" in docs_with_hidden  # Hidden command appears as subcommand section
    assert "Hidden command." in docs_with_hidden  # And its docstring is included


def test_generate_rst_docs_special_characters():
    """Test RST documentation handles special characters properly."""
    app = App(name="my-app", help="App with special chars & symbols")

    @app.command
    def test_cmd(value: str = "default\\value"):
        """Command with backslash in default.

        Parameters
        ----------
        value : str
            Value with special chars.
        """
        pass

    docs = app.generate_docs(output_format="rst")

    # Should handle special characters
    assert "my-app" in docs
    assert "special chars" in docs
    # Backslashes should be escaped in RST
    assert "default\\\\value" in docs or "default\\value" in docs


def test_generate_rst_docs_flatten_commands():
    """Test flatten_commands option for RST documentation."""
    app = App(name="myapp", help="Main app")

    sub1 = App(name="sub1", help="First subcommand")

    @sub1.command
    def nested1():
        """Nested command 1."""
        pass

    @sub1.command
    def nested2():
        """Nested command 2."""
        pass

    sub2 = App(name="sub2", help="Second subcommand")

    @sub2.command
    def nested3():
        """Nested command 3."""
        pass

    app.command(sub1)
    app.command(sub2)

    # Without flatten_commands - hierarchical headings
    docs_hierarchical = app.generate_docs(output_format="rst", flatten_commands=False)

    # Main app should be level 1 (=====)
    assert "=====\nmyapp\n=====" in docs_hierarchical
    # Subcommands should be level 2 (-----)
    assert "sub1\n----" in docs_hierarchical
    assert "sub2\n----" in docs_hierarchical
    # Nested commands should be level 3 (^^^^^) and show just command name in hierarchical mode
    assert "nested1\n^^^^^^^" in docs_hierarchical
    assert "nested2\n^^^^^^^" in docs_hierarchical
    assert "nested3\n^^^^^^^" in docs_hierarchical

    # With flatten_commands - all at same level
    docs_flat = app.generate_docs(output_format="rst", flatten_commands=True)

    # Main app should be level 1 (=====)
    assert "=====\nmyapp\n=====" in docs_flat
    # All subcommands should also be level 1 (=====) with full path in flattened mode
    assert "==========\nmyapp sub1\n==========" in docs_flat
    assert "==========\nmyapp sub2\n==========" in docs_flat
    # All nested commands should also be level 1 (=====) with full path
    assert "==================\nmyapp sub1 nested1\n==================" in docs_flat
    assert "==================\nmyapp sub1 nested2\n==================" in docs_flat
    assert "==================\nmyapp sub2 nested3\n==================" in docs_flat
    # Should NOT have level 2 or level 3 markers for commands
    # (Level 2 uses single underline, level 3 uses ^^^^)
    # Check that subcommands don't use level 2 markers (----)
    assert "sub1\n----" not in docs_flat
    assert "sub2\n----" not in docs_flat
    # Check that nested commands don't use level 3 markers (^^^^)
    assert "nested1\n^^^^^^^" not in docs_flat


def test_generate_rst_docs_usage_strings_match_help():
    """Test that RST usage strings match the actual help output."""
    app = App(name="myapp", help="Main CLI application")

    @app.command
    def serve(host: str = "localhost", port: int = 8000):
        """Start the development server.

        Parameters
        ----------
        host : str
            Host to bind to.
        port : int
            Port to listen on.
        """
        pass

    @app.command
    def build(output: str, verbose: bool = False):
        """Build the project.

        Parameters
        ----------
        output : str
            Output directory.
        verbose : bool
            Enable verbose output.
        """
        pass

    # Generate RST docs
    docs = app.generate_docs(output_format="rst", recursive=True)

    # Verify usage strings are present and correctly formatted
    # The serve command should show: myapp serve [ARGS]
    assert "myapp serve [ARGS]" in docs

    # The build command should show: myapp build OUTPUT [ARGS]
    # with OUTPUT as a required argument shown explicitly
    assert "myapp build OUTPUT [ARGS]" in docs

    # The key thing we're testing is that the usage strings match the actual
    # help output format, not the old manually-constructed generic patterns
    # like "myapp serve [ARGS] [OPTIONS]" that were created in the old code

    # Verify that required arguments are shown explicitly by name
    lines = docs.split("\n")
    # Look for usage lines in literal blocks (lines that start with myapp after whitespace)
    usage_lines = [line.strip() for line in lines if line.strip().startswith("myapp")]

    # For the build command with required OUTPUT parameter
    build_usage = [line for line in usage_lines if "myapp build" in line]
    assert len(build_usage) > 0, "Should have usage line for build command"
    # Should show OUTPUT explicitly, not hide it in generic [ARGS]
    assert "OUTPUT" in build_usage[0]


def test_generate_rst_docs_usage_with_positional_args():
    """Test RST usage strings correctly show positional arguments."""
    app = App(name="tool", help="A tool")

    @app.command
    def process(input_file: str, output_file: str, verbose: bool = False):
        """Process files.

        Parameters
        ----------
        input_file : str
            Input file path.
        output_file : str
            Output file path.
        verbose : bool
            Verbose mode.
        """
        pass

    docs = app.generate_docs(output_format="rst")

    # Should show the actual parameter names in usage
    assert "tool process" in docs
    # Should have INPUT-FILE and OUTPUT-FILE explicitly listed
    # The key point is that required positional args are shown by name
    assert "INPUT-FILE OUTPUT-FILE" in docs or "INPUT_FILE OUTPUT_FILE" in docs


def test_generate_rst_docs_usage_with_varargs():
    """Test RST usage strings correctly show variable arguments."""
    app = App(name="cmd", help="Command")

    @app.command
    def run(script: str, *args: str):
        """Run a script with arguments.

        Parameters
        ----------
        script : str
            Script to run.
        args : str
            Additional arguments.
        """
        pass

    docs = app.generate_docs(output_format="rst")

    # Should show SCRIPT and [ARGS...] or similar
    assert "cmd run" in docs
    assert "SCRIPT" in docs
    # Variable args are typically shown as [ARGS...] or ARGS...
    assert "[ARGS" in docs or "ARGS" in docs


def test_generate_rst_docs_usage_name_overrides_root_usage():
    """usage_name replaces the app name in the root Usage: line (RST)."""
    app = App(name="cli", help="A CLI")

    @app.default
    def main(name: str = "world"):
        """Greet.

        Parameters
        ----------
        name : str
            Name.
        """
        pass

    actual = app.generate_docs(output_format="rst", usage_name="uv run cli")
    assert "uv run cli" in actual


def test_generate_rst_docs_usage_name_overrides_subcommand_usage():
    """usage_name prefixes every subcommand's Usage: line in RST output."""
    app = App(name="cli", help="A CLI")

    @app.command
    def serve(port: int = 8000):
        """Start server.

        Parameters
        ----------
        port : int
            Port.
        """
        pass

    actual = app.generate_docs(output_format="rst", usage_name="uv run cli")

    # Subcommand anchor/ref still uses the plain app name, not the override —
    # asserted via the explicit RST label rather than a substring match, which
    # would also be satisfied by the override "uv run cli serve" in the Usage
    # block.
    assert ".. _cyclopts-cli-serve:" in actual

    # Usage line for the subcommand shows the override, not the plain app name
    assert "uv run cli serve" in actual


def test_generate_rst_docs_usage_name_empty_drops_root_in_subcommand_usage():
    """usage_name='' drops the root token in subcommand Usage lines, with no stray whitespace."""
    app = App(name="cli", help="A CLI")

    @app.command
    def serve(port: int = 8000):
        """Start server.

        Parameters
        ----------
        port : int
            Port.
        """
        pass

    actual = app.generate_docs(output_format="rst", usage_name="")

    # Find the Usage literal block for the subcommand. RST emits "::" followed
    # by a blank line and 4-space-indented content. Check every indented line
    # inside such blocks.
    lines = actual.splitlines()
    literal_contents: list[str] = []
    i = 0
    while i < len(lines):
        if lines[i].rstrip() == "::":
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
            while i < len(lines) and (lines[i].startswith("    ") or not lines[i].strip()):
                if lines[i].startswith("    "):
                    literal_contents.append(lines[i][4:])
                i += 1
        else:
            i += 1

    subcommand_lines = [line for line in literal_contents if "serve" in line]
    assert subcommand_lines, "expected a subcommand Usage literal line"
    for line in subcommand_lines:
        assert "  " not in line, f"double space in usage line: {line!r}"
        assert not line.startswith(" "), f"leading space in usage line: {line!r}"
        assert "cli serve" not in line, f"root name leaked into usage line: {line!r}"
        assert "serve" in line


def test_generate_rst_docs_usage_name_none_is_default_behavior():
    """Default (None) preserves existing RST output."""
    app = App(name="cli", help="A CLI")

    @app.default
    def main():
        """Entry."""
        pass

    assert app.generate_docs(output_format="rst") == app.generate_docs(output_format="rst", usage_name=None)


def test_generate_rst_docs_no_root_title_renders_default_command_params():
    """Regression for #923.

    The Sphinx directive always renders with ``no_root_title=True``. When the
    root app has a ``default_command`` (registered via ``@app.default``), that
    command's own arguments live in the *root* parameter panel and its
    invocation is the *root* Usage: line -- neither of which is documented
    anywhere else. A title-less root previously suppressed the entire panel body
    and the Usage: line, so a ``@app.default`` app's parameters vanished
    entirely from Sphinx output.
    """
    from cyclopts.docs.rst import generate_rst_docs

    app = App(name="myapp", help="My awesome CLI application")

    @app.default
    def init(path: str = ".", template: str = "default"):
        """Initialize a new project.

        Parameters
        ----------
        path : str
            Directory where the project will be created
        template : str
            Project template to use
        """

    docs = generate_rst_docs(app, no_root_title=True)

    # The root default_command's parameters must be present.
    assert "**Parameters:**" in docs
    assert "``PATH, --path``" in docs
    assert "Directory where the project will be created" in docs
    assert "``TEMPLATE, --template``" in docs
    assert "Project template to use" in docs

    # The root Usage: line (the default command's invocation) must be present.
    assert "myapp [ARGS]" in docs

    # The root title/heading must still be suppressed by no_root_title.
    assert "myapp\n-----" not in docs
    assert "=====\nmyapp\n=====" not in docs


def test_generate_rst_docs_no_root_title_meta_default_renders_params():
    """A root with only a ``meta.default`` (no ``default_command``) still documents its global options.

    The meta app's parameters live in the root parameter panel and are documented
    nowhere else, so they render even though there is no root Usage: line.
    """
    from cyclopts.docs.rst import generate_rst_docs

    app = App(name="myapp", help="Meta root")

    @app.meta.default
    def meta_main(*tokens: str, verbose: bool = False):
        """Meta."""

    @app.command
    def build(source: str):
        """Build the project."""

    docs = generate_rst_docs(app, no_root_title=True)

    assert "``--verbose, --no-verbose``" in docs
    assert "myapp [ARGS]" not in docs
    assert "myapp COMMAND" not in docs
    assert "myapp build" in docs


@pytest.fixture
def preamble_app():
    """An app in which every command and command group has the same description."""
    app = App(name="myapp")
    app.command(db := App(name="db", help="Preamble."))
    db.command(old_db := App(name="old-db", help="Preamble."))
    old_db.command(v_one := App(name="v-one", help="Preamble."))

    @db.command
    def migrate():
        """Preamble."""

    @app.command
    @db.command
    @v_one.command
    def run_it():
        """Preamble."""

    return app


@pytest.mark.parametrize("generate", [generate_markdown_docs, generate_rst_docs])
@pytest.mark.parametrize(
    "command", ["run-it", "run_it", "db.migrate", "db.run-it", "db.run_it", "db.old-db.v-one.run-it"]
)
def test_skip_preamble_skips_single_command_and_its_parents(preamble_app, generate, command):
    docs = generate(preamble_app, commands_filter=[command], skip_preamble=True, generate_toc=False)

    assert "\n\nPreamble." not in docs
    # No usage block.
    assert "```console" not in docs
    assert "::" not in docs


@pytest.mark.parametrize("generate", [generate_markdown_docs, generate_rst_docs])
@pytest.mark.parametrize("command", ["db.migrate", "db.run-it"])
def test_skip_preamble_keeps_preambles_of_several_commands(preamble_app, generate, command):
    docs = generate(preamble_app, commands_filter=[command, "run-it"], skip_preamble=True, generate_toc=False)

    # ``db``, the nested command and ``run-it``.
    assert docs.count("\n\nPreamble.") == 3


@pytest.mark.parametrize("generate", [generate_markdown_docs, generate_rst_docs])
def test_commands_filter_notation_does_not_change_docs(preamble_app, generate):
    assert generate(preamble_app, commands_filter=["run_it"]) == generate(preamble_app, commands_filter=["run-it"])


def test_generate_rst_docs_no_root_title_skip_preamble_hides_root_params():
    """``skip_preamble`` with a command filter must not leak the root default's parameters.

    This is the "one subcommand per page" pattern: only the filtered command's
    content should appear.
    """
    from cyclopts.docs.rst import generate_rst_docs

    app = App(name="myapp", help="My app")

    @app.default
    def init(path: str = "."):
        """Initialize."""

    @app.command
    def build(source: str):
        """Build the project."""

    docs = generate_rst_docs(app, no_root_title=True, commands_filter=["build"], skip_preamble=True)

    assert "``PATH, --path``" not in docs
    assert "My app" not in docs
    assert "``SOURCE, --source``" in docs


def test_generate_rst_docs_no_root_title_command_group_unchanged():
    """A pure command-group root (no default_command) stays title/usage-less.

    Companion to :func:`test_generate_rst_docs_no_root_title_renders_default_command_params`:
    the #923 fix must only add back the *default command's* root panel/usage, not
    introduce a spurious root Usage: line or parameter panel for command groups.
    """
    from cyclopts.docs.rst import generate_rst_docs

    app = App(name="myapp", help="A command group")

    @app.command
    def build(source: str):
        """Build the project."""

    docs = generate_rst_docs(app, no_root_title=True)

    # No root-level parameter panel and no root Usage: line for a command group.
    assert "myapp COMMAND" not in docs
    assert "myapp [ARGS]" not in docs
    # The subcommand is still documented recursively.
    assert "build" in docs
    assert "myapp build" in docs


def test_generate_rst_docs_no_root_title_shared_group_command_not_leaked():
    """Regression for #924.

    ``_assemble_help_panels`` merges command entries into a same-named parameter
    panel and upgrades its format to ``"parameter"``. At a title-less root the
    #923 fix renders root parameter panels, so those merged command entries would
    leak in: rendered as bogus parameters, duplicated by the recursive sections
    below, and bypassing ``exclude_commands``/``commands_filter``. The root
    default's real parameters must still render.
    """
    from typing import Annotated

    from cyclopts import Group, Parameter
    from cyclopts.docs.rst import generate_rst_docs

    shared = Group("Shared")
    app = App(name="myapp")

    @app.default
    def main(alpha: Annotated[str, Parameter(group=shared)] = "x"):
        """Root default."""

    @app.command(group=shared)
    def sub(beta: int = 3):
        """A subcommand."""

    docs = generate_rst_docs(app, no_root_title=True)

    # The root default's own parameter still renders (the #923 fix).
    assert "``ALPHA, --alpha``" in docs
    # The command is documented once, as its own recursive section...
    assert docs.count("``sub``") == 0  # not rendered as a definition-list entry
    assert "\nsub\n" in docs  # rendered as a recursive section header
    assert "myapp sub" in docs

    # ...and ``exclude_commands`` must be honored: no leak through the merged panel.
    excluded = generate_rst_docs(app, no_root_title=True, exclude_commands=["sub"])
    assert "``ALPHA, --alpha``" in excluded
    assert "sub" not in excluded


def test_rst_lists_command_aliases():
    app = App(name="myapp")
    app.command(db := App(name="database", alias="db", help="Database commands."))

    @app.command(alias=["rm", "del"])
    def remove():
        """Remove a file."""

    @db.default
    def db_main():
        """Database commands."""

    @db.command(alias="mv")
    def migrate():
        """Migrate the schema."""

    docs = app.generate_docs(output_format="rst")
    assert "``database (db)``\n    Database commands." in docs
    assert "``remove (rm, del)``\n    Remove a file." in docs
    assert "``migrate (mv)``\n    Migrate the schema." in docs


def test_rst_command_list_description_keeps_markup():
    app = App(name="myapp", help_format="rst")

    @app.command
    def first():
        pass

    @app.command
    def second():
        """Use ``value`` here."""

    docs = app.generate_docs(output_format="rst")
    assert "``first``\n\n``second``\n    Use ``value`` here.\n" in docs
