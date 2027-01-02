"""Tests for HTML documentation generation."""

import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from textwrap import dedent
from typing import Annotated

import pytest

from cyclopts import App, Parameter


def test_generate_html_docs_simple_app():
    """Test basic HTML documentation generation for a simple app."""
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

    docs = app.generate_docs(output_format="html")

    # Check HTML structure
    assert "<!DOCTYPE html>" in docs
    assert "<html" in docs
    assert "<head>" in docs
    assert "<title>myapp - CLI Documentation</title>" in docs
    assert "<style>" in docs  # CSS should be embedded
    assert '<body id="top">' in docs

    # Check content is present
    assert "myapp" in docs
    assert "A simple CLI application" in docs
    assert "Usage" in docs

    # Check parameters are documented
    assert "Your name" in docs
    assert "Enable verbose output" in docs


def test_generate_html_docs_with_commands():
    """Test HTML documentation generation with subcommands."""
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

    docs = app.generate_docs(output_format="html")

    # Check main content
    assert "myapp" in docs
    assert "CLI with commands" in docs

    # Check commands are documented
    assert "serve" in docs
    assert "build" in docs
    assert "Start the server" in docs
    assert "Build the project" in docs
    assert "Port number" in docs
    assert "Output directory" in docs


def test_generate_html_docs_with_choices():
    """Test HTML documentation with parameter choices."""
    from enum import Enum

    app = App(name="myapp")

    class Color(Enum):
        RED = "red"
        GREEN = "green"
        BLUE = "blue"

    @app.default
    def main(color: Color = Color.RED):
        """Choose a color."""
        pass

    docs = app.generate_docs(output_format="html")

    # Should show available choices in HTML
    assert "choices:" in docs
    assert "<code>red</code>" in docs
    assert "<code>green</code>" in docs
    assert "<code>blue</code>" in docs


def test_generate_html_docs_write_to_file():
    """Test writing HTML documentation to a file."""
    app = App(name="myapp", help="Test app")

    @app.default
    def main():
        """Main command."""
        pass

    with tempfile.TemporaryDirectory() as tmpdir:
        output_path = Path(tmpdir) / "docs" / "cli.html"

        # Generate HTML docs
        docs = app.generate_docs(output_format="html")

        # Write to file manually
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(docs)

        # Check file was created
        assert output_path.exists()
        content = output_path.read_text()

        # Should be complete HTML document
        assert "<!DOCTYPE html>" in content
        assert "<html" in content
        assert '<h1 class="app-title">myapp</h1>' in content

        # Content should match what we wrote
        assert docs == content


def test_generate_html_docs_format_explicit():
    """Test explicitly generating HTML format."""
    app = App(name="myapp", help="Test app")

    # Test explicitly specifying HTML format
    docs_html = app.generate_docs(output_format="html")
    assert "<!DOCTYPE html>" in docs_html
    assert "<html" in docs_html
    assert '<h1 class="app-title">myapp</h1>' in docs_html


def test_generate_html_docs_with_meta_app():
    """Test HTML documentation generation with meta app."""
    app = App(name="myapp", help="Main application")

    @app.default
    def main(input_file: str):
        """Process a file.

        Parameters
        ----------
        input_file : str
            Input file path.
        """
        pass

    @app.meta.default
    def meta(
        verbose: bool = False,
        config: Annotated[str | None, Parameter(help="Config file")] = None,
    ):
        """Meta app for global options.

        Parameters
        ----------
        verbose : bool
            Enable verbose output.
        config : str
            Configuration file path.
        """
        pass

    docs = app.generate_docs(output_format="html")

    # Check parameters are included
    assert "input" in docs.lower()
    assert "Input file path" in docs
    assert "verbose" in docs.lower()
    assert "Enable verbose output" in docs
    assert "config" in docs.lower()
    assert "Config file" in docs


def test_generate_html_docs_html_escaping():
    """Test that special characters are properly escaped in HTML."""
    app = App(name="myapp", help='Test <script> & "quotes"')

    @app.command
    def test():
        """Command with <b>HTML</b> & special chars."""
        pass

    docs = app.generate_docs(output_format="html")

    # Check that special characters are escaped
    assert "&lt;script&gt;" in docs
    assert "&amp;" in docs
    assert "&quot;quotes&quot;" in docs
    assert "&lt;b&gt;HTML&lt;/b&gt;" in docs

    # Should not contain unescaped HTML
    assert "<script>" not in docs
    assert "<b>HTML</b>" not in docs


def test_generate_html_docs_css_included():
    """Test that CSS styles are included in the HTML output."""
    app = App(name="myapp", help="Test app")

    docs = app.generate_docs(output_format="html")

    # Check that CSS is included
    assert "<style>" in docs
    assert "body {" in docs  # Basic CSS present

    # Check for responsive design
    assert "@media" in docs

    # Check for dark mode support
    assert "prefers-color-scheme: dark" in docs


def test_generate_html_docs_standalone_false():
    """Test generating non-standalone HTML (no <html> wrapper)."""
    from cyclopts.docs.html import generate_html_docs

    app = App(name="myapp", help="Test app")

    @app.default
    def main():
        """Main command."""
        pass

    # Generate non-standalone HTML
    docs = generate_html_docs(app, standalone=False)

    # Should not have HTML document wrapper
    assert "<!DOCTYPE html>" not in docs
    assert "<html" not in docs
    assert "<head>" not in docs
    assert "<body>" not in docs

    # Should still have content
    assert '<div class="cli-documentation">' in docs
    assert '<h1 class="app-title">myapp</h1>' in docs


def test_generate_html_docs_invalid_format():
    """Test that invalid output format raises ValueError."""
    import pytest

    app = App(name="myapp", help="Test app")

    with pytest.raises(ValueError, match='Unsupported format "pdf"'):
        app.generate_docs(output_format="pdf")  # type: ignore[arg-type]

    with pytest.raises(ValueError, match='Unsupported format "latex"'):
        app.generate_docs(output_format="latex")  # type: ignore[arg-type]


def test_generate_html_docs_flatten_commands():
    """Test flatten_commands option for HTML documentation."""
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
    docs_hierarchical = app.generate_docs(output_format="html", flatten_commands=False)

    # Main app should be h1
    assert '<h1 class="app-title">myapp</h1>' in docs_hierarchical
    # Subcommands should be h2
    assert '<h2 id="myapp-sub1" class="command-title">' in docs_hierarchical
    assert '<h2 id="myapp-sub2" class="command-title">' in docs_hierarchical
    # Nested commands should be h3
    assert '<h3 id="myapp-sub1-nested1" class="command-title">' in docs_hierarchical
    assert '<h3 id="myapp-sub1-nested2" class="command-title">' in docs_hierarchical
    assert '<h3 id="myapp-sub2-nested3" class="command-title">' in docs_hierarchical

    # With flatten_commands - all at same level
    docs_flat = app.generate_docs(output_format="html", flatten_commands=True)

    # Main app should be h1
    assert '<h1 class="app-title">myapp</h1>' in docs_flat
    # Subcommands should be h1 (flattened)
    assert '<h1 id="myapp-sub1" class="command-title">' in docs_flat
    assert '<h1 id="myapp-sub2" class="command-title">' in docs_flat
    # Nested commands should also be h1 (flattened)
    assert '<h1 id="myapp-sub1-nested1" class="command-title">' in docs_flat
    assert '<h1 id="myapp-sub1-nested2" class="command-title">' in docs_flat
    assert '<h1 id="myapp-sub2-nested3" class="command-title">' in docs_flat
    # Should NOT have h2 or h3 command headings
    assert '<h2 id="myapp-sub' not in docs_flat
    assert '<h3 id="myapp-sub' not in docs_flat


def test_generate_html_docs_max_heading_level_caps_panel_headings():
    """Panel headings of nested commands are capped at max_heading_level like every other heading."""
    app = App(name="myapp", help="Main app")
    parent = app
    for name in ("a", "b", "c"):
        child = App(name=name, help=f"Command {name}.")
        parent.command(child)
        parent = child

    @parent.default
    def leaf(value: int = 1):
        """Leaf command."""

    docs = app.generate_docs(output_format="html", max_heading_level=2)

    levels = {int(level) for level in re.findall(r"<h(\d+)", docs)}
    assert levels == {1, 2}


def test_generate_html_docs_usage_name_overrides_root_usage():
    """usage_name replaces the app name in the root Usage: line (HTML)."""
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

    actual = app.generate_docs(output_format="html", usage_name="uv run cli")
    assert "uv run cli" in actual


def test_generate_html_docs_usage_name_overrides_subcommand_usage():
    """usage_name prefixes every subcommand's Usage: line in HTML output."""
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

    actual = app.generate_docs(output_format="html", usage_name="uv run cli")
    import re

    usage_blocks = re.findall(r'<pre class="usage">([^<]+)</pre>', actual)
    assert usage_blocks, "expected at least one <pre class='usage'> block"
    for block in usage_blocks:
        assert block.strip().startswith("$ uv run cli"), f"usage block: {block!r}"

    # Section anchors still use the plain app name
    assert 'id="cli-serve"' in actual


def test_generate_html_docs_usage_name_empty_drops_root_in_subcommand_usage():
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

    actual = app.generate_docs(output_format="html", usage_name="")
    import re

    usage_blocks = re.findall(r'<pre class="usage">([^<]+)</pre>', actual)
    assert usage_blocks, "expected at least one <pre class='usage'> block"
    subcommand_blocks = [b for b in usage_blocks if "serve" in b]
    assert subcommand_blocks, "expected a subcommand Usage block"
    for block in subcommand_blocks:
        assert "  " not in block, f"double space in usage block: {block!r}"
        assert not block.startswith(" "), f"leading space in usage block: {block!r}"
        assert "cli serve" not in block, f"root name leaked into usage block: {block!r}"
        assert "serve" in block


def test_generate_html_docs_usage_name_none_is_default_behavior():
    """Default (None) preserves existing HTML output."""
    app = App(name="cli", help="A CLI")

    @app.default
    def main():
        """Entry."""
        pass

    assert app.generate_docs(output_format="html") == app.generate_docs(output_format="html", usage_name=None)


def test_generate_html_docs_unnamed_app_uses_module_name_not_argv(importable_tmp_path, monkeypatch):
    """An unnamed app's HTML docs derive the root name from its module, not sys.argv[0].

    ``App.name`` otherwise falls back to ``Path(sys.argv[0]).name``, which in a
    build/generator context is the generator (``sphinx-build``), not the CLI (#910).
    """
    import sys

    from cyclopts.docs.html import generate_html_docs
    from cyclopts.utils import import_app

    # Simulate a build where sys.argv[0] is the generator, not the CLI.
    monkeypatch.setattr(sys, "argv", ["/usr/bin/sphinx-build", *sys.argv[1:]])

    module_file = importable_tmp_path / "htmltool.py"
    module_file.write_text(
        dedent(
            """\
            from cyclopts import App

            app = App(help="My tool.")

            @app.command
            def serve(port: int = 8000):
                '''Start the server.'''
                pass
            """
        )
    )

    app = import_app("htmltool:app")
    docs = generate_html_docs(app)
    assert "sphinx-build" not in docs  # not in title, anchors, or the Usage line
    assert '<h1 class="app-title">htmltool</h1>' in docs
    assert 'id="htmltool-serve"' in docs


def test_generate_html_docs_links_match_ids_with_spaced_app_name():
    app = App(name="My Tool")
    files = App(name="files", help="File operations.")
    app.command(files)

    @files.command
    def cp(src: str):
        """Copy a file."""

    docs = app.generate_docs(output_format="html")

    ids = set(re.findall(r'id="([^"]+)"', docs))
    hrefs = set(re.findall(r'href="#([^"]+)"', docs))
    assert hrefs <= ids
    assert "my-tool-files" in ids
    assert "my-tool-files-cp" in ids
    assert not any(" " in i for i in ids)


def _parsed_ids_and_hrefs(docs: str) -> tuple[set[str], set[str]]:
    ids, hrefs = set(), set()

    class Collector(HTMLParser):
        def handle_starttag(self, tag, attrs):
            for key, value in attrs:
                if key == "id" and value is not None:
                    ids.add(value)
                elif key == "href" and value is not None and value.startswith("#"):
                    hrefs.add(value[1:])

    Collector().feed(docs)
    return ids, hrefs


def _app_with_files_cp(name: str) -> App:
    app = App(name=name)
    files = App(name="files", help="File operations.")
    app.command(files)

    @files.command
    def cp(src: str):
        """Copy a file."""

    return app


@pytest.mark.parametrize("name", ["My\tTool", "My Tool", "My \t Tool"])
def test_generate_html_docs_anchor_ids_have_no_whitespace(name):
    docs = _app_with_files_cp(name).generate_docs(output_format="html")

    ids, hrefs = _parsed_ids_and_hrefs(docs)
    assert hrefs <= ids
    assert "my-tool-files" in ids
    assert "my-tool-files-cp" in ids
    assert not any(re.search(r"\s", i) for i in ids)


def test_generate_html_docs_anchor_attributes_escaped():
    docs = _app_with_files_cp('a"b<c').generate_docs(output_format="html")

    assert 'id="a"b' not in docs
    assert 'href="#a"b' not in docs
    ids, hrefs = _parsed_ids_and_hrefs(docs)
    assert hrefs <= ids
    assert {'a"b<c-files', 'a"b<c-files-cp'} <= ids


def test_generate_html_docs_non_recursive_toc_links_match_ids():
    app = App(name="t")
    s = App(name="s")
    app.command(s)

    @s.command
    def c():
        """Do c."""

    docs = app.generate_docs(output_format="html", recursive=False)

    ids = set(re.findall(r'id="([^"]+)"', docs))
    hrefs = set(re.findall(r'href="#([^"]+)"', docs))
    assert hrefs <= ids
    assert 'href="#t-s"' in docs


def test_generate_html_docs_include_hidden_omits_builtin_flags():
    app = App(name="t", version="1.0")
    sub = App(name="sub")
    app.command(sub)

    @sub.command
    def bar():
        """Bar it."""

    docs = app.generate_docs(output_format="html", include_hidden=True)

    ids = set(re.findall(r'id="([^"]+)"', docs))
    hrefs = set(re.findall(r'href="#([^"]+)"', docs))
    assert hrefs <= ids
    assert "<code>--help</code>" not in docs
    assert "<code>--version</code>" not in docs


def test_generate_html_docs_colliding_anchor_ids_are_unique():
    app = App(name="myapp")
    files = App(name="files", help="File operations.")
    app.command(files)

    @files.command
    def cp(src: str):
        """Copy a file."""

    @app.command(name="files-cp")
    def files_cp(src: str):
        """Copy files."""

    @app.command(name="Build")
    def build_upper():
        """Build upper."""

    @app.command(name="build")
    def build_lower():
        """Build lower."""

    docs = app.generate_docs(output_format="html")

    sections = re.findall(r'id="([^"]+)" class="command-title"><code>([^<]+)</code>', docs)
    ids = [section_id for section_id, _ in sections]
    assert len(ids) == len(set(ids))
    title_by_id = dict(sections)
    assert set(title_by_id.values()) == {
        "myapp files",
        "myapp files cp",
        "myapp files-cp",
        "myapp Build",
        "myapp build",
    }

    links = re.findall(r'<a href="#([^"]+)"><code>([^<]+)</code></a>', docs)
    assert links
    for href, name in links:
        assert title_by_id[href].split()[-1] == name

    toc = docs.split('<div class="table-of-contents">', 1)[1].split("</div>", 1)[0]
    assert sorted(re.findall(r'href="#([^"]+)"', toc)) == sorted(ids)


def test_generate_html_docs_suffixed_anchor_ids_do_not_collide():
    app = App(name="myapp")

    @app.command(name="build_1")
    def build_one():
        """Build one."""

    @app.command(name="build")
    def build_lower():
        """Build lower."""

    @app.command(name="Build")
    def build_upper():
        """Build upper."""

    docs = app.generate_docs(output_format="html")

    ids = re.findall(r'id="([^"]+)" class="command-title"', docs)
    assert len(ids) == 3
    assert len(ids) == len(set(ids))
    hrefs = set(re.findall(r'href="#([^"]+)"', docs)) - {"top"}
    assert hrefs == set(ids)


@pytest.mark.parametrize("long_name", ["check", "--check"])
def test_generate_html_docs_short_alias_before_long_name(long_name):
    """Command lists show long names first, but sections are named after the first registered name."""
    app = App(name="myapp")
    files = App(name=("-f", "files"), help="File operations.")
    app.command(files)

    @app.command(name=("-c", long_name))
    @files.command(name=("-c", long_name))
    def check():
        """Run checks."""

    docs = app.generate_docs(output_format="html")

    title_by_id = dict(re.findall(r'id="([^"]+)" class="command-title"><code>([^<]+)</code>', docs))
    assert sorted(title_by_id.values()) == ["myapp -c", "myapp -f", "myapp -f -c"]

    links = re.findall(r'<strong><a href="#([^"]+)"><code>([^<]+)</code></a> \(([^)]+)\)</strong>', docs)
    assert sorted((title_by_id[href], name, alias) for href, name, alias in links) == [
        ("myapp -c", long_name, "-c"),
        ("myapp -f", "files", "-f"),
        ("myapp -f -c", long_name, "-c"),
    ]


def test_generate_html_docs_meta_app_commands_are_listed_without_link():
    """A command without a section of its own is listed as plain text."""
    app = App(name="myapp")

    @app.command
    def foo():
        """Foo it."""

    @app.meta.command
    def info():
        """Show info."""

    @app.meta.default
    def launcher(*tokens: str):
        pass

    docs = app.generate_docs(output_format="html")

    assert '<li><strong><a href="#myapp-foo"><code>foo</code></a></strong>: Foo it.</li>' in docs
    assert "<li><strong><code>info</code></strong>: Show info.</li>" in docs


def test_generate_html_docs_explicit_root_command_chain():
    from cyclopts.docs.html import generate_html_docs

    app = App(name="myapp")

    @app.command
    def foo():
        """Foo it."""

    docs = generate_html_docs(app, command_chain=["myapp"])

    assert 'id="myapp" class="command-title"' in docs
    assert 'id="myapp-foo" class="command-title"' in docs


def test_generate_html_docs_non_recursive_ids_ignore_unrendered_sections():
    app = App(name="myapp")
    files = App(name="files")
    app.command(files)

    @files.command
    def cp():
        """Copy."""

    @app.command(name="files-cp")
    def files_cp():
        """Copy files."""

    docs = app.generate_docs(output_format="html", recursive=False)

    assert 'id="myapp-files-cp" class="command-title"><code>myapp files-cp</code>' in docs
    ids = set(re.findall(r'id="([^"]+)"', docs))
    hrefs = set(re.findall(r'href="#([^"]+)"', docs)) - {"top"}
    assert hrefs <= ids


def test_generate_html_docs_non_recursive_does_not_import_nested_lazy_commands():
    from cyclopts.command_spec import CommandSpec

    app = App(name="myapp")
    files = App(name="files")
    app.command(files)
    files.command("cyclopts_nonexistent_module_for_docs_test:func", name="lazy")

    docs = app.generate_docs(output_format="html", recursive=False)

    assert 'id="myapp-files"' in docs
    spec = files._commands["lazy"]
    assert isinstance(spec, CommandSpec)
    assert not spec.is_resolved


def test_generate_html_docs_toc_heading_follows_heading_level():
    """The Table of Contents heading sits one level below the title, capped at max_heading_level."""
    app = App(name="myapp", help="Main app")
    app.command(App(name="db", help="Database commands"))

    docs = app.generate_docs(output_format="html", heading_level=3)
    assert "<h4>Table of Contents</h4>" in docs

    docs = app.generate_docs(output_format="html", heading_level=3, max_heading_level=3)
    assert "<h3>Table of Contents</h3>" in docs


def test_generate_html_docs_no_empty_toc_without_subcommands():
    """Single-command apps omit the TOC."""
    app = App(name="demo")

    @app.default
    def main(x: int):
        """Main command."""

    docs = app.generate_docs(output_format="html")
    assert '<div class="table-of-contents">' not in docs

    rst_docs = app.generate_docs(output_format="rst")
    assert ".. contents:: Table of Contents" not in rst_docs


def test_generate_html_docs_no_empty_nested_ul_in_toc():
    """Leaf commands and commands with only hidden children do not emit empty nested <ul> elements."""
    app = App(name="demo")
    sub = App(name="sub", help="Sub app")

    @sub.command(show=False)
    def secret():
        """Hidden command."""

    @app.command
    def leaf():
        """Leaf command."""

    app.command(sub)

    docs = app.generate_docs(output_format="html", include_hidden=False)
    toc = docs.split('<div class="table-of-contents">', 1)[1].split("</div>", 1)[0]
    assert "<ul>\n      </ul>" not in toc
    assert "<ul>\n    </ul>" not in toc
    assert toc.count("<ul>") == 1


def test_generate_docs_no_empty_toc_with_only_hidden_commands():
    """Apps whose only commands are hidden omit the TOC when include_hidden=False."""
    app = App(name="demo")

    @app.command(show=False)
    def secret():
        """Hidden command."""

    html_docs = app.generate_docs(output_format="html", include_hidden=False)
    assert '<div class="table-of-contents">' not in html_docs

    rst_docs = app.generate_docs(output_format="rst", include_hidden=False)
    assert ".. contents:: Table of Contents" not in rst_docs


def test_generate_html_docs_app_title_escaped():
    """The root app name is escaped in the page heading, like every other heading."""
    app = App(name="R&D <tool>", help="My tool.")

    docs = app.generate_docs(output_format="html")

    assert '<h1 class="app-title">R&amp;D &lt;tool&gt;</h1>' in docs
    assert "<tool>" not in docs
