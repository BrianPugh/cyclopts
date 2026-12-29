"""Zsh completion script generator.

Generates static zsh completion scripts using the compsys framework.
No runtime Python dependency.
"""

import re
from textwrap import dedent
from textwrap import indent as textwrap_indent
from typing import TYPE_CHECKING

from cyclopts.completion._base import (
    CompletionAction,
    CompletionData,
    app_description,
    clean_choice_text,
    escape_for_shell_pattern,
    extract_completion_data,
    get_completion_action,
    multi_word_option_counts,
    option_word_count,
    positional_word_count,
    strip_markup,
)

if TYPE_CHECKING:
    from cyclopts import App
    from cyclopts.argument import Argument, ArgumentCollection
    from cyclopts.command_spec import CommandSpec


def _is_variadic(arg: "Argument") -> bool:
    """Whether ``arg`` consumes an unbounded number of words positionally.

    Covers both ``*args`` var-positionals and collection-typed positionals
    (``list[X]``, ``set[X]``, ``tuple[X, ...]``, ...), which zsh must model with
    a single rest-arg (``*:``) spec rather than a numbered position. A
    fixed-length ``tuple[X, Y]`` is not variadic; see :func:`_word_count`.

    Parameters
    ----------
    arg : Argument
        Argument to inspect.

    Returns
    -------
    bool
        True if the argument is variadic/iterable.
    """
    return arg.is_var_positional() or arg.token_count()[1]


def _word_count(arg: "Argument") -> int:
    """Number of numbered word slots ``arg`` occupies positionally.

    A fixed multi-token positional (``tuple[X, Y]``) takes one slot per value.
    A variadic positional counts as one; slots after it are not deterministic.
    """
    return 1 if _is_variadic(arg) else positional_word_count(arg)


def _word_slots(positional_args: list["Argument"]) -> dict[int, int]:
    """Map each positional's ``id`` to the 0-based word slot of its first value.

    Parameters
    ----------
    positional_args : list[Argument]
        Every positional of one provenance group, hidden ones included, since
        a hidden positional still occupies its words on the command line.

    Returns
    -------
    dict[int, int]
        ``id(argument)`` to its first word slot: its index, shifted by the extra
        words of the multi-token positionals before it.
    """
    slots: dict[int, int] = {}
    extra = 0
    for arg in sorted(positional_args, key=lambda a: a.index or 0):
        slots[id(arg)] = (arg.index or 0) + extra
        extra += _word_count(arg) - 1
    return slots


def _choose_rest_arg(positional_args: list["Argument"]) -> "Argument | None":
    """Pick the single positional that becomes zsh's rest-arg (``*:``) spec.

    zsh's ``_arguments`` errors with "doubled rest argument definition" if more
    than one ``*:`` spec is present, so multiple variadic positionals (e.g.
    several ``list[X]`` defaults) must collapse to one. A true var-positional
    (``*args``) is preferred; otherwise the first iterable wins. The others
    remain reachable via their ``--name`` keyword specs emitted elsewhere.

    Returns ``None`` when there is no variadic positional.
    """
    variadic_args = [arg for arg in positional_args if _is_variadic(arg)]
    var_positional = next((a for a in variadic_args if a.is_var_positional()), None)
    if var_positional is not None:
        return var_positional
    return variadic_args[0] if variadic_args else None


def generate_completion_script(app: "App", prog_name: str) -> str:
    """Generate zsh completion script.

    Parameters
    ----------
    app : App
        The Cyclopts application to generate completion for.
    prog_name : str
        Program name (alphanumeric with hyphens/underscores).

    Returns
    -------
    str
        Complete zsh completion script.

    Raises
    ------
    ValueError
        If prog_name contains invalid characters.
    """
    if not prog_name or not re.match(r"^[a-zA-Z0-9_-]+$", prog_name):
        raise ValueError(f"Invalid prog_name: {prog_name!r}. Must be alphanumeric with hyphens/underscores.")

    completion_data = extract_completion_data(app)

    # Namespace the function (and the install file) as ``_cyclopts_<prog>`` so
    # that command names which happen to match a zsh completion helper —
    # ``files``, ``directories``, ``describe``, etc. — don't shadow the builtin
    # when compinit autoloads our script. Plain ``_<prog>`` would otherwise
    # recurse on internal ``_files`` / ``_directories`` calls.
    lines = [
        f"#compdef {prog_name}",
        "",
        f"_cyclopts_{prog_name}() {{",
        "  local line state",
        "",
    ]

    # The shared runtime-completion helper is only needed when some argument
    # carries a ``Parameter.completer``. Define it as a nested function at the top
    # of the body so it is guaranteed in scope by the time any ``_arguments`` spec
    # references it as an action (an autoloaded ``#compdef`` function is
    # re-invoked after self-redefinition, so a *sibling* top-level function is not
    # reliably defined on that first call — a nested one always is).
    if any(
        argument.parameter.completer is not None for data in completion_data.values() for argument in data.arguments
    ):
        # Snapshot the *full* command line before ``_arguments`` rebases ``$words``
        # for subcommand frames (``*::arg:->args`` re-slices it), so the helper can
        # forward the whole path to ``__complete`` regardless of nesting depth.
        # ``local`` is dynamically scoped, so the nested helper sees it when
        # ``_arguments`` calls it within this frame.
        # Snapshot ``$CURRENT`` alongside it: the cursor's index in the full line.
        # ``_arguments`` rebases both ``$words`` and ``$CURRENT`` inside subcommand
        # frames, so the helper must slice the snapshot by the *snapshot's* cursor
        # index (captured here in the top-level frame), not the rebased one.
        lines.append('  local -a _cyc_words=("${words[@]}")')
        lines.append("  local _cyc_current=$CURRENT")
        lines.extend(f"  {line}" if line else "" for line in _generate_dynamic_helper(prog_name))

    lines.extend(_generate_json_value_padding(completion_data))

    lines.extend(
        _generate_completion_for_path(
            completion_data,
            (),
            prog_name=prog_name,
            help_flags=tuple(app.help_flags) if app.help_flags else (),
            version_flags=tuple(app.version_flags) if app.version_flags else (),
        )
    )

    lines.extend(
        [
            "}",
            "",
        ]
    )

    return "\n".join(lines) + "\n"


def _generate_json_value_padding(completion_data: dict[tuple[str, ...], CompletionData]) -> list[str]:
    """Emit code that pads a one-word JSON value out to its option's word count.

    An option spec declares one ``:message:action`` per value word, but some
    of those options also accept their whole value as a single JSON word.
    ``_arguments`` can't pick a spec per occurrence, so before it runs, every
    JSON value word before the cursor is followed by empty placeholder words
    that fill the option's remaining value slots.

    Parameters
    ----------
    completion_data : dict[tuple[str, ...], CompletionData]
        Extracted completion data.

    Returns
    -------
    list[str]
        Zsh code lines (empty if no option accepts a JSON word).
    """
    by_padding: dict[int, list[str]] = {}
    for name, (count, json_word) in sorted(multi_word_option_counts(completion_data).items()):
        if json_word:
            by_padding.setdefault(count - 1, []).append(name)
    if not by_padding:
        return []

    lines = [
        "  local -i _cyc_i",
        "  for (( _cyc_i = 2; _cyc_i + 1 < CURRENT; _cyc_i++ )); do",
        "    case $words[_cyc_i+1] in",
        r"      ([{[]*|[\"\'][{[]*) ;;",
        "      (*) continue ;;",
        "    esac",
        "    case $words[_cyc_i] in",
    ]
    for padding, names in sorted(by_padding.items()):
        placeholders = " ".join(["''"] * padding)
        lines.append(f"      ({'|'.join(names)})")
        lines.append(f"        words[_cyc_i+2,_cyc_i+1]=({placeholders})")
        lines.append(f"        (( CURRENT += {padding} ))")
        lines.append("        ;;")
    lines.extend(["    esac", "  done", ""])
    return lines


def _generate_run_command_completion(
    arguments: "ArgumentCollection",
    indent_str: str,
    prog_name: str,
) -> list[str]:
    """Generate dynamic completion for the 'run' command.

    Parameters
    ----------
    arguments : ArgumentCollection
        Arguments for run command.
    indent_str : str
        Indentation string.
    prog_name : str
        Program name.

    Returns
    -------
    list[str]
        Zsh completion code lines.
    """
    template = dedent(f"""\
        local script_path
        local -a completions
        local -a remaining_words

        # If completing first argument (the script path), suggest files
        if [[ $CURRENT -eq 2 ]]; then
          _files
          return
        fi

        # Get absolute path to the script file
        script_path=${{words[2]}}
        script_path=${{script_path:a}}
        if [[ -f $script_path ]]; then
          remaining_words=(${{words[3,-1]}})
          local result
          local cmd

          if command -v {prog_name} &>/dev/null; then
            cmd="{prog_name}"
          else
            return
          fi
          # Call back into cyclopts to get dynamic completions from the script
          result=$($cmd _complete run "$script_path" "${{remaining_words[@]}}" 2>/dev/null)
          if [[ -n $result ]]; then
            # Parse and display completion results
            completions=()
            while IFS= read -r line; do
              completions+=($line)
            done <<< $result
            _describe 'command' completions
          fi
        fi""")

    indented = textwrap_indent(template, indent_str)
    return [line.rstrip() for line in indented.split("\n")]


def _generate_nested_positional_specs(
    positional_args: list["Argument"],
    help_format: str,
    slots: dict[int, int],
    offset: int = 0,
    prog_name: str = "",
) -> list[str]:
    """Generate positional argument specs for nested command context.

    In nested contexts (after *::arg:->args), word indexing is shifted:
    - words[1] = subcommand name
    - words[2] = first positional argument
    - words[3] = second positional argument, etc.

    Parameters
    ----------
    positional_args : list[Argument]
        Positional arguments to generate specs for.
    help_format : str
        Help text format.
    slots : dict[int, int]
        First word slot of each argument, from :func:`_word_slots`.
    offset : int
        Number of preceding positional slots to skip (e.g. fixed launcher
        positionals that come before these arguments on the command line).

    Returns
    -------
    list[str]
        List of zsh positional argument specs.
    """
    # Emit fixed positionals first (each at its word slot ``+ 1 + offset``), then
    # at most one rest-arg (``*:``) spec -- ``_generate_positional_spec`` computes
    # both forms from the argument itself.
    specs = [
        spec
        for arg in positional_args
        if not _is_variadic(arg)
        for spec in _generate_positional_spec(arg, help_format, slots, offset=offset, prog_name=prog_name)
    ]

    chosen = _choose_rest_arg(positional_args)
    if chosen is not None:
        specs.extend(_generate_positional_spec(chosen, help_format, slots, offset=offset, prog_name=prog_name))

    return specs


def _completer_action_fn(prog_name: str) -> str:
    """Name of the shared runtime-completion helper function for this script."""
    return f"_cyclopts_{prog_name}_complete"


def _generate_dynamic_helper(prog_name: str) -> list[str]:
    """Emit the shared zsh helper that fetches ``__complete`` candidates at TAB time.

    Referenced as the ``action`` of any completer-backed ``_arguments`` spec.
    Feeds the ``value<TAB>description`` lines to ``compadd`` with a parallel
    display array — not ``_describe``, which a ``format ''`` style can suppress.
    """
    fn = _completer_action_fn(prog_name)
    return [
        f"{fn}() {{",
        "  local -a _cyc_lines _cyc_vals _cyc_disp",
        "  local _cyc_line _cyc_cmd _cyc_val _cyc_desc",
        # Use the snapshot, not live ``$words``: ``_arguments`` rebases ``$words``
        # inside subcommand frames (``*::arg:->args``), so ``words[1]`` is the
        # *subcommand* name there — if that name happens to match a PATH
        # executable (env, git, test, ...), that binary would be exec'd instead.
        # ``$+commands`` only knows PATH lookups, so also accept a path-form
        # invocation (``./prog``, ``/abs/prog``) before falling back to the name.
        '  _cyc_cmd="${_cyc_words[1]}"',
        f'  (( $+commands[$_cyc_cmd] )) || [[ -x "$_cyc_cmd" ]] || _cyc_cmd="{prog_name}"',
        # Slice ``[2, _cyc_current]`` — the words after the program name up to and
        # including the word under the cursor. Dropping anything past the cursor
        # (a mid-line TAB) means the engine treats the cursor's word as the
        # incomplete one, matching bash's ``${COMP_WORDS[@]:1:COMP_CWORD}`` slice.
        '  _cyc_lines=("${(@f)$($_cyc_cmd __complete "${(@)_cyc_words[2,_cyc_current]}" 2>/dev/null)}")',
        '  for _cyc_line in "${_cyc_lines[@]}"; do',
        '    [[ -z "$_cyc_line" ]] && continue',
        # ``\x1fbegin`` opens the record stream: drop anything printed before it
        # (import-time output from the program). Other \x1f lines are reserved
        # global control directives, not candidates; skip them (forward-compat).
        "    [[ \"$_cyc_line\" == $'\\x1f'begin ]] && { _cyc_vals=(); _cyc_disp=(); continue; }",
        "    [[ \"$_cyc_line\" == $'\\x1f'* ]] && continue",
        # Each line is a tab-delimited record: value<TAB>description<TAB>reserved...
        # Read exactly value + description and ignore any trailing fields, so a
        # later cyclopts can append per-candidate fields (e.g. no-space, style)
        # without this script folding them into the description.
        "    _cyc_val=\"${_cyc_line%%$'\\t'*}\"",
        '    _cyc_vals+=("$_cyc_val")',
        "    if [[ \"$_cyc_line\" == *$'\\t'* ]]; then",
        "      _cyc_desc=\"${_cyc_line#*$'\\t'}\"",
        "      _cyc_desc=\"${_cyc_desc%%$'\\t'*}\"",
        '      _cyc_disp+=("${_cyc_val} -- ${_cyc_desc}")',
        "    else",
        '      _cyc_disp+=("$_cyc_val")',
        "    fi",
        "  done",
        "  (( ${#_cyc_vals} )) && compadd -d _cyc_disp -a _cyc_vals",
        "}",
        "",
    ]


def _generate_describe_completion(
    argument: "Argument",
    help_format: str,
    indent_str: str,
    prog_name: str = "",
) -> list[str]:
    """Generate _describe-based completion for a single positional argument.

    Parameters
    ----------
    argument : Argument
        Argument to generate completion for.
    help_format : str
        Help text format.
    indent_str : str
        Indentation string.
    prog_name : str
        Program name; enables the runtime helper for a completer-backed argument.

    Returns
    -------
    list[str]
        Zsh completion code lines.
    """
    lines = []
    desc = _get_description_from_argument(argument, help_format)

    # Check for choices (Literal/Enum types)
    choices = argument.get_choices(force=True)
    if argument.parameter.completer is not None and prog_name:
        lines.append(f"{indent_str}{_completer_action_fn(prog_name)}")
    elif choices:
        # Generate choices array with descriptions
        escaped_choices = [_escape_completion_choice(clean_choice_text(c)) for c in choices]
        lines.append(f"{indent_str}local -a choices")
        lines.append(f"{indent_str}choices=(")
        for choice in escaped_choices:
            lines.append(f"{indent_str}  '{choice}:{desc}'")
        lines.append(f"{indent_str})")
        lines.append(f"{indent_str}_describe 'argument' choices")
    else:
        # Use completion action (files, directories, or nothing)
        action = get_completion_action(argument.hint)
        if action == CompletionAction.FILES:
            lines.append(f"{indent_str}_files")
        elif action == CompletionAction.DIRECTORIES:
            lines.append(f"{indent_str}_directories")
        # For other types, provide no completion

    return lines


def _generate_root_positional_specs(
    positional_args: list["Argument"],
    help_format: str,
    slots: dict[int, int],
    offset: int = 0,
    prog_name: str = "",
) -> list[str]:
    """Generate positional specs for the root (non-nested) command context.

    Unlike the nested helper, at the root ``_arguments`` sees the real
    command line, so positions are the word slot ``+ 1`` (plus ``offset``). Only
    one rest-arg (``*:``) spec is allowed, so multiple iterable positionals
    collapse to the first (var-positional preferred); the others remain
    reachable via their ``--name`` keyword specs.

    Parameters
    ----------
    positional_args : list[Argument]
        Positional arguments to generate specs for.
    help_format : str
        Help text format.
    slots : dict[int, int]
        First word slot of each argument, from :func:`_word_slots`.
    offset : int
        Number of preceding positional slots to skip.

    Returns
    -------
    list[str]
        List of zsh positional argument specs.
    """
    specs: list[str] = []
    chosen_rest = _choose_rest_arg(positional_args)
    for argument in positional_args:
        # Keep only the one chosen rest-arg; drop every other variadic positional.
        if _is_variadic(argument) and argument is not chosen_rest:
            continue
        specs.extend(_generate_positional_spec(argument, help_format, slots, offset=offset, prog_name=prog_name))
    return specs


def _generate_positional_specs(
    positional_args: list["Argument"],
    command_path: tuple[str, ...],
    help_format: str,
    slots: dict[int, int],
    offset: int = 0,
    prog_name: str = "",
) -> list[str]:
    """Dispatch positional-spec generation to the root or nested helper."""
    if not positional_args:
        return []
    generate = _generate_nested_positional_specs if command_path else _generate_root_positional_specs
    return generate(positional_args, help_format, slots, offset=offset, prog_name=prog_name)


def _cap_rest_specs(specs: list[str]) -> list[str]:
    """Drop every rest-arg (``*:``) spec after the first.

    zsh's ``_arguments`` errors with "doubled rest argument definition" if more
    than one ``*:`` spec is present. When positional specs from two provenance
    groups (launcher + own) are concatenated, each group may contribute a rest
    spec; keep only the first.
    """
    result: list[str] = []
    seen_rest = False
    for spec in specs:
        # Specs are quoted (``'...'`` or ``"..."``); a rest spec's body is ``*:``.
        if spec[1:].startswith("*:"):
            if seen_rest:
                continue
            seen_rest = True
        result.append(spec)
    return result


def _generate_completion_for_path(
    completion_data: dict[tuple[str, ...], CompletionData],
    command_path: tuple[str, ...],
    indent: int = 2,
    prog_name: str = "cyclopts",
    help_flags: tuple[str, ...] = (),
    version_flags: tuple[str, ...] = (),
) -> list[str]:
    """Generate completion code for a specific command path.

    Parameters
    ----------
    completion_data : dict
        Extracted completion data.
    command_path : tuple[str, ...]
        Command path.
    indent : int
        Indentation level.
    prog_name : str
        Program name.
    help_flags : tuple[str, ...]
        Help flags.
    version_flags : tuple[str, ...]
        Version flags.

    Returns
    -------
    list[str]
        Zsh code lines.
    """
    data = completion_data[command_path]
    commands = data.commands
    arguments = data.arguments
    indent_str = " " * indent
    lines = []

    if command_path == ("run",) and prog_name == "cyclopts":
        lines.extend(_generate_run_command_completion(arguments, indent_str, prog_name))
        return lines

    args_specs = []
    positional_specs = []

    # Positional arguments, split by provenance (see ``CompletionData`` for what
    # each group means): launcher positionals shift the subcommand's word slot,
    # own positionals never do. Inherited (ancestor-meta) positionals are in
    # neither group -- consumed before this path's command name, so no slot here.
    launcher_positionals = sorted(
        (arg for arg in data.launcher_arguments if arg.index is not None),
        key=lambda a: a.index or 0,
    )
    own_positionals = sorted(
        (arg for arg in data.own_arguments if arg.index is not None and arg.show),
        key=lambda a: a.index or 0,
    )
    # Fixed (non-variadic) launcher positionals each consume a known number of
    # words. Count them regardless of ``show`` -- a hidden fixed positional still
    # occupies its words on the command line (so it still shifts the subcommand).
    fixed_launcher = [arg for arg in launcher_positionals if not _is_variadic(arg)]
    fixed_launcher_words = sum(_word_count(arg) for arg in fixed_launcher)
    slots = _word_slots(launcher_positionals)
    slots.update(_word_slots([arg for arg in data.own_arguments if arg.index is not None]))

    keyword_args = [arg for arg in arguments if not arg.is_positional_only() and arg.show]

    # Generate keyword argument specs
    for argument in keyword_args:
        specs = _generate_keyword_specs(argument, data.help_format, prog_name=prog_name)
        args_specs.extend(specs)

    # A hidden option (e.g. the parent of ``--name.field`` options) still takes
    # its value words; a leading ``!`` lets ``_arguments`` skip them without
    # offering the option.
    for argument in arguments:
        if argument.show or not argument.parse or argument.is_positional_only() or not argument.parameter.name:
            continue
        for spec in _generate_keyword_specs(argument, data.help_format, prog_name=prog_name):
            args_specs.append(f"{spec[0]}!{spec[1:]}")

    # Check for flag commands (commands that look like options)
    flag_command_names = set()
    for registered_command in commands:
        if any(name.startswith("-") for name in registered_command.names):
            specs = _generate_keyword_specs_for_command(
                registered_command.names, registered_command.app, data.help_format
            )
            args_specs.extend(specs)
            flag_command_names.update(registered_command.names)

    # Add help and version flags to all command paths (if not already added as flag commands)
    for flag in help_flags:
        if flag.startswith("-") and flag not in flag_command_names:
            spec = f"'{flag}[Display this message and exit.]'"
            args_specs.append(spec)

    for flag in version_flags:
        if flag.startswith("-") and flag not in flag_command_names:
            spec = f"'{flag}[Display application version.]'"
            args_specs.append(spec)

    has_non_flag_commands = any(
        not cmd_name.startswith("-") for registered_command in commands for cmd_name in registered_command.names
    )

    # Positional specs and the subcommand's word slot.
    command_position = 1
    # A default command's positionals compete with the subcommands for the first
    # word; a word there that isn't a subcommand goes to the default command.
    shares_first_slot = (
        has_non_flag_commands
        and not launcher_positionals
        and bool(own_positionals)
        and (own_positionals[0].index == 0 or _is_variadic(own_positionals[0]))
    )
    if has_non_flag_commands:
        # The subcommand slot shifts past the fixed launcher positionals only
        # when every one of them is required (occupies a definite word) and
        # they form a contiguous prefix (indices 0..k-1) -- a variadic
        # positional interleaved among them would consume an unbounded number
        # of words, making every later slot non-deterministic.
        # Required positional-or-keyword args count the same as positional-only
        # here: the dominant launcher usage is positional (``prog 5 sub``); the
        # ``--opt value`` form would offset the slot -- an accepted trade-off.
        contiguous_prefix = [arg.index for arg in fixed_launcher] == list(range(len(fixed_launcher)))
        shift_deterministic = contiguous_prefix and all(arg.required for arg in fixed_launcher)
        if shift_deterministic and fixed_launcher:
            # ``contiguous_prefix`` guarantees indices are exactly ``0..k-1``, so
            # the subcommand sits one slot past the last launcher positional's words.
            command_position = fixed_launcher_words + 1
            # Emit specs for the *shown* fixed launcher positionals only.
            shown_launcher = [arg for arg in fixed_launcher if arg.show]
            positional_specs = _generate_positional_specs(
                shown_launcher, command_path, data.help_format, slots, prog_name=prog_name
            )
        # Non-deterministic shift (some fixed launcher positional is optional)
        # or no launcher positionals: ``command_position`` stays 1 and own
        # positionals get no specs -- they are alternatives to the subcommand
        # at the same slot (pre-PR rule).
    else:
        # No subcommands: launcher and own positionals both complete. Own
        # slots are offset past the fixed launcher positionals that precede
        # them on the command line. A single rest-arg (``*:``) cap holds across
        # both groups combined.
        launcher_shown = [arg for arg in launcher_positionals if arg.show]
        positional_specs = _generate_positional_specs(
            launcher_shown, command_path, data.help_format, slots, prog_name=prog_name
        )
        positional_specs += _generate_positional_specs(
            own_positionals, command_path, data.help_format, slots, offset=fixed_launcher_words, prog_name=prog_name
        )
        positional_specs = _cap_rest_specs(positional_specs)

    if positional_specs:
        # Add positionals BEFORE options to prioritize them in completion
        args_specs = positional_specs + args_specs

    keyword_specs = list(args_specs)
    if has_non_flag_commands:
        args_specs.append(f"'{command_position}: :->cmds'")
        args_specs.append("'*::arg:->args'")

    # Eq-form pre-pass: zsh's ``_arguments`` only handles ``--opt=value``
    # value-completion when the spec name carries an ``=`` suffix, which
    # also forces ``=`` insertion on name TAB. We want the natural
    # ``--opt `` (trailing space) name TAB *and* ``--opt=value<TAB>``
    # value completion. Achieved with a pre-pass that intercepts
    # ``--opt=...`` patterns before ``_arguments`` runs and dispatches to
    # the same value action with the ``--opt=`` prefix consumed via
    # ``compset -P``. ``Parameter(requires_equals=True)`` already emits the
    # eq spec directly, so those options are skipped here.
    eq_prepass = _generate_eq_form_prepass(keyword_args, indent_str, prog_name=prog_name)
    lines.extend(eq_prepass)

    if args_specs:
        c_flag = "-C " if has_non_flag_commands else ""
        lines.append(f"{indent_str}_arguments {c_flag}\\")
        for spec in args_specs[:-1]:
            lines.append(f"{indent_str}  {spec} \\")
        lines.append(f"{indent_str}  {args_specs[-1]}")
        lines.append("")

    if has_non_flag_commands:
        lines.append(f"{indent_str}case $state in")
        lines.append(f"{indent_str}  cmds)")

        cmd_list = []
        for registered_command in commands:
            for cmd_name in registered_command.names:
                if not cmd_name.startswith("-"):
                    desc = _safe_get_description_from_app(registered_command.app, data.help_format)
                    escaped_cmd_name = _escape_completion_choice(cmd_name)
                    cmd_list.append(f"'{escaped_cmd_name}:{desc}'")

        lines.append(f"{indent_str}    local -a commands")
        lines.append(f"{indent_str}    commands=(")
        for cmd in cmd_list:
            lines.append(f"{indent_str}      {cmd}")
        lines.append(f"{indent_str}    )")
        lines.append(f"{indent_str}    _describe -t commands 'command' commands")
        if shares_first_slot:
            lines.extend(
                _generate_describe_completion(own_positionals[0], data.help_format, f"{indent_str}    ", prog_name)
            )
        lines.append(f"{indent_str}    ;;")

        lines.append(f"{indent_str}  args)")
        # Normalize the ``$words`` frame so the subcommand sits at ``$words[1]``.
        # When ``command_position > 1`` the fixed launcher positionals occupy
        # ``$words[1..k]`` here (standard zsh precommand idiom); dropping them
        # lets the recursively-inlined child code use its own command name at
        # ``$words[1]`` and its own ``pos = 1 + slot`` positions, unchanged at
        # any nesting depth.
        k = command_position - 1
        if k >= 1:
            lines.append(f"{indent_str}    shift {k} words")
            lines.append(f"{indent_str}    (( CURRENT -= {k} ))")
        lines.append(f"{indent_str}    case $words[1] in")

        for registered_command in commands:
            for cmd_name in registered_command.names:
                if cmd_name.startswith("-"):
                    continue

                sub_path = command_path + (cmd_name,)
                if sub_path in completion_data:
                    escaped_case_name = _escape_command_name_for_case(cmd_name)
                    lines.append(f"{indent_str}      {escaped_case_name})")
                    sub_lines = _generate_completion_for_path(
                        completion_data, sub_path, indent + 8, prog_name, help_flags, version_flags
                    )
                    lines.extend(sub_lines)
                    lines.append(f"{indent_str}        ;;")

        if shares_first_slot:
            # ``$words[1]`` is the default command's first word here, so
            # ``_arguments`` position N is its word slot N; slot 0 is dropped.
            later_specs = _generate_nested_positional_specs(
                own_positionals, data.help_format, slots, offset=-1, prog_name=prog_name
            )
            fallback_specs = later_specs + keyword_specs
            lines.append(f"{indent_str}      *)")
            lines.extend(_generate_eq_form_prepass(keyword_args, f"{indent_str}        ", prog_name=prog_name))
            if fallback_specs:
                lines.append(f"{indent_str}        _arguments \\")
                for spec in fallback_specs[:-1]:
                    lines.append(f"{indent_str}          {spec} \\")
                lines.append(f"{indent_str}          {fallback_specs[-1]}")
            lines.append(f"{indent_str}        ;;")

        lines.append(f"{indent_str}    esac")
        lines.append(f"{indent_str}    ;;")
        lines.append(f"{indent_str}esac")

    return lines


def _shell_single_quote(s: str) -> str:
    r"""Wrap ``s`` in POSIX-safe single quotes for embedding as a shell argument.

    The only character that can't appear inside a single-quoted shell string
    is ``'`` itself, which is handled with the ``'\''`` end-and-restart
    trick. Everything else (spaces, parens, ``$``, backticks, etc.) is
    literal — no backslash-escaping is needed, and adding any would just
    surface as visible backslashes in the resulting argument.
    """
    return "'" + s.replace("'", "'\\''") + "'"


def _escape_completion_choice(choice: str) -> str:
    """Escape a choice value for embedding in a single-quoted shell context.

    Used for ``_describe`` array elements (``'value:desc'``) where the only
    parser the value passes through is the array-element parser, not the
    ``_arguments`` choice-list eval. Choice should already be cleaned via
    ``clean_choice_text()``.

    Parameters
    ----------
    choice : str
        Cleaned choice value.

    Returns
    -------
    str
        Escaped choice value safe for zsh completion.
    """
    choice = choice.replace("\\", "\\\\")
    choice = choice.replace("'", r"'\''")
    choice = choice.replace("`", "\\`")
    choice = choice.replace("$", "\\$")
    choice = choice.replace('"', '\\"')
    choice = choice.replace(" ", "\\ ")
    choice = choice.replace("(", "\\(")
    choice = choice.replace(")", "\\)")
    choice = choice.replace("[", "\\[")
    choice = choice.replace("]", "\\]")
    choice = choice.replace(";", "\\;")
    choice = choice.replace("|", "\\|")
    choice = choice.replace("&", "\\&")
    choice = choice.replace(":", "\\:")
    return choice


def _escape_choice_for_dq_spec(value: str) -> str:
    r"""Escape a choice value for ``_arguments``' parenthesized choice list.

    The value passes through *two* parsers:

    1. zsh's outer double-quoted-string parser, which interprets ``\``,
       ``"``, ``$`` and backtick.
    2. ``_arguments``' choice-list parser, which whitespace-tokenizes and
       reads ``\X`` as a literal X.

    A literal ``'`` cannot be embedded in a single-quoted spec string
    (``'\''`` ends/restarts the quoting and the parser then sees an
    unbalanced ``'``), so choice-bearing specs are emitted with a *double*-
    quoted outer string and routed through this helper.
    """
    # Layer 1: choice-list parser escapes. The parser eval-style processes
    # each token, so every character that is not plainly literal (whitespace,
    # quotes, ``$``, backtick, glob/brace/comment/redirection characters, and
    # backslash itself) is backslash-escaped. ``$`` and backtick must be
    # escaped here even though they're DQ-specials too — DQ stripping happens
    # *first* and would otherwise leave them bare for the parser.
    s = re.sub(r"([^\w\-.,/+@%])", r"\\\1", value)
    # Layer 2: outer double-quote escapes. Re-escape backslashes (preserves
    # all the layer-1 ones) and re-escape DQ-specials so each one survives
    # to the choice-list parser as ``\X``.
    s = s.replace("\\", "\\\\")
    s = s.replace('"', '\\"')
    s = s.replace("$", "\\$")
    s = s.replace("`", "\\`")
    return s


def _escape_zsh_description_dq(text: str) -> str:
    r"""Escape a description for embedding in a double-quoted spec string.

    Same as ``_escape_zsh_description`` but skips the ``'`` -> ``'\\''``
    substitution (``'`` is literal in a double-quoted context), and doubles
    backslashes twice: once for the quotes and once for ``_arguments``.
    """
    text = text.replace("\\", "\\\\\\\\")
    text = text.replace("`", "\\`")
    text = text.replace("$", "\\$")
    text = text.replace('"', '\\"')
    text = text.replace(":", r"\:")
    text = text.replace("[", r"\[")
    text = text.replace("]", r"\]")
    return text


def _escape_command_name_for_case(name: str) -> str:
    """Escape special characters in command name for zsh case patterns.

    In zsh case patterns, glob characters need to be escaped to match literally.
    Colons also need escaping because zsh's completion system may treat them
    specially when populating the $words array after _describe completion.

    Parameters
    ----------
    name : str
        Command name.

    Returns
    -------
    str
        Escaped command name safe for zsh case patterns.
    """
    # zsh case patterns have more special chars than bash: includes ()|
    # Colons (:) also need escaping for completion $words matching (issue #715)
    return escape_for_shell_pattern(name, chars="*?[]()|:")


def _escape_zsh_description(text: str) -> str:
    """Escape special characters in description text for zsh.

    Parameters
    ----------
    text : str
        Cleaned description text.

    Returns
    -------
    str
        Escaped description safe for zsh completion.
    """
    text = text.replace("\\", "\\\\")
    text = text.replace("`", "\\`")
    text = text.replace("$", "\\$")
    text = text.replace('"', '\\"')
    text = text.replace("'", r"'\''")
    text = text.replace(":", r"\:")
    text = text.replace("[", r"\[")
    text = text.replace("]", r"\]")
    return text


def _generate_eq_form_prepass(keyword_args: list, indent_str: str, prog_name: str = "") -> list[str]:
    """Emit a ``--opt=value`` pattern dispatcher to run before ``_arguments``.

    For each keyword argument with a long name and a value action, emits a
    ``--opt=*)`` case branch that strips the ``--opt=`` prefix via
    ``compset -P`` and then dispatches to the value action (choice list,
    ``_files``, or ``_directories``). The natural-TAB experience on the
    option *name* is preserved by leaving the underlying ``_arguments``
    spec without an ``=`` suffix; this pre-pass only catches the user
    explicitly typing the eq form.

    Skipped for arguments whose ``Parameter.requires_equals`` is True —
    those already emit the ``=`` spec, which handles eq-form completion
    via ``_arguments``.

    Parameters
    ----------
    keyword_args : list
        Keyword argument objects from ArgumentCollection (already filtered
        to ``arg.show``).
    indent_str : str
        Leading indentation.

    Returns
    -------
    list[str]
        Zsh code lines (empty if no eligible options).
    """
    cases: list[tuple[str, str]] = []  # (option_name, completion_action_lines)
    for argument in keyword_args:
        if argument.is_flag() or argument._is_flag_composite or argument.parameter.requires_equals:
            continue
        long_names = [name for name in (argument.parameter.name or []) if name.startswith("--")]
        if not long_names:
            continue

        choices = argument.get_choices(force=True)
        if argument.parameter.completer is not None and prog_name:
            action_line = _completer_action_fn(prog_name)
        elif choices:
            # ``compadd`` adds its arguments verbatim — no inner parser to
            # interpret backslash escapes — so we use POSIX single-quoting
            # rather than ``_escape_completion_choice`` (which is built for
            # ``_describe``'s inner parser).
            quoted = [_shell_single_quote(clean_choice_text(c)) for c in choices]
            action_line = "compadd -- " + " ".join(quoted)
        else:
            action = get_completion_action(argument.hint)
            zsh_action = _map_completion_action_to_zsh(action)
            if zsh_action == "_files":
                action_line = "_files"
            elif zsh_action == "_directories":
                action_line = "_directories"
            else:
                continue  # Nothing to dispatch to.

        for name in long_names:
            cases.append((name, action_line))

    if not cases:
        return []

    lines = [
        f"{indent_str}case ${{words[CURRENT]}} in",
    ]
    for opt_name, action_line in cases:
        lines.append(f"{indent_str}  {opt_name}=*)")
        lines.append(f"{indent_str}    compset -P '{opt_name}='")
        lines.append(f"{indent_str}    {action_line}")
        lines.append(f"{indent_str}    return")
        lines.append(f"{indent_str}    ;;")
    lines.append(f"{indent_str}esac")
    return lines


def _generate_keyword_specs(argument: "Argument", help_format: str, prog_name: str = "") -> list[str]:
    """Generate zsh _arguments specs for a keyword argument.

    Parameters
    ----------
    argument : Argument
        Argument object from ArgumentCollection.
    help_format : str
        Help text format.

    Returns
    -------
    list[str]
        List of zsh argument specs.
    """
    specs = []
    flag = argument.is_flag() or argument._is_flag_composite

    # Determine completion action. When choices are present we emit the spec
    # in a *double-quoted* outer string so a literal ``'`` inside a choice
    # can be backslash-escaped (single-quoted specs can't carry a literal
    # ``'`` past the inner ``_arguments`` choice-list eval).
    action = ""
    has_choices = False
    choices = argument.get_choices(force=True)
    if argument.parameter.completer is not None and prog_name and not flag:
        # Dynamic value completion: dispatch to the shared runtime helper. A
        # bool flag consumes no value, so a completer on it stays inert — the
        # spec must remain a flag (bash/fish/the runtime engine agree).
        action = _completer_action_fn(prog_name)
    elif choices:
        has_choices = True
        escaped_choices = [_escape_choice_for_dq_spec(clean_choice_text(c)) for c in choices]
        choices_str = " ".join(escaped_choices)
        action = f"({choices_str})"
        flag = False
    else:
        action = _map_completion_action_to_zsh(get_completion_action(argument.hint))

    desc = (
        _escape_zsh_description_dq(_description_text(argument, help_format))
        if has_choices
        else _get_description_from_argument(argument, help_format)
    )

    quote = '"' if has_choices else "'"

    # Generate specs for positive names (from parameter.name).
    #
    # For options that take a value, prefix the spec with ``*`` so
    # ``_arguments`` allows the option to repeat (matches bash's behavior
    # and is required for collection-typed options like ``list[Path]`` where
    # ``--file a --file b`` is the natural usage). Bool flags stay
    # non-repeating per zsh convention.
    #
    # The ``=`` suffix on the option-name spec controls how ``_arguments``
    # completes the option *name*: with ``=`` it inserts ``--opt=`` (no
    # trailing space); without it, ``--opt`` plus a space, which most users
    # prefer. So by default (``requires_equals=False``) we emit the plain
    # spec for the natural space-form name TAB. ``--opt=value<TAB>`` value
    # completion still works: it is driven by the eq-form pre-pass
    # (``_generate_eq_form_prepass`` above), not by this spec. When the parser
    # *requires* the eq form (``requires_equals=True``) we emit the ``=`` spec
    # so name TAB mirrors what the parser accepts (and the pre-pass skips those
    # options, since ``_arguments`` then handles their eq-form value completion
    # natively). Bash is unaffected: its eq-form completion is driven by
    # ``_value_prev`` hopping over the ``=`` token, not by the spec.
    requires_eq = bool(argument.parameter.requires_equals)
    # An option "takes a value" iff it isn't a bool flag — independent of whether
    # zsh has a completion *action* for the value. Collection-typed options like
    # ``list[int]`` have no action (``get_completion_action`` only knows FILES /
    # DIRECTORIES) but still need ``*`` so ``_arguments`` allows repetition.
    takes_value = not flag
    # One ``:message:action`` per value word. An action of a single space shows
    # the message without offering completions.
    word_count = option_word_count(argument) if takes_value else 0
    for name in argument.parameter.name:  # pyright: ignore[reportOptionalIterable]
        if not name.startswith("-"):
            continue
        accepts_eq = requires_eq and name.startswith("--") and takes_value
        spec_name = f"{name}=" if accepts_eq else name
        repeat_prefix = "*" if takes_value else ""
        message = name.lstrip("-")
        if flag and not action:
            spec = f"{quote}{repeat_prefix}{spec_name}[{desc}]{quote}"
        elif word_count > 1 and not accepts_eq:
            value_specs = f":{message}:{action or ' '}" * word_count
            spec = f"{quote}{repeat_prefix}{spec_name}[{desc}]{value_specs}{quote}"
        elif action:
            spec = f"{quote}{repeat_prefix}{spec_name}[{desc}]:{message}:{action}{quote}"
        else:
            spec = f"{quote}{repeat_prefix}{spec_name}[{desc}]:{message}{quote}"
        specs.append(spec)

    # Generate specs for negative names (always flags, consume no tokens).
    # No choice action, so single-quoted is fine and keeps the description
    # escaping consistent with the other flag specs.
    desc_sq = _get_description_from_argument(argument, help_format)
    for name in argument.negatives:
        if not name.startswith("-"):
            continue
        spec = f"'{name}[{desc_sq}]'"
        specs.append(spec)

    return specs


def _generate_positional_spec(
    argument: "Argument", help_format: str, slots: dict[int, int], offset: int = 0, prog_name: str = ""
) -> list[str]:
    """Generate zsh _arguments specs for a positional argument.

    Parameters
    ----------
    argument : Argument
        Positional argument object.
    help_format : str
        Help text format.
    slots : dict[int, int]
        First word slot of each argument, from :func:`_word_slots`.
    offset : int
        Number of preceding positional slots to skip.

    Returns
    -------
    list[str]
        One rest-arg spec for a variadic positional; otherwise one numbered spec
        per word the argument occupies, leaving out positions before the first word.
    """
    # Check for choices first (Literal/Enum types). Choice-bearing specs use
    # double-quoted outer to allow embedding a literal ``'`` in a choice.
    choices = argument.get_choices(force=True)
    if argument.parameter.completer is not None and prog_name:
        # Dynamic value completion: dispatch to the shared runtime helper.
        action = _completer_action_fn(prog_name)
        desc = _get_description_from_argument(argument, help_format)
        quote = "'"
    elif choices:
        escaped_choices = [_escape_choice_for_dq_spec(clean_choice_text(c)) for c in choices]
        choices_str = " ".join(escaped_choices)
        action = f"({choices_str})"
        desc = _escape_zsh_description_dq(_description_text(argument, help_format))
        quote = '"'
    else:
        action = _map_completion_action_to_zsh(get_completion_action(argument.hint))
        desc = _get_description_from_argument(argument, help_format)
        quote = "'"

    if _is_variadic(argument):
        # Variadic positional (*args) or collection type (list[X], set[X], etc.)
        return [f"{quote}*:{desc}:{action}{quote}" if action else f"{quote}*:{desc}{quote}"]

    # Regular positional - zsh uses 1-based indexing
    if argument.index is None:
        raise ValueError(f"Positional-only argument {argument.names} missing index")
    first = slots[id(argument)] + 1 + offset
    return [
        f"{quote}{pos}:{desc}:{action}{quote}" if action else f"{quote}{pos}:{desc}{quote}"
        for pos in range(first, first + _word_count(argument))
        if pos >= 1
    ]


def _generate_keyword_specs_for_command(
    names: tuple[str, ...], cmd_app: "App | CommandSpec", help_format: str
) -> list[str]:
    """Generate zsh _arguments specs for a command that looks like a flag.

    Parameters
    ----------
    names : tuple[str, ...]
        Registered names for the command.
    cmd_app : App | CommandSpec
        Command app or spec.
    help_format : str
        Help text format.

    Returns
    -------
    list[str]
        List of zsh argument specs.
    """
    specs = []
    desc = _safe_get_description_from_app(cmd_app, help_format)

    for name in names:
        if name.startswith("-"):
            spec = f"'{name}[{desc}]'"
            specs.append(spec)

    return specs


def _map_completion_action_to_zsh(action: CompletionAction) -> str:
    """Map shell-agnostic completion action to zsh-specific completion command.

    Parameters
    ----------
    action : CompletionAction
        Shell-agnostic completion action.

    Returns
    -------
    str
        Zsh completion command (e.g., "_files", "_directories", or "").
    """
    if action == CompletionAction.FILES:
        return "_files"
    elif action == CompletionAction.DIRECTORIES:
        return "_directories"
    return ""


def _get_description_from_argument(argument: "Argument", help_format: str) -> str:
    """Extract plain text description from Argument, escaping zsh special chars.

    Parameters
    ----------
    argument : Argument
        Argument object with parameter help text.
    help_format : str
        Help text format.

    Returns
    -------
    str
        Escaped plain text description (truncated to 80 chars).
        Falls back to argument name if help text is empty, since zsh _arguments
        requires a non-empty description for positional specs to work correctly.
    """
    return _escape_zsh_description(_description_text(argument, help_format))


def _description_text(argument: "Argument", help_format: str) -> str:
    """Plain-text description for an argument with the empty-help fallback."""
    text = strip_markup(argument.parameter.help or "", format=help_format)
    if not text:
        # Use primary argument name as fallback - zsh _arguments requires non-empty
        # description for positional specs to provide completions
        text = argument.names[0] if argument.names else "argument"
    return text


def _safe_get_description_from_app(cmd_app: "App | CommandSpec", help_format: str) -> str:
    """Extract plain text description from App, escaping zsh special chars.

    Parameters
    ----------
    cmd_app : App | CommandSpec
        Command app or spec with help text.
    help_format : str
        Help text format.

    Returns
    -------
    str
        Escaped plain text description (truncated to 80 chars).
    """
    return _escape_zsh_description(app_description(cmd_app, help_format))
