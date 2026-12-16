"""Tests for dynamic (Python-invoked) shell completion.

These exercise the shell-agnostic engine (``compute_completions``) and the
reserved ``__complete`` command routing, without spawning a real shell.
"""

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import pytest

from cyclopts import App, Parameter
from cyclopts.completion._engine import Completion, CompletionContext, compute_completions, normalize_completions
from cyclopts.utils import UNSET


def _records(captured_out: str) -> list[str]:
    r"""Candidate lines from ``__complete`` stdout, after the ``\x1fbegin`` start marker."""
    lines = captured_out.rstrip("\n").splitlines()
    return lines[lines.index("\x1fbegin") + 1 :]


@pytest.fixture
def users():
    return ["alice", "bob", "carol"]


@pytest.fixture
def app(users):
    app = App(name="myapp", result_action="return_value")

    def complete_user(ctx):
        return [u for u in users if u.startswith(ctx.incomplete)]

    def complete_env(ctx):
        return [("dev", "Development"), ("prod", "Production")]

    @app.command
    def deploy(
        service: Annotated[str, Parameter(completer=complete_env)],
        *,
        user: Annotated[str, Parameter(completer=complete_user)] = "",
        verbose: bool = False,
    ):
        pass

    return app


def _values(completions):
    return [c.value for c in completions]


def test_option_value_completion_empty(app, users):
    """``deploy --user <TAB>`` offers every candidate."""
    result = compute_completions(app, ["deploy", "--user", ""])
    assert _values(result) == users


def test_option_value_completion_prefix(app):
    """``ctx.incomplete`` is available so the callback can filter."""
    result = compute_completions(app, ["deploy", "--user", "a"])
    assert _values(result) == ["alice"]


def test_positional_value_completion_with_descriptions(app):
    """First positional slot uses its completer, preserving descriptions."""
    result = compute_completions(app, ["deploy", ""])
    assert result == [Completion("dev", "Development"), Completion("prod", "Production")]


def test_positional_completion_after_flag(app):
    """A boolean flag consumes no value, so the positional slot is unshifted."""
    result = compute_completions(app, ["deploy", "--verbose", ""])
    assert _values(result) == ["dev", "prod"]


def test_option_value_completion_after_positional(app):
    """An option value is completed even after a positional has been supplied."""
    result = compute_completions(app, ["deploy", "web", "--user", "b"])
    assert _values(result) == ["bob"]


def test_flag_option_does_not_trigger_value_completion(app):
    """The token following a flag is NOT that flag's value."""
    # ``--verbose`` is a flag; the next slot is the positional ``service``.
    result = compute_completions(app, ["deploy", "--verbose", "d"])
    assert _values(result) == ["dev", "prod"]


def test_unknown_command_returns_empty(app):
    result = compute_completions(app, ["does-not-exist", ""])
    assert result == []


def test_option_name_completion_is_not_dynamic(app):
    """Completing an option *name* (``--u``) is the static script's job, not ours."""
    result = compute_completions(app, ["deploy", "--u"])
    assert result == []


def test_argument_with_no_completer_returns_empty():
    app = App(name="myapp")

    @app.command
    def greet(name: str):
        pass

    assert compute_completions(app, ["greet", ""]) == []


def test_root_default_command_completion(users):
    app = App(name="myapp")

    def complete_user(ctx):
        return [u for u in users if u.startswith(ctx.incomplete)]

    @app.default
    def main(*, user: Annotated[str, Parameter(completer=complete_user)] = ""):
        pass

    result = compute_completions(app, ["--user", "c"])
    assert _values(result) == ["carol"]


def test_complete_command_prints_tab_separated(app, capsys):
    """The reserved ``__complete`` command prints ``value<TAB>description``."""
    app(["__complete", "deploy", ""], exit_on_error=False)
    out = _records(capsys.readouterr().out)
    assert out == ["dev\tDevelopment", "prod\tProduction"]


def test_complete_marker_starts_its_own_line(app, capsys):
    """Import-time output with no trailing newline must not swallow the start marker."""
    sys.stdout.write("Loading...")
    app(["__complete", "deploy", ""], exit_on_error=False)
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == ["Loading...", "\x1fbegin"]


def test_complete_command_bare_values_have_no_tab(app, capsys):
    app(["__complete", "deploy", "--user", ""], exit_on_error=False)
    out = _records(capsys.readouterr().out)
    assert out == ["alice", "bob", "carol"]
    assert all("\t" not in line for line in out)


def test_complete_command_sanitizes_delimiters(capsys):
    r"""Completer data can't forge extra fields or a control line: tabs/newlines flatten to spaces and a leading \x1f is stripped."""
    app = App(name="myapp", result_action="return_value")

    def messy(ctx):
        return ["nor\tmal", "\x1fforged", ("two\nline", "de\tsc")]

    @app.command
    def go(thing: Annotated[str, Parameter(completer=messy)] = ""):
        pass

    app(["__complete", "go", ""], exit_on_error=False)
    out = _records(capsys.readouterr().out)
    assert out == ["nor mal", "forged", "two line\tde sc"]
    # Exactly one tab per line at most (the value/description delimiter), and no
    # line may start with the reserved control marker.
    assert all(line.count("\t") <= 1 for line in out)
    assert not any(line.startswith("\x1f") for line in out)


def test_complete_command_captures_completer_stdout(capfd):
    """Anything a completer prints, via ``sys.stdout`` or a subprocess inheriting fd 1, is diverted to stderr so it can't be parsed as a candidate record."""
    app = App(name="myapp", result_action="return_value")

    def chatty(ctx):
        print("noise\tforged")
        subprocess.run([sys.executable, "-c", "print('fd-noise\\tforged')"], check=True)
        return ["real"]

    @app.command
    def go(thing: Annotated[str, Parameter(completer=chatty)] = ""):
        pass

    app(["__complete", "go", ""], exit_on_error=False)
    captured = capfd.readouterr()
    assert _records(captured.out) == ["real"]
    assert "noise" in captured.err
    assert "fd-noise" in captured.err


def test_complete_command_via_parse_args(app, capsys):
    """``__complete`` is intercepted inside the shared parse pipeline, so entry points that skip ``__call__`` (e.g. custom scripts using ``parse_args``) still handle it."""
    command, bound, _ = app.parse_args(["__complete", "deploy", "--user", ""])
    command(*bound.args, **bound.kwargs)
    assert _records(capsys.readouterr().out) == ["alice", "bob", "carol"]


def test_complete_command_via_parse_known_args(app, capsys):
    command, bound, unused, _ = app.parse_known_args(["__complete", "deploy", ""])
    assert unused == []
    command(*bound.args, **bound.kwargs)
    assert _records(capsys.readouterr().out) == ["dev\tDevelopment", "prod\tProduction"]


def test_broken_completer_is_swallowed(capsys):
    """A completer that raises must not surface a traceback into the shell."""
    app = App(name="myapp", result_action="return_value")

    def boom(ctx):
        raise RuntimeError("kaboom")

    @app.command
    def deploy(service: Annotated[str, Parameter(completer=boom)]):
        pass

    app(["__complete", "deploy", ""], exit_on_error=False)
    assert _records(capsys.readouterr().out) == []


# --- active-slot resolution (real-parser backbone) ----------------------------


def test_sibling_positional_visible_when_completing_option_value():
    """A typed positional sibling is visible to an option value's completer."""
    app = App(name="myapp")
    seen = {}

    def complete_cluster(ctx):
        seen["provided"] = ctx["service"].provided
        seen["value"] = ctx["service"].value
        return ["c1"]

    @app.command
    def deploy(service: str, *, cluster: Annotated[str, Parameter(completer=complete_cluster)] = ""):
        pass

    result = compute_completions(app, ["deploy", "web", "--cluster", ""])
    assert _values(result) == ["c1"]
    assert seen == {"provided": True, "value": "web"}


def test_sibling_config_value_read_under_primary_name_through_alias():
    """A config table under the primary name feeds a dependent completer when the command is typed as its alias."""
    from cyclopts.config import Dict

    def complete_ns(ctx):
        return [f"ns-in-{ctx['region'].value}"]

    app = App(name="myapp", config=Dict({"deploy": {"region": "eu"}}))

    @app.command(alias="d")
    def deploy(*, region: str = "us", ns: Annotated[str, Parameter(completer=complete_ns)] = ""):
        pass

    assert _values(compute_completions(app, ["deploy", "--ns", ""])) == ["ns-in-eu"]
    assert _values(compute_completions(app, ["d", "--ns", ""])) == ["ns-in-eu"]


def test_multi_token_option_does_not_shift_positional_slot():
    """An option consuming multiple tokens (``tuple[int, int]``) owns both value slots."""
    app = App(name="myapp")

    @app.command
    def cmd(
        target: Annotated[str, Parameter(completer=lambda ctx: ["t1"])] = "",
        *,
        point: tuple[int, int] = (0, 0),
    ):
        pass

    assert compute_completions(app, ["cmd", "--point", "1", ""]) == []  # still --point's 2nd value
    assert _values(compute_completions(app, ["cmd", "--point", "1", "2", ""])) == ["t1"]


def test_multi_token_option_completer_fires_for_each_element():
    app = App(name="myapp")

    @app.command
    def cmd(*, point: Annotated[tuple[int, int], Parameter(completer=lambda ctx: ["0"])] = (0, 0)):
        pass

    assert _values(compute_completions(app, ["cmd", "--point", ""])) == ["0"]
    assert _values(compute_completions(app, ["cmd", "--point", "1", ""])) == ["0"]
    assert compute_completions(app, ["cmd", "--point", "1", "2", ""]) == []


def test_context_index_counts_values_already_typed():
    """``ctx.index`` is 0 for a scalar and the element position for multi-value parameters."""
    app = App(name="myapp")
    seen = []

    def completer(ctx):
        seen.append(ctx.index)
        return []

    @app.command
    def bind(
        endpoint: Annotated[tuple[str, str], Parameter(completer=completer)],
        *,
        tags: Annotated[list[str] | None, Parameter(completer=completer)] = None,
        name: Annotated[str, Parameter(completer=completer)] = "",
    ):
        pass

    compute_completions(app, ["bind", ""])
    compute_completions(app, ["bind", "localhost", ""])
    compute_completions(app, ["bind", "a", "b", "--tags", "x", "--tags", ""])
    compute_completions(app, ["bind", "a", "b", "--name", ""])
    assert seen == [0, 1, 1, 0]


def test_var_positional_completer_fires_for_every_slot():
    app = App(name="myapp")

    @app.command
    def add(*files: Annotated[str, Parameter(completer=lambda ctx: ["f"])]):
        pass

    assert _values(compute_completions(app, ["add", ""])) == ["f"]
    assert _values(compute_completions(app, ["add", "one", ""])) == ["f"]
    assert _values(compute_completions(app, ["add", "one", "two", ""])) == ["f"]


def test_structured_parameter_completer_inherited_by_fields():
    """A completer on a dataclass parameter serves its fields (dispatching on ``ctx.argument``)
    unless a field declares its own. This is the only way to attach completions to the fields
    of a third-party class, so ``completer`` must stay out of ``PARAMETER_SUBKEY_BLOCKER``.
    """
    app = App(name="myapp")

    def complete_field(ctx):
        return {"host": ["localhost"], "port": ["5432"]}.get(ctx.argument.field_info.name, [])

    @dataclass
    class Database:
        host: str = "localhost"
        port: int = 5432
        user: Annotated[str, Parameter(completer=lambda ctx: ["admin"])] = "admin"

    @app.command
    def connect(db: Annotated[Database, Parameter(completer=complete_field)]):
        pass

    assert _values(compute_completions(app, ["connect", "--db.host", ""])) == ["localhost"]
    assert _values(compute_completions(app, ["connect", "--db.port", ""])) == ["5432"]
    assert _values(compute_completions(app, ["connect", "--db.user", ""])) == ["admin"]


def test_structured_parameter_completer_inherited_by_nested_fields():
    """Inheritance recurses through nested classes; ``ctx.argument.keys`` gives the full path."""
    app = App(name="myapp")

    def complete_field(ctx):
        return {("host",): ["localhost"], ("creds", "user"): ["admin"]}.get(ctx.argument.keys, [])

    @dataclass
    class Credentials:
        user: str = "admin"
        password: Annotated[str, Parameter(completer=lambda ctx: ["hunter2"])] = ""

    @dataclass
    class Database:
        host: str = "localhost"
        creds: Credentials = field(default_factory=Credentials)

    @app.command
    def connect(db: Annotated[Database, Parameter(completer=complete_field)]):
        pass

    assert _values(compute_completions(app, ["connect", "--db.host", ""])) == ["localhost"]
    assert _values(compute_completions(app, ["connect", "--db.creds.user", ""])) == ["admin"]
    assert _values(compute_completions(app, ["connect", "--db.creds.password", ""])) == ["hunter2"]


def test_hidden_positional_occupies_a_slot():
    """A ``show=False`` positional still consumes a real slot."""
    app = App(name="myapp")

    @app.command
    def hid(
        secret: Annotated[str, Parameter(show=False)],
        service: Annotated[str, Parameter(completer=lambda ctx: ["svc"])],
    ):
        pass

    assert compute_completions(app, ["hid", ""]) == []  # the hidden secret's slot
    assert _values(compute_completions(app, ["hid", "tok", ""])) == ["svc"]


def test_end_of_options_delimiter_forces_positional():
    app = App(name="myapp")

    @app.command
    def cmd(name: Annotated[str, Parameter(completer=lambda ctx: ["n"])]):
        pass

    assert _values(compute_completions(app, ["cmd", "--", ""])) == ["n"]
    # ``--user`` after ``--`` is positional data that already filled ``name``.
    assert compute_completions(app, ["cmd", "--", "--user", ""]) == []


def test_negative_number_fills_positional_slot():
    app = App(name="myapp")

    @app.command
    def neg(delta: int, target: Annotated[str, Parameter(completer=lambda ctx: ["t"])]):
        pass

    assert _values(compute_completions(app, ["neg", "-5", ""])) == ["t"]
    assert _values(compute_completions(app, ["neg", "5", ""])) == ["t"]


def test_eq_form_option_value(app):
    """``--user=al`` (zsh/fish joined form) completes ``--user``'s value."""
    assert _values(compute_completions(app, ["deploy", "--user=a"])) == ["alice"]
    assert _values(compute_completions(app, ["deploy", "--user="])) == ["alice", "bob", "carol"]


def test_eq_form_bash_wordbreak_split(app):
    """Bash forwards ``--user=al`` as ``['--user', '=', 'al']``; the engine rejoins it."""
    assert _values(compute_completions(app, ["deploy", "--user", "=", "a"])) == ["alice"]
    assert _values(compute_completions(app, ["deploy", "--user", "="])) == ["alice", "bob", "carol"]


def test_colon_word_is_not_rejoined():
    """A lone ``:`` word is a real positional (zsh/fish never split on it), so it is not glued to its neighbours."""
    app = App(name="myapp", result_action="return_value")
    seen = []

    @app.command
    def cp(
        src: str, dst: str, mode: Annotated[str, Parameter(completer=lambda ctx: seen.append(ctx.incomplete) or [])]
    ):
        pass

    compute_completions(app, ["cp", "a", ":", "b"])
    assert seen == ["b"]


def test_eq_split_with_colon_value_keeps_colon_words():
    """``--host=localhost`` is rejoined; a following ``:`` word stays separate."""
    app = App(name="myapp", result_action="return_value")
    seen = []

    @app.command
    def deploy(*, host: Annotated[str, Parameter(completer=lambda ctx: seen.append(ctx.incomplete) or [])] = ""):
        pass

    compute_completions(app, ["deploy", "--host", "=", "localhost"])
    assert seen == ["localhost"]


def test_keyword_supplied_positional_or_keyword_closes_slot(app):
    """``--service x`` fills the positional slot; the free word has no argument."""
    result = compute_completions(app, ["deploy", "--service", "x", ""])
    assert result == []


def test_default_parameter_completer_applies():
    """A completer supplied via ``App(default_parameter=...)`` is honored at runtime."""
    app = App(name="myapp", default_parameter=Parameter(completer=lambda ctx: ["dp"]))

    @app.command
    def cmd(service: str):
        pass

    assert _values(compute_completions(app, ["cmd", ""])) == ["dp"]


def test_meta_launcher_option_completer():
    """A meta launcher's option completer resolves at the root and after a subcommand."""
    app = App(name="myapp")

    @app.command
    def deploy(service: Annotated[str, Parameter(completer=lambda ctx: ["svc"])]):
        pass

    @app.meta.default
    def launcher(*tokens: str, env: Annotated[str, Parameter(completer=lambda ctx: ["dev", "prod"])] = ""):
        app(tokens)

    assert _values(compute_completions(app.meta, ["--env", ""])) == ["dev", "prod"]
    assert _values(compute_completions(app.meta, ["deploy", "--env", ""])) == ["dev", "prod"]
    # The command's own positional slot is unaffected by launcher parameters.
    assert _values(compute_completions(app.meta, ["deploy", ""])) == ["svc"]


def test_complete_via_meta_entry_point_reaches_root_default_command():
    """``app.meta()`` as the program entry point still runs the root default command's completers."""
    app = App(name="myapp")

    @app.default
    def main(name: Annotated[str, Parameter(completer=lambda ctx: ["root-a"])] = ""):
        pass

    @app.meta.default
    def launcher(*tokens: str, verbose: bool = False):
        app(tokens)

    assert _values(compute_completions(app.meta, ["--name", ""])) == ["root-a"]
    assert _values(compute_completions(app.meta, ["--verbose", "--name", ""])) == ["root-a"]


def test_meta_launcher_option_at_command_group_path():
    """``prog grp --env <TAB>`` resolves the launcher option even though ``grp`` has no default command."""
    app = App(name="myapp")
    grp = App(name="grp")
    app.command(grp)

    @grp.command
    def leaf(service: str):
        pass

    @app.meta.default
    def launcher(*tokens: str, env: Annotated[str, Parameter(completer=lambda ctx: ["dev", "prod"])] = ""):
        app(tokens)

    assert _values(compute_completions(app.meta, ["grp", "--env", ""])) == ["dev", "prod"]


def test_meta_launcher_positional_or_keyword_option():
    """A POSITIONAL_OR_KEYWORD launcher option resolves by keyword without claiming a positional slot."""
    app = App(name="myapp")

    @app.command
    def deploy(service: Annotated[str, Parameter(completer=lambda ctx: ["svc"])]):
        pass

    @app.meta.default
    def launcher(
        tokens: Annotated[list[str], Parameter(show=False, allow_leading_hyphen=True)] = [],  # noqa: B006
        env: Annotated[str, Parameter(completer=lambda ctx: ["dev", "prod"])] = "dev",
    ):
        app(tokens)

    assert _values(compute_completions(app.meta, ["deploy", "--env", ""])) == ["dev", "prod"]
    assert _values(compute_completions(app.meta, ["deploy", ""])) == ["svc"]


@pytest.mark.parametrize(
    "words", [["--env", "prod", "deploy", "--region", ""], ["deploy", "--env", "prod", "--region", ""]]
)
def test_meta_launcher_option_value_visible_to_dependent_completer(words):
    """Launcher options consumed during command resolution still reach ``context[name]``."""
    app = App(name="myapp")
    seen = []

    def complete_region(ctx):
        seen.append((ctx["env"].provided, ctx["env"].value))
        return ["us-east"]

    @app.command
    def deploy(*, region: Annotated[str, Parameter(completer=complete_region)] = ""):
        pass

    @app.meta.default
    def launcher(*tokens: str, env: str = "dev"):
        app(tokens)

    assert _values(compute_completions(app.meta, words)) == ["us-east"]
    assert seen == [(True, "prod")]


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_generate_completion_from_meta_matches_root(shell):
    """``app.meta.generate_completion()`` must not drop the root default command's parameters."""
    app = App(name="myapp")

    @app.default
    def main(name: Annotated[str, Parameter(completer=lambda ctx: ["root-a"])] = ""):
        pass

    @app.meta.default
    def launcher(*tokens: str, verbose: bool = False):
        app(tokens)

    from_meta = app.meta.generate_completion(prog_name="myapp", shell=shell)
    assert from_meta == app.generate_completion(prog_name="myapp", shell=shell)
    assert app.meta.generate_completion(shell=shell) == from_meta
    assert "name" in from_meta  # fish spells it ``-l name``


def test_bare_name_lookup_with_kwargs_catch_all():
    """A bare-name lookup resolves the named sibling, not the ``**kwargs`` catch-all."""
    app = App(name="myapp")
    clusters = {"us-west": ["wa-1"]}

    def complete_cluster(ctx):
        return clusters.get(ctx["region"].value, [])

    @app.command
    def d(
        *,
        region: str = "",
        cluster: Annotated[str, Parameter(completer=complete_cluster)] = "",
        **kwargs: str,
    ):
        pass

    assert _values(compute_completions(app, ["d", "--region", "us-west", "--cluster", ""])) == ["wa-1"]


def test_sibling_value_from_env_var(monkeypatch):
    app = App(name="myapp")
    seen = {}

    def complete_cluster(ctx):
        seen["provided"] = ctx["region"].provided
        seen["value"] = ctx["region"].value
        return ["c"]

    @app.command
    def d(
        *,
        region: Annotated[str, Parameter(env_var="MYAPP_REGION")] = "",
        cluster: Annotated[str, Parameter(completer=complete_cluster)] = "",
    ):
        pass

    monkeypatch.setenv("MYAPP_REGION", "us-west")
    compute_completions(app, ["d", "--cluster", ""])
    assert seen == {"provided": True, "value": "us-west"}


def test_env_var_does_not_populate_active_argument(monkeypatch):
    """An env value for the argument being completed must not inflate ``ctx.index`` or mark it provided."""
    app = App(name="myapp")
    seen = {}

    def complete_cluster(ctx):
        seen["index"] = ctx.index
        seen["provided"] = ctx.argument.tokens != []
        return ["c"]

    @app.command
    def d(*, cluster: Annotated[tuple[str, ...], Parameter(env_var="MYAPP_CLUSTER", completer=complete_cluster)] = ()):
        pass

    monkeypatch.setenv("MYAPP_CLUSTER", "a b c")
    compute_completions(app, ["d", "--cluster", ""])
    assert seen == {"index": 0, "provided": False}


def test_env_var_json_does_not_populate_active_composite_argument(monkeypatch):
    """An env JSON object for a composite argument being completed must not land on its fields."""

    @dataclass
    class Point:
        a: int = 0

    app = App(name="myapp")
    seen = {}

    def complete_point(ctx):
        seen["provided"] = ctx["point"].provided
        return ["c"]

    @app.command
    def d(*, point: Annotated[Point, Parameter(env_var="MYAPP_POINT", completer=complete_point)] = Point()):  # noqa: B008
        pass

    monkeypatch.setenv("MYAPP_POINT", '{"a": 1}')
    compute_completions(app, ["d", "--point", ""])
    assert seen == {"provided": False}


def test_sibling_value_falls_back_to_default():
    """An untyped sibling's ``.value`` is its parameter default (the docs' Dependent Completions example)."""
    app = App(name="myapp")
    seen = {}

    def complete_cluster(ctx):
        seen["provided"] = ctx["region"].provided
        seen["value"] = ctx["region"].value
        return ["c"]

    @app.command
    def d(*, region: str = "us-east", cluster: Annotated[str, Parameter(completer=complete_cluster)] = ""):
        pass

    compute_completions(app, ["d", "--cluster", ""])
    assert seen == {"provided": False, "value": "us-east"}


def test_sibling_value_unset_without_default():
    app = App(name="myapp")
    seen = {}

    def complete_note(ctx):
        seen["value"] = ctx["req"].value
        return ["t"]

    @app.command
    def d(*, req: str, note: Annotated[str, Parameter(completer=complete_note)] = ""):
        pass

    compute_completions(app, ["d", "--note", ""])
    assert seen == {"value": UNSET}


# --- CYCLOPTS_COMPLETION_DEBUG diagnostic ------------------------------------


def test_debug_off_by_default_is_silent_on_stderr(app, capsys):
    app(["__complete", "deploy", "--user", ""], exit_on_error=False)
    captured = capsys.readouterr()
    assert _records(captured.out) == ["alice", "bob", "carol"]  # candidates on stdout
    assert "[cyclopts:completion]" not in captured.err  # nothing on stderr


def test_debug_reports_resolution_on_stderr(app, capsys, monkeypatch):
    monkeypatch.setenv("CYCLOPTS_COMPLETION_DEBUG", "1")
    app(["__complete", "deploy", "--user", ""], exit_on_error=False)
    err = capsys.readouterr().err
    assert "[cyclopts:completion]" in err
    assert "active argument='--user'" in err
    assert "completer='complete_user'" in err
    assert "returned 3 candidate(s)" in err


def test_debug_reports_parse_failure_message(app, capsys, monkeypatch):
    """A Cyclopts error's message, not just its class name, reaches the debug line."""
    monkeypatch.setenv("CYCLOPTS_COMPLETION_DEBUG", "1")
    compute_completions(app, ["deploy", "--forec", ""])
    err = capsys.readouterr().err
    assert "UnknownOptionError: Unknown option: --forec" in err
    assert "UnknownOptionError: UnknownOptionError" not in err


def test_debug_surfaces_broken_completer_traceback(capsys, monkeypatch):
    monkeypatch.setenv("CYCLOPTS_COMPLETION_DEBUG", "1")
    app = App(name="myapp", result_action="return_value")

    def boom(ctx):
        raise RuntimeError("kaboom")

    @app.command
    def deploy(service: Annotated[str, Parameter(completer=boom)]):
        pass

    app(["__complete", "deploy", ""], exit_on_error=False)
    captured = capsys.readouterr()
    assert _records(captured.out) == []  # still no candidates on stdout
    assert "RuntimeError: kaboom" in captured.err  # traceback surfaced on stderr


# --- normalize_completions (return-shape handling) ---------------------------


def test_normalize_bare_strings():
    assert normalize_completions(["a", "b"]) == [("a", ""), ("b", "")]


def test_normalize_single_string_is_one_candidate():
    """A bare ``str`` is one candidate, not one-per-character."""
    assert normalize_completions("alice") == [("alice", "")]


def test_normalize_top_level_tuple_is_a_collection():
    """A bare tuple is an iterable of candidates, like a list; a described single must be wrapped."""
    assert normalize_completions(("dev", "prod")) == [("dev", ""), ("prod", "")]
    assert normalize_completions([("us-west", "Oregon")]) == [("us-west", "Oregon")]


def test_normalize_mixed_iterable():
    assert normalize_completions(["a", ("b", "desc")]) == [("a", ""), ("b", "desc")]


def test_normalize_mapping_is_value_to_description():
    assert normalize_completions({"main": "Mainline", "dev": ""}) == [("main", "Mainline"), ("dev", "")]


def test_normalize_none_is_empty():
    assert normalize_completions(None) == []


def test_normalize_empty_tuple_item_is_dropped():
    """An empty-tuple item inside a collection is skipped, not an error."""
    assert normalize_completions([("a",), (), "b"]) == [("a", ""), ("b", "")]  # pyright: ignore[reportArgumentType]


def test_normalize_non_str_items_are_coerced():
    """Non-str/non-tuple items (e.g. ints) coerce to str rather than raising."""
    assert normalize_completions([1, 2, 3]) == [("1", ""), ("2", ""), ("3", "")]  # pyright: ignore[reportArgumentType]


def test_get_completions_none_without_completer():
    app = App(name="myapp")

    @app.command
    def deploy(service: str):
        pass

    arguments = app["deploy"].assemble_argument_collection()
    argument = next(a for a in arguments if a.field_info.name == "service")
    assert argument.get_completions(None) is None


def test_completer_participates_in_combine():
    fn = lambda ctx: ["x"]  # noqa: E731
    combined = Parameter.combine(Parameter(), Parameter(completer=fn))
    assert combined.completer is fn


# --- CompletionContext -------------------------------------------------------


def test_context_dependent_completion():
    """A completer can gate its candidates on a sibling argument's value."""
    clusters = {"us-west": ["wa-1", "wa-2"], "us-east": ["va-1"]}
    app = App(name="myapp")

    def complete_cluster(ctx):
        return clusters.get(ctx["--region"].value, [])

    @app.command
    def deploy(*, region: str = "", cluster: Annotated[str, Parameter(completer=complete_cluster)] = ""):
        pass

    assert _values(compute_completions(app, ["deploy", "--region", "us-west", "--cluster", ""])) == ["wa-1", "wa-2"]
    assert _values(compute_completions(app, ["deploy", "--region", "us-east", "--cluster", ""])) == ["va-1"]
    # No region supplied yet -> the sibling lookup yields "" -> no clusters.
    assert compute_completions(app, ["deploy", "--cluster", ""]) == []


def test_context_raw_and_coerced_value():
    """``.raw`` is the typed string; ``.value`` is best-effort coerced."""
    captured = {}
    app = App(name="myapp")

    def complete(ctx):
        sibling = ctx["replicas"]
        captured["raw"] = sibling.raw
        captured["value"] = sibling.value
        captured["provided"] = sibling.provided
        captured["parameter_is"] = ctx.parameter is ctx.argument.parameter
        return ["ok"]

    @app.command
    def scale(*, replicas: int = 1, note: Annotated[str, Parameter(completer=complete)] = ""):
        pass

    compute_completions(app, ["scale", "--replicas", "5", "--note", ""])
    assert captured["raw"] == "5"  # raw string
    assert captured["value"] == 5  # coerced to int
    assert captured["provided"] is True
    assert captured["parameter_is"] is True


def test_context_unprovided_sibling():
    """An untyped sibling reports not-provided, raw None, and its default as value."""
    captured = {}
    app = App(name="myapp")

    def complete(ctx):
        sibling = ctx["replicas"]
        captured["raw"] = sibling.raw
        captured["value"] = sibling.value
        captured["provided"] = sibling.provided
        return ["ok"]

    @app.command
    def scale(*, replicas: int = 1, note: Annotated[str, Parameter(completer=complete)] = ""):
        pass

    compute_completions(app, ["scale", "--note", ""])
    assert captured["raw"] is None
    assert captured["value"] == 1
    assert captured["provided"] is False


def test_context_get_unknown_name_returns_default():
    app = App(name="myapp")

    def complete(ctx):
        return [str(ctx.get("does-not-exist", "fallback"))]

    @app.command
    def deploy(service: Annotated[str, Parameter(completer=complete)]):
        pass

    assert _values(compute_completions(app, ["deploy", ""])) == ["fallback"]


def test_context_getitem_unknown_name_raises_keyerror():
    app = App(name="myapp")

    @app.command
    def deploy(service: str):
        pass

    ctx = CompletionContext(incomplete="", argument=None, arguments=app["deploy"].assemble_argument_collection())  # type: ignore[arg-type]
    with pytest.raises(KeyError):
        ctx["totally-unknown"]


# --- generated shell scripts delegate to __complete --------------------------


@pytest.fixture
def completer_app():
    app = App(name="deployer")

    @app.command
    def deploy(*, user: Annotated[str, Parameter(completer=lambda ctx: ["alice"])] = ""):
        pass

    return app


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_generated_script_delegates_to_complete(completer_app, shell):
    """A completer-backed option makes each shell call back into ``__complete``."""
    script = completer_app.generate_completion(prog_name="deployer", shell=shell)
    assert "__complete" in script


def test_fish_positional_completer_guarded_against_option_tokens():
    """Positional completer entries must not spawn ``__complete`` while an option name is being typed."""
    app = App(name="deployer")

    @app.command
    def deploy(service: Annotated[str, Parameter(completer=lambda ctx: ["web"])]):
        pass

    script = app.generate_completion(prog_name="deployer", shell="fish")
    # The dynamic fetch now runs through the __fish_<prog>_complete helper; the
    # positional entries delegate to it (rather than calling __complete inline).
    positional_entries = [
        line for line in script.splitlines() if "(__fish_deployer_complete)" in line and "positional_index" in line
    ]
    assert positional_entries
    assert all('not string match -q -- "-*" (commandline -ct)' in line for line in positional_entries)


def test_zsh_bool_flag_with_completer_stays_a_flag():
    """A completer on a bool flag is inert: the zsh spec must not demand a value."""
    app = App(name="myapp")

    @app.command
    def deploy(*, verbose: Annotated[bool, Parameter(completer=lambda ctx: ["x"])] = False):
        pass

    script = app.generate_completion(prog_name="myapp", shell="zsh")
    flag_specs = [line for line in script.splitlines() if "--verbose[" in line]
    assert flag_specs
    assert all("_cyclopts_myapp_complete" not in line for line in flag_specs)


def test_zsh_helper_only_emitted_when_completer_present():
    """Completer-free apps generate no runtime helper (keeps the autoload structure)."""
    app = App(name="plain")

    @app.command
    def deploy(*, name: str = ""):
        pass

    script = app.generate_completion(prog_name="plain", shell="zsh")
    assert "_cyclopts_plain_complete" not in script
    assert "__complete" not in script


def test_zsh_helper_accepts_path_form_command(completer_app):
    """``./prog <TAB>`` must exec the typed path; ``$+commands`` only knows PATH lookups."""
    script = completer_app.generate_completion(prog_name="myapp", shell="zsh")
    assert '(( $+commands[$_cyc_cmd] )) || [[ -x "$_cyc_cmd" ]] || _cyc_cmd="myapp"' in script


# --- real-shell end-to-end (bash/zsh/fish drive the actual __complete call) ---

# A self-contained app module for the ``dynamic_completion_tester`` fixture: it
# must define ``app`` and dispatch on ``__main__`` so the installed shim can
# answer ``deployer __complete ...``.
E2E_APP_SOURCE = """
from typing import Annotated

from cyclopts import App, Parameter

app = App(name="deployer")

USERS = ["alice", "bob", "carol"]
CLUSTERS = {"us-east": ["va-1"], "us-west": ["wa-1", "wa-2"]}


def complete_user(ctx):
    return [u for u in USERS if u.startswith(ctx.incomplete)]


def complete_cluster(ctx):
    return CLUSTERS.get(ctx["--region"].value, [])


def complete_env(ctx):
    return [("dev", "Development"), ("prod", "Production")]


@app.command
def deploy(
    *,
    region: str = "",
    cluster: Annotated[str, Parameter(completer=complete_cluster)] = "",
    user: Annotated[str, Parameter(completer=complete_user)] = "",
    env: Annotated[str, Parameter(completer=complete_env)] = "",
):
    pass


if __name__ == "__main__":
    app()
"""


# zsh renders described completions as ``value -- description``; fish/bash return
# the bare value. Normalize to the value so assertions are cross-shell uniform.
def _lead(completion: str) -> str:
    return completion.split("\t", 1)[0].split(" -- ", 1)[0].strip()


@pytest.fixture(params=["bash", "zsh", "fish", "powershell"])
def shell(request):
    return request.param


def test_e2e_option_value(dynamic_completion_tester, shell):
    tester = dynamic_completion_tester(E2E_APP_SOURCE, prog_name="deployer", shell=shell)
    result = [_lead(c) for c in tester.get_completions("deployer deploy --user ")]
    assert sorted(result) == ["alice", "bob", "carol"]


def test_e2e_option_value_prefix(dynamic_completion_tester, shell):
    tester = dynamic_completion_tester(E2E_APP_SOURCE, prog_name="deployer", shell=shell)
    result = [_lead(c) for c in tester.get_completions("deployer deploy --user a")]
    assert result == ["alice"]


def test_e2e_descriptions(dynamic_completion_tester, shell):
    tester = dynamic_completion_tester(E2E_APP_SOURCE, prog_name="deployer", shell=shell)
    result = sorted(_lead(c) for c in tester.get_completions("deployer deploy --env "))
    assert result == ["dev", "prod"]


E2E_SUBCOMMAND_NAMED_ENV_SOURCE = """
from typing import Annotated

from cyclopts import App, Parameter

app = App(name="deployer")


def complete_user(ctx):
    return ["alice", "bob", "carol"]


@app.command
def env(*, user: Annotated[str, Parameter(completer=complete_user)] = ""):
    pass


if __name__ == "__main__":
    app()
"""


def test_e2e_subcommand_named_like_path_executable(dynamic_completion_tester, shell):
    """A subcommand named after a PATH executable (``env``) must still complete.

    Regression test for the zsh helper reading live ``$words[1]`` inside a
    subcommand frame, where ``_arguments`` rebases ``$words`` so ``words[1]`` is
    the subcommand name -- ``/usr/bin/env __complete ...`` was exec'd instead of
    the program.
    """
    tester = dynamic_completion_tester(E2E_SUBCOMMAND_NAMED_ENV_SOURCE, prog_name="deployer", shell=shell)
    result = [_lead(c) for c in tester.get_completions("deployer env --user ")]
    assert sorted(result) == ["alice", "bob", "carol"]


E2E_INJECTION_APP_SOURCE = """
from typing import Annotated

from cyclopts import App, Parameter

app = App(name="deployer")


def complete_place(ctx):
    return ["New York", "$(touch pwned)"]


@app.command
def deploy(*, place: Annotated[str, Parameter(completer=complete_place)] = ""):
    pass


if __name__ == "__main__":
    app()
"""


def test_e2e_bash_candidates_not_shell_expanded(dynamic_completion_tester):
    """Completer output must reach COMPREPLY intact: no word-splitting, no expansion.

    Regression test for the ``compgen -W "$(...)"`` path, where a candidate
    containing ``$(...)`` executed on TAB and whitespace split values. Entries
    are ``%q``-escaped so readline inserts each as a single literal word.
    """
    tester = dynamic_completion_tester(E2E_INJECTION_APP_SOURCE, prog_name="deployer", shell="bash")
    result = tester.get_completions("deployer deploy --place ")
    assert sorted(result) == ["New\\ York", "\\$\\(touch\\ pwned\\)"]
    assert not Path("pwned").exists()


def test_e2e_bash_candidates_raw_in_filenames_mode(dynamic_completion_tester):
    """Under bash 3.2's ``-o filenames`` registration, readline quotes candidates, so they stay raw."""
    tester = dynamic_completion_tester(E2E_INJECTION_APP_SOURCE, prog_name="deployer", shell="bash")
    tester.filenames_mode = True
    result = tester.get_completions("deployer deploy --place ")
    assert sorted(result) == ["$(touch pwned)", "New York"]
    assert not Path("pwned").exists()


def test_e2e_bash_candidate_with_space_is_escaped(dynamic_completion_tester):
    """A candidate containing a space is ``%q``-escaped so readline inserts it as one word."""
    source = E2E_APP_SOURCE.replace('USERS = ["alice", "bob", "carol"]', 'USERS = ["alice smith", "bob"]')
    tester = dynamic_completion_tester(source, prog_name="deployer", shell="bash")
    assert tester.get_completions("deployer deploy --user al") == ["alice\\ smith"]


def test_e2e_eq_form_option_value(dynamic_completion_tester, shell):
    """``--user=al<TAB>`` completes the same candidates as ``--user al<TAB>``."""
    tester = dynamic_completion_tester(E2E_APP_SOURCE, prog_name="deployer", shell=shell)
    result = [_lead(c) for c in tester.get_completions("deployer deploy --user=a")]
    assert result == ["alice"]
    result = [_lead(c) for c in tester.get_completions("deployer deploy --user=")]
    assert sorted(result) == ["alice", "bob", "carol"]


def test_e2e_dependent_completion(dynamic_completion_tester, shell):
    """The headline feature: --cluster candidates gated on the typed --region."""
    tester = dynamic_completion_tester(E2E_APP_SOURCE, prog_name="deployer", shell=shell)
    west = [_lead(c) for c in tester.get_completions("deployer deploy --region us-west --cluster ")]
    assert sorted(west) == ["wa-1", "wa-2"]
    east = [_lead(c) for c in tester.get_completions("deployer deploy --region us-east --cluster ")]
    assert east == ["va-1"]


# Emits RAW wire records from __main__, bypassing App's sanitizing _run_complete,
# to test the generated script's own parsing of the forward-compat protocol:
# import-time noise before the \x1fbegin marker, a normal record, a record with a
# reserved 3rd tab field, and a reserved \x1f global control line. A real
# completer can't produce these (its return value is sanitized and its stdout is
# captured), so this is the only way to feed the reader the future protocol shape.
E2E_RAW_PROTOCOL_SOURCE = """
import sys
from typing import Annotated

from cyclopts import App, Parameter

print("startup-noise")

app = App(name="deployer")


def _c(ctx):
    return []


@app.command
def deploy(thing: Annotated[str, Parameter(completer=_c)] = ""):
    pass


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "__complete":
        sys.stdout.write("\\x1fbegin\\n")
        sys.stdout.write("real\\n")
        sys.stdout.write("val\\tdesc\\tSTYLE\\n")
        sys.stdout.write("\\x1fglobal-directive\\n")
        sys.exit(0)
    app()
"""


def test_e2e_wire_protocol_forward_compat(dynamic_completion_tester, shell):
    r"""The generated script drops output before \x1fbegin, keeps value+description, ignores a reserved 3rd field, and skips a \x1f global line."""
    tester = dynamic_completion_tester(E2E_RAW_PROTOCOL_SOURCE, prog_name="deployer", shell=shell)
    completions = tester.get_completions("deployer deploy ")
    # Import-time noise and the \x1f global-directive line dropped; both real candidates survive by value.
    assert [_lead(c) for c in completions] == ["real", "val"]
    # The reserved 3rd field must not leak into any candidate or its description.
    assert not any("STYLE" in c for c in completions)
    assert not any("global-directive" in c for c in completions)


E2E_DEFAULT_WITH_SUBCOMMANDS_SOURCE = """
from typing import Annotated, Literal

from cyclopts import App, Parameter

app = App(name="deployer")


@app.command
def status():
    pass


@app.default
def main(
    service: Annotated[str, Parameter(completer=lambda ctx: ["api", "web"])],
    action: Literal["start", "stop"],
    /,
):
    pass


if __name__ == "__main__":
    app()
"""


def test_e2e_default_completer_positional_with_subcommands(dynamic_completion_tester, shell):
    """A default command's completer positional completes alongside the subcommands, then position-aware (#1035)."""
    tester = dynamic_completion_tester(E2E_DEFAULT_WITH_SUBCOMMANDS_SOURCE, prog_name="deployer", shell=shell)
    assert sorted(_lead(c) for c in tester.get_completions("deployer ")) == ["api", "status", "web"]
    assert sorted(_lead(c) for c in tester.get_completions("deployer api ")) == ["start", "stop"]
