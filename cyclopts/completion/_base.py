"""Shared shell completion infrastructure.

Provides data extraction, type analysis, and text processing utilities.
"""

import os
import re
import warnings
from enum import Enum
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, get_args, get_origin

from attrs import field

from cyclopts._convert import token_count
from cyclopts.annotations import ITERABLE_TYPES, is_annotated, is_nonetype, is_union, resolve
from cyclopts.argument import Argument, ArgumentCollection
from cyclopts.exceptions import CycloptsError
from cyclopts.field_info import VAR_KEYWORD
from cyclopts.group_extractors import RegisteredCommand, groups_from_app
from cyclopts.utils import frozen, is_class_and_subclass

if TYPE_CHECKING:
    from cyclopts import App
    from cyclopts.command_spec import CommandSpec


class CompletionAction(Enum):
    """Shell-agnostic completion action types."""

    NONE = "none"
    FILES = "files"
    DIRECTORIES = "directories"


@frozen
class CompletionData:
    """Completion data for a command path.

    Attributes
    ----------
    arguments : ArgumentCollection
        Every argument contributing to this path (inherited meta positionals,
        this path's meta launcher, and this path's plain default), flattened.
        Keyword specs and the cyclopts-``run`` path consume the full list.
    commands : list[RegisteredCommand]
        Subcommands registered at this path.
    help_format : str
        Resolved help format for descriptions.
    launcher_arguments : ArgumentCollection
        Arguments contributed by *this path's* meta-app launcher
        (``app.meta.default``). These are consumed before this path's
        subcommand dispatch and therefore shift the subcommand's word slot.
    own_arguments : ArgumentCollection
        Arguments contributed by *this path's* plain ``@app.default``. These
        are alternatives to the subcommand at the same word slot and must
        never shift it.
    help_flags : tuple[str, ...]
        Help flags of the command at this path (dispatch uses the command's own,
        which may differ from the root's).
    version_flags : tuple[str, ...]
        Version flags of the command at this path.
    end_of_options_delimiter : str
        Resolved end-of-options delimiter at this path (``""`` when disabled).
    """

    arguments: "ArgumentCollection"
    commands: list[RegisteredCommand]
    help_format: str
    launcher_arguments: "ArgumentCollection" = field(factory=ArgumentCollection)
    own_arguments: "ArgumentCollection" = field(factory=ArgumentCollection)
    help_flags: tuple[str, ...] = ()
    version_flags: tuple[str, ...] = ()
    end_of_options_delimiter: str = "--"


def visible_commands(app: "App") -> list[RegisteredCommand]:
    """Shown subcommands of ``app`` (lazy specs resolved), in help-panel order."""
    commands = []
    for group, registered_commands in groups_from_app(app, resolve_lazy=True):
        if group.show:
            for registered_command in registered_commands:
                if registered_command.app.show and registered_command not in commands:
                    commands.append(registered_command)
    return commands


def app_description(cmd_app: "App | CommandSpec", help_format: str) -> str:
    """Plain-text short description of a command (not shell-escaped)."""
    from cyclopts.help.help import docstring_parse

    try:
        parsed = docstring_parse(cmd_app.help, "plaintext")
        text = parsed.short_description or ""
    except Exception:
        text = str(cmd_app.help or "")

    return strip_markup(text, format=help_format)


def extract_completion_data(app: "App") -> dict[tuple[str, ...], CompletionData]:
    """Recursively extract completion data for app and all subcommands.

    Parameters
    ----------
    app : App
        The Cyclopts application to extract completion data from.

    Returns
    -------
    dict[tuple[str, ...], CompletionData]
        Mapping from command path tuples to their completion data.
    """
    completion_data: dict[tuple[str, ...], CompletionData] = {}

    def _extract(command_path: tuple[str, ...] = ()):
        """Recursively extract completion data for command and subcommands."""
        try:
            _, execution_path, _ = app.parse_commands(list(command_path))
            command_app = execution_path[-1]
        except (CycloptsError, ValueError, TypeError) as e:
            if os.environ.get("CYCLOPTS_COMPLETION_DEBUG"):
                raise
            warnings.warn(f"Failed to extract completion data for command path {command_path!r}: {e}", stacklevel=2)
            help_format = app.app_stack.resolve("help_format", fallback="markdown")
            completion_data[command_path] = CompletionData(
                arguments=ArgumentCollection(), commands=[], help_format=help_format
            )
            return

        from cyclopts.core import _iter_resolution_argument_collections, _walk_metas

        # Classify each contributing app's arguments by provenance (see
        # ``CompletionData`` for what ``launcher_arguments``/``own_arguments``
        # mean to the shell generators):
        #   * inherited -- an ancestor path's meta launcher; already consumed, skip.
        #   * launcher  -- this path's own meta-app default (``_meta_parent`` set).
        #   * own       -- this path's plain ``@app.default``.
        current = list(_walk_metas(command_app))
        arguments = ArgumentCollection()
        launcher_arguments = ArgumentCollection()
        own_arguments = ArgumentCollection()
        with app.app_stack(execution_path):
            for subapp, app_arguments in _iter_resolution_argument_collections(execution_path, parse_docstring=True):
                # ``**kwargs`` accepts arbitrary option names, so no per-option spec can
                # represent it; its ``--[KEYWORD]`` placeholder name is invalid shell
                # syntax (zsh's ``_arguments`` aborts on it, breaking completion for the
                # entire command).
                # Unparsed arguments (``Parameter(parse=False)``) are never read from the
                # command line, so they are never completed; inspecting their type hint
                # (e.g. via ``is_flag()``) may also fail for values injected at runtime.
                app_arguments = ArgumentCollection(
                    argument
                    for argument in app_arguments
                    if argument.field_info.kind is not VAR_KEYWORD and argument.parse
                )
                arguments.extend(app_arguments)
                if not any(subapp is a for a in current):
                    continue  # inherited (ancestor meta launcher)
                if subapp._meta_parent is not None:
                    launcher_arguments.extend(app_arguments)  # this path's meta launcher
                else:
                    own_arguments.extend(app_arguments)  # plain @app.default
            end_of_options_delimiter = app.app_stack.resolve("end_of_options_delimiter", fallback="--") or ""

        commands = visible_commands(command_app)

        help_format = command_app.app_stack.resolve("help_format", fallback="markdown")

        completion_data[command_path] = CompletionData(
            arguments=arguments,
            commands=commands,
            help_format=help_format,
            launcher_arguments=launcher_arguments,
            own_arguments=own_arguments,
            help_flags=tuple(command_app.help_flags),
            version_flags=tuple(command_app.version_flags),
            end_of_options_delimiter=end_of_options_delimiter,
        )

        for registered_command in commands:
            for cmd_name in registered_command.names:
                if not cmd_name.startswith("-"):
                    _extract(command_path + (cmd_name,))

    _extract()
    return completion_data


def positional_word_count(argument: Argument) -> int:
    """Number of command-line words a positional occupies in a static script.

    Parameters
    ----------
    argument : Argument
        Positional argument to inspect.

    Returns
    -------
    int
        One word per value of a fixed multi-token positional (``tuple[X, Y]``).
        ``1`` for an unbounded positional, and for a union whose members take
        different numbers of words: the parser picks the member from the tokens
        it sees, which a static script cannot know.
    """
    count, consume_all = argument.token_count()
    if consume_all or _is_mixed_arity_union(argument):
        return 1
    return max(count, 1)


def _is_mixed_arity_union(argument: Argument) -> bool:
    hint = resolve(argument.hint)
    if argument.parameter.n_tokens is not None or not is_union(hint):
        return False
    return len({token_count(member)[0] for member in get_args(hint) if not is_nonetype(member)}) > 1


def option_word_count(argument: Argument) -> int:
    """Number of command-line words an option's value occupies in a static script.

    Parameters
    ----------
    argument : Argument
        Keyword argument to inspect.

    Returns
    -------
    int
        ``0`` for a flag. One word per value of a fixed multi-token option
        (``--name V1 V2``). ``1`` where the count depends on what is typed:
        ``consume_multiple``, a pydantic-validated type, and a union whose
        members take different numbers of words.
    """
    if argument.is_flag():
        return 0
    count, consume_all = argument.token_count()
    if consume_all and argument.parameter.consume_multiple:
        return 1
    if argument._use_pydantic_type_adapter or _is_mixed_arity_union(argument):
        return 1
    return max(count, 1)


def option_accepts_json_word(argument: Argument) -> bool:
    """Whether a single JSON word (``{...}`` or ``[...]``) can be an option's whole value.

    Parameters
    ----------
    argument : Argument
        Keyword argument to inspect.

    Returns
    -------
    bool
        True if the parser reads a value word starting with ``{`` or ``[`` as
        JSON for the entire value instead of as its first word.
    """
    return argument._should_attempt_json_dict(["{"]) or argument._should_attempt_json_list(["["])


def multi_word_option_counts(
    completion_data: dict[tuple[str, ...], CompletionData],
) -> dict[str, tuple[int, bool]]:
    """Options whose value spans several words (``--name V1 V2``), by name.

    Parameters
    ----------
    completion_data : dict[tuple[str, ...], CompletionData]
        Extracted completion data for every command path.

    Returns
    -------
    dict[str, tuple[int, bool]]
        Option name to its word count and whether a single JSON word
        (see :func:`option_accepts_json_word`) can stand in for all of them.
        Static scripts walk the command line with one option list for every
        command, so a name that differs between commands (or that is a flag
        in one of them) is left out; those scripts then skip one word.
    """
    counts: dict[str, set[tuple[int, bool]]] = {}
    for data in completion_data.values():
        for argument in data.arguments:
            count = option_word_count(argument)
            json_word = count > 1 and option_accepts_json_word(argument)
            for name in argument.parameter.name or ():
                if name.startswith("-"):
                    counts.setdefault(name, set()).add((count, json_word))
    return {name: next(iter(v)) for name, v in counts.items() if len(v) == 1 and next(iter(v))[0] > 1}


def get_completion_action(type_hint: Any) -> CompletionAction:
    """Get completion action from type hint.

    Parameters
    ----------
    type_hint : Any
        Type annotation.

    Returns
    -------
    CompletionAction
        Completion action for type.
    """
    if is_annotated(type_hint):
        return get_completion_action(get_args(type_hint)[0])

    if is_union(type_hint):
        for arg in get_args(type_hint):
            if arg is not type(None):
                action = get_completion_action(arg)
                if action != CompletionAction.NONE:
                    return action
        return CompletionAction.NONE

    origin = get_origin(type_hint)

    # For collection types, unwrap to get element type
    if is_class_and_subclass(origin, tuple(ITERABLE_TYPES)):
        args = get_args(type_hint)
        if args and len(args) >= 1:
            # list[Path], set[Path], tuple[Path, ...] -> check first arg
            return get_completion_action(args[0])

    target_type = origin or type_hint

    if target_type is os.PathLike or is_class_and_subclass(target_type, PurePath):
        return CompletionAction.FILES

    return CompletionAction.NONE


def clean_choice_text(text: str) -> str:
    """Clean choice text without shell-specific escaping.

    Parameters
    ----------
    text : str
        Raw choice text.

    Returns
    -------
    str
        Cleaned text (not shell-escaped).
    """
    text = re.sub(r"[\x00-\x1f\x7f]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def escape_for_shell_pattern(name: str, chars: str = "*?[]") -> str:
    """Escape glob/pattern characters for shell case patterns.

    Both bash and zsh case patterns treat glob characters as special even inside
    quotes. This function escapes them with backslashes for literal matching.

    Parameters
    ----------
    name : str
        String to escape.
    chars : str
        Characters to escape. Default covers basic glob chars.
        For zsh, also pass "()|" for extended patterns.

    Returns
    -------
    str
        Escaped string safe for shell case patterns.
    """
    # Escape backslashes first to avoid double-escaping
    result = name.replace("\\", "\\\\")
    for char in chars:
        result = result.replace(char, f"\\{char}")
    return result


def strip_markup(text: str, format: str = "markdown", max_length: int = 80) -> str:
    """Strip markup and render to plain text for shell completions.

    Converts formatted text (markdown/RST/rich) to plain text suitable for
    shell completion descriptions. Removes control characters, normalizes
    whitespace, and truncates if needed.

    Parameters
    ----------
    text : str
        Text with markup.
    format : str
        Markup format: "markdown", "rst", "rich", or "plaintext".
    max_length : int
        Maximum length before truncation.

    Returns
    -------
    str
        Plain text (not shell-escaped).
    """
    from cyclopts._markup import extract_text
    from cyclopts.help.inline_text import InlineText

    # rich.Text silently deletes \r \v \f, which would glue the words around them.
    text = re.sub(r"[\r\v\f]", " ", text)
    inline = InlineText.from_format(text, format=format)
    text = extract_text(inline)

    text = re.sub(r"(?!\s)[\x00-\x1f\x7f]", "", text)
    text = re.sub(r"\s+", " ", text).strip()

    if len(text) > max_length:
        text = text[: max_length - 1] + "…"

    return text
