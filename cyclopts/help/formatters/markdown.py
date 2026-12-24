"""Markdown documentation formatter."""

import io
import re
from typing import TYPE_CHECKING, Any, Optional

from cyclopts._markup import extract_text

if TYPE_CHECKING:
    from rich.console import Console, ConsoleOptions

    from cyclopts.help import HelpEntry, HelpPanel


# Characters that start inline markup (emphasis, code spans, links). ``_`` only
# acts as emphasis next to a non-alphanumeric character, so underscores between
# letters/digits (e.g. ``MY_APP_VAR``) are left alone, while ``__main__`` is
# fully escaped. ``<``, ``>`` and ``&`` are written as HTML
# entities instead: CommonMark and Python-Markdown (used by MkDocs) both decode
# entities, but Python-Markdown does not treat ``\<`` as an escape.
_MARKDOWN_INLINE_SPECIAL = re.compile(r"[\\`*\[\]]|(?<![^\W_])_|_(?![^\W_])")
_HTML_ENTITIES = {"&": "&amp;", "<": "&lt;", ">": "&gt;"}


def _escape_markdown_inline(text: str) -> str:
    """Escape characters that markdown would interpret as inline markup or raw HTML."""
    text = re.sub(r"[&<>]", lambda m: _HTML_ENTITIES[m.group(0)], text)
    return _MARKDOWN_INLINE_SPECIAL.sub(lambda m: "\\" + m.group(0), text)


class MarkdownFormatter:
    """Markdown documentation formatter.

    Parameters
    ----------
    heading_level : int
        Starting heading level for panels (default: 2).
        E.g., 2 produces "## Commands", 3 produces "### Commands".
    table_style : str
        Style for parameter/command tables: "table" or "list" (default: "table").
    include_hidden : bool
        Include hidden commands/parameters in documentation (default: False).
    """

    def __init__(
        self,
        heading_level: int = 2,
        table_style: str = "table",
        include_hidden: bool = False,
    ):
        self.heading_level = heading_level
        self.table_style = table_style
        self.include_hidden = include_hidden
        self._output = io.StringIO()

    def reset(self) -> None:
        """Reset the internal output buffer."""
        self._output = io.StringIO()

    def get_output(self) -> str:
        """Get the accumulated markdown output.

        Returns
        -------
        str
            The markdown documentation string.
        """
        return self._output.getvalue()

    def __call__(
        self,
        console: Optional["Console"],
        options: Optional["ConsoleOptions"],
        panel: "HelpPanel",
    ) -> None:
        """Format and render a help panel as markdown.

        Parameters
        ----------
        console : Optional[Console]
            Console for rendering (used for extracting plain text).
        options : Optional[ConsoleOptions]
            Console rendering options (unused for markdown).
        panel : HelpPanel
            Help panel to render.
        """
        if not panel.entries:
            return

        if panel.title:
            title_text = extract_text(panel.title, console)
            heading = "#" * self.heading_level
            self._output.write(f"{heading} {title_text}\n\n")

        if panel.description:
            desc_text = extract_text(panel.description, console)
            if desc_text:
                self._output.write(f"{desc_text}\n\n")

        if panel.format == "command":
            self._format_command_panel(panel.entries, console)
        elif panel.format == "parameter":
            self._format_parameter_panel(panel.entries, console)

        self._output.write("\n")

    def _format_command_panel(self, entries: list["HelpEntry"], console: Optional["Console"]) -> None:
        """Format command entries as markdown.

        Parameters
        ----------
        entries : list[HelpEntry]
            Command entries to format.
        console : Optional[Console]
            Console for text extraction.
        """
        # Always use list style for Typer-like output
        for entry in entries:
            if names := entry.all_options:
                # Use first name as primary, show aliases in parentheses
                primary_name, aliases = names[0], names[1:]
                if aliases:
                    name_display = f"{primary_name} ({', '.join(aliases)})"
                else:
                    name_display = primary_name
                desc = extract_text(entry.description, console, preserve_markup=True)

                if desc:
                    self._output.write(f"* `{name_display}`: {desc}")
                else:
                    self._output.write(f"* `{name_display}`:")

                self._output.write("\n")

    def _format_parameter_panel(self, entries: list["HelpEntry"], console: Optional["Console"]) -> None:
        """Format parameter entries as markdown in Typer style.

        Parameters
        ----------
        entries : list[HelpEntry]
            Parameter entries to format.
        console : Optional[Console]
            Console for text extraction.
        """
        # Always use list style for Typer-like output
        for entry in entries:
            if entry.display_labels:
                name_str = ", ".join(entry.display_labels_with_metavar)

                # Start the entry (no type display). No trailing space after the
                # colon; each following piece (description/metadata) supplies its
                # own single leading space so there is never trailing whitespace
                # or multiple spaces after the colon (see #887).
                self._output.write(f"* `{name_str}`:")

                # Add description with proper indentation for nested content
                desc = extract_text(entry.description, console, preserve_markup=True)
                if desc:
                    import re

                    # Split into lines and indent continuation lines to nest under the bullet
                    lines = desc.split("\n")
                    self._output.write(" " + lines[0])  # First line on same line as bullet

                    # Track what type of list context we're in for proper nesting
                    in_numbered_list = False

                    for line in lines[1:]:
                        if not line.strip():
                            self._output.write("\n")
                        else:
                            stripped = line.lstrip()
                            existing_indent = len(line) - len(stripped)

                            # Check if this line starts a numbered list
                            if re.match(r"^\d+\.", stripped):
                                in_numbered_list = True
                                # Numbered lists need 4 spaces base indentation minimum
                                indent = max(existing_indent + 4, 4)
                            # Check if this is a bullet under a numbered list
                            elif re.match(r"^\-", stripped) and in_numbered_list:
                                # Bullets nested under numbered items need extra indentation
                                # At least 10 spaces (4 base + 3 for "N. " + 3 more for nesting)
                                indent = max(existing_indent + 4, 10)
                            elif re.match(r"^\-", stripped):
                                # Top-level bullets just need base indentation
                                indent = max(existing_indent + 4, 4)
                            else:
                                # Regular content preserves relative indentation
                                indent = existing_indent + 4

                            self._output.write("\n" + " " * indent + stripped)

                # Add metadata in brackets
                # Handle required separately for bold formatting
                metadata = []
                if entry.choices:
                    choices_str = ", ".join(_escape_markdown_inline(c) for c in entry.choices)
                    metadata.append(f"choices: {choices_str}")

                if entry.env_var:
                    env_str = ", ".join(_escape_markdown_inline(e) for e in entry.env_var)
                    metadata.append(f"env: {env_str}")

                if entry.default is not None:
                    default_str = _escape_markdown_inline(extract_text(entry.default, console))
                    metadata.append(f"default: {default_str}")

                # Write required in bold and separate brackets first
                if entry.required:
                    self._output.write(" **[required]**")

                # Write each metadata item in its own brackets with italics
                for item in metadata:
                    self._output.write(f" *[{item}]*")

                self._output.write("\n")

    def render_usage(
        self,
        console: Optional["Console"],
        options: Optional["ConsoleOptions"],
        usage: Any,
    ) -> None:
        """Render the usage line as markdown.

        Parameters
        ----------
        console : Optional[Console]
            Console for text extraction.
        options : Optional[ConsoleOptions]
            Console rendering options (unused).
        usage : Any
            The usage line content.
        """
        if usage:
            usage_text = extract_text(usage, console)
            if usage_text:
                # Add "Usage:" prefix if not already present (for custom usage strings)
                if not usage_text.strip().startswith("Usage:"):
                    self._output.write(f"```\nUsage: {usage_text}\n```\n\n")
                else:
                    self._output.write(f"```\n{usage_text}\n```\n\n")

    def render_description(
        self,
        console: Optional["Console"],
        options: Optional["ConsoleOptions"],
        description: Any,
    ) -> None:
        """Render the description as markdown.

        Parameters
        ----------
        console : Optional[Console]
            Console for text extraction.
        options : Optional[ConsoleOptions]
            Console rendering options (unused).
        description : Any
            The description content.
        """
        if description:
            desc_text = extract_text(description, console)
            if desc_text:
                self._output.write(f"{desc_text}\n\n")
