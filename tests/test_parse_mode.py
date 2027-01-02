"""Tests for parse_mode feature (issue #627)."""

from typing import Annotated

import pytest

from cyclopts import App, Parameter
from cyclopts.exceptions import MissingArgumentError, UnknownOptionError


class TestStrictScope:
    """Tests for parse_mode='strict'."""

    def test_separate_flags_each_level(self):
        """Each level's flags bind to their own level."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(*, debug: bool = False):
            return {"debug": debug}

        result = app.meta(["--verbose", "foo", "--debug"])
        assert result == {"verbose": True, "debug": True}

    def test_flags_only_bind_to_own_level(self):
        """In strict mode, a flag only binds to the command it appears after."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(alias="-v")] = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(*, version: Annotated[bool, Parameter(alias="-v")] = False):
            return {"version": version}

        # -v before foo → meta's verbose
        result = app.meta(["-v", "foo"])
        assert result == {"verbose": True, "version": False}

        # -v after foo → foo's version
        result = app.meta(["foo", "-v"])
        assert result == {"verbose": False, "version": True}

        # -v at both levels
        result = app.meta(["-v", "foo", "-v"])
        assert result == {"verbose": True, "version": True}

    def test_unknown_flag_at_command_level_errors(self):
        """In strict mode, unknown flags at command level raise an error."""
        app = App(parse_mode="strict")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        with pytest.raises(UnknownOptionError):
            app.meta(["foo", "--unknown"], exit_on_error=False)

    def test_meta_flag_after_command_errors_strict(self):
        """In strict mode, a meta-only flag after a command is an error."""
        app = App(parse_mode="strict")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        # --verbose is only defined on meta, but appears after foo → error in strict
        with pytest.raises(UnknownOptionError):
            app.meta(["foo", "--verbose"], exit_on_error=False)

    def test_no_commands_still_works(self):
        """parse_mode with no subcommands works normally."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.default
        def main(*, verbose: bool = False):
            return {"verbose": verbose}

        result = app(["--verbose"])
        assert result == {"verbose": True}

    def test_positional_args_at_command_level(self):
        """Positional args after a command bind to the command."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(name: str, *, debug: bool = False):
            return {"name": name, "debug": debug}

        result = app.meta(["--verbose", "foo", "--debug", "myname"])
        assert result == {"verbose": True, "name": "myname", "debug": True}

    def test_nested_subcommands_strict(self):
        """Strict scoping works with nested subcommands."""
        app = App(parse_mode="strict", result_action="return_value")
        sub = App(name="sub")
        app.command(sub)

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @sub.command
        def bar(*, debug: bool = False):
            return {"debug": debug}

        result = app.meta(["--verbose", "sub", "bar", "--debug"])
        assert result == {"verbose": True, "debug": True}

    def test_meta_flag_with_value_strict(self):
        """Meta flags that take values work with strict scoping."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            user: str = "default",
        ):
            result = app(tokens)
            return {"user": user, **result}

        @app.command
        def foo(*, count: int = 0):
            return {"count": count}

        result = app.meta(["--user", "alice", "foo", "--count", "5"])
        assert result == {"user": "alice", "count": 5}

    def test_parse_mode_default_is_fallthrough(self):
        """When parse_mode is not set, it defaults to fallthrough (child wins)."""
        app = App(result_action="return_value")  # parse_mode=None → defaults to "fallthrough"

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(alias="-v")] = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(*, version: Annotated[bool, Parameter(alias="-v")] = False):
            return {"version": version}

        # Default fallthrough: -v after foo goes to child (child wins)
        result = app.meta(["foo", "-v"])
        assert result == {"verbose": False, "version": True}


class TestTokensReassembly:
    """Tests that the meta app's *tokens receives the correct subset."""

    def test_tokens_exclude_meta_flags_strict(self):
        """In strict mode, *tokens should not contain meta-level flags."""
        app = App(parse_mode="strict", result_action="return_value")
        captured_tokens = []

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
            user: str = "default",
        ):
            captured_tokens.extend(tokens)
            return app(tokens)

        @app.command
        def foo(name: str, *, debug: bool = False):
            return {"name": name, "debug": debug}

        app.meta(["--verbose", "--user", "alice", "foo", "--debug", "myname"])
        assert captured_tokens == ["foo", "--debug", "myname"]

    def test_tokens_exclude_bubbled_flags(self):
        """In fallthrough mode, *tokens should not contain bubbled-up flags."""
        app = App(parse_mode="fallthrough", result_action="return_value")
        captured_tokens = []

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
            user: str = "default",
        ):
            captured_tokens.extend(tokens)
            return app(tokens)

        @app.command
        def foo(name: str, *, debug: bool = False):
            return {"name": name, "debug": debug}

        # --verbose before foo → meta flag, --user after foo → bubbles up
        app.meta(["--verbose", "foo", "--debug", "--user", "alice", "myname"])
        assert captured_tokens == ["foo", "--debug", "myname"]

    def test_tokens_preserve_child_flags(self):
        """Child flags remain in *tokens even when meta defines the same flag."""
        app = App(parse_mode="fallthrough", result_action="return_value")
        captured_tokens = []

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(alias="-v")] = False,
        ):
            captured_tokens.extend(tokens)
            return app(tokens)

        @app.command
        def foo(*, version: Annotated[bool, Parameter(alias="-v")] = False):
            return {"version": version}

        app.meta(["-v", "foo", "-v"])
        # First -v → meta (pre-command), second -v → child (child wins)
        assert captured_tokens == ["foo", "-v"]


class TestErrorMessages:
    """Tests for scope-aware error messages."""

    def test_strict_parent_match_suggests_placement(self):
        """In strict mode, if a parent defines the unknown flag, suggest placing it before the command."""
        app = App(parse_mode="strict")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        with pytest.raises(UnknownOptionError, match="Did you mean to place it directly after"):
            app.meta(["foo", "--verbose"], exit_on_error=False)

    def test_strict_parent_match_no_subcommand_hint(self):
        """When the inner app is invoked directly (no command_chain) and a parent meta
        defines the unknown flag, the hint should indicate a parent-scope origin rather
        than suggest placement relative to a nonexistent subcommand.
        """
        app = App(parse_mode="strict", name="myapp")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.default
        def main():
            pass

        with pytest.raises(UnknownOptionError) as exc_info:
            app(["--verbose"], exit_on_error=False)
        message = str(exc_info.value)
        assert "Unknown option: --verbose" in message
        assert "This option is defined in a parent scope." in message
        assert "subcommand" not in message

    def test_strict_no_parent_match_normal_error(self):
        """In strict mode, if no parent defines the flag, show normal error."""
        app = App(parse_mode="strict")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        with pytest.raises(UnknownOptionError, match="Unknown option: --unknown"):
            app.meta(["foo", "--unknown"], exit_on_error=False)

    def test_fallthrough_no_scope_error(self):
        """In fallthrough mode, parent flags after command don't error."""
        app = App(parse_mode="fallthrough", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo():
            return {}

        # Should NOT raise — --verbose bubbles up
        result = app.meta(["foo", "--verbose"])
        assert result == {"verbose": True}


class TestFallthroughScope:
    """Tests for parse_mode='fallthrough'."""

    def test_non_conflicting_flag_bubbles_up(self):
        """A meta-only flag after a command bubbles up to meta."""
        app = App(parse_mode="fallthrough", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(*, debug: bool = False):
            return {"debug": debug}

        # --verbose after foo bubbles up to meta (foo doesn't define it)
        result = app.meta(["foo", "--verbose"])
        assert result == {"verbose": True, "debug": False}

    def test_non_conflicting_flag_before_command(self):
        """A meta flag before the command works normally."""
        app = App(parse_mode="fallthrough", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(*, debug: bool = False):
            return {"debug": debug}

        result = app.meta(["--verbose", "foo", "--debug"])
        assert result == {"verbose": True, "debug": True}

    def test_conflicting_flag_child_wins(self):
        """When both levels define the same flag, child wins for post-command position."""
        app = App(parse_mode="fallthrough", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(alias="-v")] = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(*, version: Annotated[bool, Parameter(alias="-v")] = False):
            return {"version": version}

        # -v before foo → meta's verbose
        result = app.meta(["-v", "foo"])
        assert result == {"verbose": True, "version": False}

        # -v after foo → child wins (foo's version)
        result = app.meta(["foo", "-v"])
        assert result == {"verbose": False, "version": True}

        # -v at both levels
        result = app.meta(["-v", "foo", "-v"])
        assert result == {"verbose": True, "version": True}

    def test_unknown_flag_errors(self):
        """A flag unknown to both levels still errors."""
        app = App(parse_mode="fallthrough")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        with pytest.raises(UnknownOptionError):
            app.meta(["foo", "--unknown"], exit_on_error=False)

    def test_fallthrough_flag_with_value(self):
        """A meta flag with a value bubbles up correctly."""
        app = App(parse_mode="fallthrough", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            user: str = "default",
        ):
            result = app(tokens)
            return {"user": user, **result}

        @app.command
        def foo(*, count: int = 0):
            return {"count": count}

        # --user after foo bubbles up, --count stays with foo
        result = app.meta(["foo", "--user", "alice", "--count", "5"])
        assert result == {"user": "alice", "count": 5}

    def test_fallthrough_does_not_land_in_star_args(self):
        """A flag unknown to both child and meta's named params should error,
        not silently land in *tokens.
        """
        app = App(parse_mode="fallthrough")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        # --mystery is unknown to foo and meta has no named params for it
        with pytest.raises(UnknownOptionError):
            app.meta(["foo", "--mystery"], exit_on_error=False)

    def test_multiple_flags_mixed_fallthrough(self):
        """Mix of child flags, meta flags, and positional args."""
        app = App(parse_mode="fallthrough", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
            user: str = "default",
        ):
            result = app(tokens)
            return {"verbose": verbose, "user": user, **result}

        @app.command
        def foo(name: str, *, debug: bool = False):
            return {"name": name, "debug": debug}

        result = app.meta(["foo", "--verbose", "--debug", "--user", "bob", "myname"])
        assert result == {"verbose": True, "user": "bob", "name": "myname", "debug": True}

    def test_fallthrough_with_equals_syntax(self):
        """Bubble-up works with --flag=value syntax."""
        app = App(parse_mode="fallthrough", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            user: str = "default",
        ):
            result = app(tokens)
            return {"user": user, **result}

        @app.command
        def foo(*, debug: bool = False):
            return {"debug": debug}

        result = app.meta(["foo", "--user=alice", "--debug"])
        assert result == {"user": "alice", "debug": True}


class TestHelpDisplay:
    """Tests that help pages respect flag scoping."""

    def _get_help_text(self, app, tokens):
        from io import StringIO

        from rich.console import Console

        buf = StringIO()
        console = Console(file=buf, width=80, force_terminal=False)
        try:
            app.meta(tokens, console=console, exit_on_error=False)
        except SystemExit:
            pass
        return buf.getvalue()

    def test_fallthrough_shows_parent_flags(self):
        """In fallthrough mode, subcommand help shows parent meta flags."""
        app = App(parse_mode="fallthrough")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo(*, debug: bool = False):
            pass

        help_text = self._get_help_text(app, ["foo", "--help"])
        assert "--verbose" in help_text
        assert "--debug" in help_text

    def test_strict_hides_parent_flags(self):
        """In strict mode, subcommand help does NOT show parent meta flags."""
        app = App(parse_mode="strict")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo(*, debug: bool = False):
            pass

        help_text = self._get_help_text(app, ["foo", "--help"])
        assert "--verbose" not in help_text
        assert "--debug" in help_text

    def test_strict_root_still_shows_own_flags(self):
        """In strict mode, root help still shows its own flags."""
        app = App(parse_mode="strict")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo(*, debug: bool = False):
            pass

        help_text = self._get_help_text(app, ["--help"])
        assert "--verbose" in help_text


class TestEdgeCases:
    """Edge case tests for parse_mode interactions."""

    def test_end_of_options_delimiter(self):
        """parse_mode works correctly with -- delimiter."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(
            *args: Annotated[str, Parameter(allow_leading_hyphen=True)],
        ):
            return {"args": args}

        # -- forces everything after it to be positional
        result = app.meta(["--verbose", "foo", "--", "--not-a-flag"])
        assert result == {"verbose": True, "args": ("--not-a-flag",)}

    def test_combined_short_flags_same_level(self):
        """Combined short flags on the same level work."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(alias="-v")] = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(*, debug: Annotated[bool, Parameter(alias="-d")] = False):
            return {"debug": debug}

        # -v on meta level, -d on child level (not combined)
        result = app.meta(["-v", "foo", "-d"])
        assert result == {"verbose": True, "debug": True}

    def test_env_var_with_parse_mode(self):
        """Environment variable binding works with parse_mode."""
        import os

        app = App(parse_mode="strict", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(env_var="TEST_VERBOSE")] = False,
        ):
            result = app(tokens)
            return {"verbose": verbose, **result}

        @app.command
        def foo(*, debug: bool = False):
            return {"debug": debug}

        # Env var should still work for meta-level params
        os.environ["TEST_VERBOSE"] = "true"
        try:
            result = app.meta(["foo", "--debug"])
            assert result == {"verbose": True, "debug": True}
        finally:
            del os.environ["TEST_VERBOSE"]

    def test_help_flag_with_parse_mode(self):
        """--help works at both levels with parse_mode."""
        app = App(parse_mode="strict")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        # --help at root level
        with pytest.raises(SystemExit):
            app.meta(["--help"])

        # --help at subcommand level
        with pytest.raises(SystemExit):
            app.meta(["foo", "--help"])

    def test_version_flag_with_parse_mode(self):
        """--version works with parse_mode."""
        app = App(parse_mode="strict", version="1.0.0")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        with pytest.raises(SystemExit):
            app.meta(["--version"])

    def test_non_meta_app_with_parse_mode(self):
        """parse_mode on a non-meta app doesn't break anything."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.command
        def foo(*, debug: bool = False):
            return {"debug": debug}

        @app.command
        def bar():
            return "bar"

        result = app(["foo", "--debug"])
        assert result == {"debug": True}

        result = app(["bar"])
        assert result == "bar"

    def test_repeated_list_flag_bubbles_up(self):
        """A list flag used multiple times correctly bubbles up."""
        app = App(parse_mode="fallthrough", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            tag: list[str] | None = None,
        ):
            result = app(tokens)
            return {"tags": tag or [], **result}

        @app.command
        def foo(*, debug: bool = False):
            return {"debug": debug}

        result = app.meta(["foo", "--tag", "a", "--debug", "--tag", "b"])
        assert result == {"tags": ["a", "b"], "debug": True}

    def test_equals_syntax_with_strict_mode(self):
        """--flag=value syntax works with strict scoping."""
        app = App(parse_mode="strict", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            user: str = "default",
        ):
            result = app(tokens)
            return {"user": user, **result}

        @app.command
        def foo(*, count: int = 0):
            return {"count": count}

        result = app.meta(["--user=alice", "foo", "--count=5"])
        assert result == {"user": "alice", "count": 5}

    def test_strict_error_hint_with_equals_syntax(self):
        """Error hint works when the unknown option uses --flag=value syntax."""
        app = App(parse_mode="strict")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            app(tokens)

        @app.command
        def foo():
            pass

        with pytest.raises(UnknownOptionError, match="Did you mean to place it directly after"):
            app.meta(["foo", "--verbose=true"], exit_on_error=False)


class TestNestedMeta:
    """Tests for nested meta-of-meta apps with ``parse_mode='strict'``.

    These exercise the ``while meta and meta.default_command: meta = meta._meta``
    loop in :func:`cyclopts.core._build_strict_parent_info`, which walks the
    full meta chain to collect parent scopes for scope-aware error hints.
    """

    @staticmethod
    def _build_app():
        """Build a 3-level app: outer-meta -> inner-meta -> app -> sub.

        ``app`` is given an explicit name so assertions about the hint's
        suggested-parent name are deterministic (they don't depend on
        ``sys.argv[0]``).
        """
        app = App(name="myapp", parse_mode="strict", result_action="return_value")

        @app.meta.default
        def inner_meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            inner_flag: bool = False,
        ):
            result = app(tokens)
            out = {"inner": inner_flag}
            if isinstance(result, dict):
                out.update(result)
            return out

        @app.meta.meta.default
        def outer_meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            outer_flag: bool = False,
        ):
            result = app.meta(tokens)
            out = {"outer": outer_flag}
            if isinstance(result, dict):
                out.update(result)
            return out

        @app.command
        def sub(*, sub_flag: bool = False):
            return {"sub": sub_flag}

        return app

    def test_nested_meta_chain_is_linked(self):
        """Sanity check that ``app.meta.meta`` really is a meta-of-meta.

        Confirms ``_meta_parent`` links walk all the way back to ``app`` so
        :func:`_build_strict_parent_info` has a full chain to iterate.
        """
        app = self._build_app()
        assert app.meta._meta_parent is app
        assert app.meta.meta._meta_parent is app.meta
        # Names are derived from each default_command's function name.
        assert app.name[0] == "myapp"
        assert app.meta.name[0] == "inner-meta"
        assert app.meta.meta.name[0] == "outer-meta"

    def test_all_levels_bind_when_placed_correctly(self):
        """Each level's flag binds to its own level when placed there."""
        app = self._build_app()
        result = app.meta.meta(["--outer-flag", "--inner-flag", "sub", "--sub-flag"])
        assert result == {"outer": True, "inner": True, "sub": True}

    def test_outer_only(self):
        """Only the outermost meta's flag is set."""
        app = self._build_app()
        result = app.meta.meta(["--outer-flag", "sub"])
        assert result == {"outer": True, "inner": False, "sub": False}

    def test_inner_only(self):
        """Only the inner meta's flag is set."""
        app = self._build_app()
        result = app.meta.meta(["--inner-flag", "sub"])
        assert result == {"outer": False, "inner": True, "sub": False}

    def test_sub_only(self):
        """Only the subcommand's flag is set."""
        app = self._build_app()
        result = app.meta.meta(["sub", "--sub-flag"])
        assert result == {"outer": False, "inner": False, "sub": True}

    def test_outer_flag_after_sub_errors_with_hint(self):
        """An outer-meta-only flag after the subcommand errors in strict mode.

        The scope-aware hint points at the parent *of* the meta that owns the
        flag -- that is, ``outer-meta``'s ``_meta_parent`` is ``inner-meta``,
        so the hint suggests placing it after ``"inner-meta"`` (the position
        just before the subcommand, which is also where ``inner-meta`` forwards
        to ``app``).
        """
        app = self._build_app()
        with pytest.raises(
            UnknownOptionError,
            match=r'Unknown option: --outer-flag\. Did you mean to place it directly after "inner-meta"\?',
        ):
            app.meta.meta(["sub", "--outer-flag"], exit_on_error=False)

    def test_inner_flag_after_sub_errors_with_hint(self):
        """An inner-meta-only flag after the subcommand errors in strict mode.

        ``inner-meta``'s ``_meta_parent`` is ``app`` (name ``"myapp"``), so the
        hint points at ``"myapp"``.
        """
        app = self._build_app()
        with pytest.raises(
            UnknownOptionError,
            match=r'Unknown option: --inner-flag\. Did you mean to place it directly after "myapp"\?',
        ):
            app.meta.meta(["sub", "--inner-flag"], exit_on_error=False)

    def test_build_strict_parent_info_walks_full_chain(self):
        """Directly exercise :func:`_build_strict_parent_info`.

        When invoked from the outermost meta, the strict parent-info list
        should contain one entry per meta level in the chain (inner + outer).
        Each entry's ``argument_collection`` should contain the flag defined
        on that level.
        """
        app = self._build_app()
        # Trigger a parse so the app_stack is populated; capture mid-flight
        # via the error-hint path. An easier approach: construct the info
        # directly by driving the outer app and asking it during parse.
        # We instead simulate by invoking with a token that triggers the hint
        # and inspect the exception's attached parent info.
        try:
            app.meta.meta(["sub", "--outer-flag"], exit_on_error=False)
        except UnknownOptionError as e:
            assert e.parent_apps_with_collections is not None
            # Chain should include both meta levels.
            parent_names = [name for name, _ in e.parent_apps_with_collections]
            # inner-meta is the _meta_parent of outer-meta; myapp is the
            # _meta_parent of inner-meta. Both must appear.
            assert "inner-meta" in parent_names
            assert "myapp" in parent_names
            # The outer-meta's collection should contain --outer-flag.
            outer_ac = next(ac for name, ac in e.parent_apps_with_collections if name == "inner-meta")
            # match() raises ValueError if not found.
            outer_ac.match("--outer-flag")
            # The inner-meta's collection should contain --inner-flag.
            inner_ac = next(ac for name, ac in e.parent_apps_with_collections if name == "myapp")
            inner_ac.match("--inner-flag")
        else:
            raise AssertionError("expected UnknownOptionError")

    def test_strict_help_hides_both_meta_levels(self):
        """In strict mode, subcommand help hides flags from *both* meta levels."""
        from io import StringIO

        from rich.console import Console

        app = self._build_app()
        buf = StringIO()
        console = Console(file=buf, width=80, force_terminal=False)
        try:
            app.meta.meta(["sub", "--help"], console=console, exit_on_error=False)
        except SystemExit:
            pass
        help_text = buf.getvalue()
        assert "--outer-flag" not in help_text
        assert "--inner-flag" not in help_text
        assert "--sub-flag" in help_text


class TestVarPositionalShadowing:
    """Regression coverage for VAR_POSITIONAL (``*args``) interactions reported
    by octo-yart on PR #776. The cases below currently bind correctly; they
    exist to lock in that behavior.
    """

    def test_default_var_positional_and_subcommand_var_positional(self):
        """``app.default(*argument)`` and ``app.command sub(*argument)`` each
        bind their own tokens; the names don't collide.
        """
        app = App(result_action="return_value")

        @app.default
        def main(*argument: str):
            return ("main", argument)

        @app.command
        def sub(*argument: str):
            return ("sub", argument)

        assert app(["foo", "bar"]) == ("main", ("foo", "bar"))
        assert app(["sub", "foo", "bar"]) == ("sub", ("foo", "bar"))

    def test_meta_var_positional_and_subcommand_var_positional(self):
        """Meta's ``*argument`` (forwarding wrapper) and a sub-command's
        ``*argument`` capture different slices of the token stream.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, tuple[str, ...]] = {}

        @app.meta.default
        def meta(*argument: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)]):
            captured["meta"] = argument
            return app(argument)

        @app.command
        def sub(*argument: str):
            captured["sub"] = argument
            return argument

        result = app.meta(["sub", "foo", "bar"])
        assert captured["meta"] == ("sub", "foo", "bar")
        assert captured["sub"] == ("foo", "bar")
        assert result == ("foo", "bar")

    def test_child_var_positional_with_allow_leading_hyphen_inhibits_bubble_up(self):
        """A sub-command whose *only* positional is ``*args`` with
        ``allow_leading_hyphen=True`` claims every post-command token,
        including ones the meta would otherwise match by name.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            argument: str = "default-meta",
        ):
            captured["meta_argument"] = argument
            return app(tokens)

        @app.command
        def sub(*argument: Annotated[str, Parameter(allow_leading_hyphen=True)]):
            captured["sub_argument"] = argument
            return argument

        result = app.meta(["sub", "--argument=foo", "bar"])
        assert captured["meta_argument"] == "default-meta"
        assert captured["sub_argument"] == ("--argument=foo", "bar")
        assert result == ("--argument=foo", "bar")

    def test_meta_flag_bubbles_past_mixed_positionals(self):
        """Mixed shape: child has a non-ALH positional followed by ``*args[ALH]``.
        A meta flag like ``--verbose`` must bubble to the meta because the
        child's first positional would reject an option-like value, instead
        of being swallowed (or erroring) at the child layer.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            captured["meta_verbose"] = verbose
            return app(tokens)

        @app.command
        def sub(
            positional: str,
            *args: Annotated[str, Parameter(allow_leading_hyphen=True)],
        ):
            captured["sub_positional"] = positional
            captured["sub_args"] = args
            return positional, args

        result = app.meta(["sub", "--verbose", "hello"])
        assert captured["meta_verbose"] is True
        assert captured["sub_positional"] == "hello"
        assert captured["sub_args"] == ()
        assert result == ("hello", ())


class TestScopingRegressions:
    """Regression tests for the probe-based scoping rewrite (child-first, real parser passes)."""

    def test_combined_short_option_split_across_scopes(self):
        """``-vd`` where the child owns ``-v`` and the meta owns ``-d`` must split
        the token: meta binds debug, child binds verbose.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            debug: Annotated[bool, Parameter(name=["-d", "--debug"])] = False,
        ):
            captured["debug"] = debug
            return app(tokens)

        @app.command
        def go(*, verbose: Annotated[bool, Parameter(name=["-v", "--verbose"])] = False):
            captured["verbose"] = verbose

        app.meta(["go", "-vd"], exit_on_error=False)
        assert captured == {"debug": True, "verbose": True}

    def test_combined_short_option_child_wins(self):
        """``-vd`` where both levels define ``-v``: the child wins its flag while
        the meta binds only its own ``-d``.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            mverbose: Annotated[bool, Parameter(name=["-v", "--mverbose"])] = False,
            debug: Annotated[bool, Parameter(name=["-d", "--debug"])] = False,
        ):
            captured["mverbose"] = mverbose
            captured["debug"] = debug
            return app(tokens)

        @app.command
        def sub(*, verbose: Annotated[bool, Parameter(name=["-v", "--verbose"])] = False):
            captured["verbose"] = verbose

        app.meta(["sub", "-vd"], exit_on_error=False)
        assert captured == {"mverbose": False, "debug": True, "verbose": True}

    def test_meta_flag_between_child_option_and_value(self):
        """A meta flag interleaved between a child option and its value must
        bubble to the meta, letting the child pair its option with the value.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            mflag: bool = False,
        ):
            captured["mflag"] = mflag
            return app(tokens)

        @app.command
        def cmd(*, copt: str = "unset"):
            captured["copt"] = copt

        app.meta(["cmd", "--copt", "--mflag", "value"], exit_on_error=False)
        assert captured == {"mflag": True, "copt": "value"}

    def test_child_alh_positional_list_keeps_option_like_tokens(self):
        """A child whose positional-only ``list`` has ``allow_leading_hyphen=True``
        consumes option-like tokens itself; they must not bubble to the meta.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(name=["-v", "--verbose"])] = False,
        ):
            captured["verbose"] = verbose
            return app(tokens)

        @app.command
        def run(files: Annotated[list[str], Parameter(allow_leading_hyphen=True)], /):
            captured["files"] = files

        app.meta(["run", "a", "b", "-v"], exit_on_error=False)
        assert captured == {"verbose": False, "files": ["a", "b", "-v"]}

    def test_positional_only_list_contiguity_preserved(self):
        """Issue #763 protection applies on the hierarchical path: a
        POSITIONAL_ONLY consume-all list must not vacuum up tokens that
        appeared after a bubbled-up keyword flag.
        """
        from cyclopts.exceptions import UnusedCliTokensError

        app = App(name="myapp", result_action="return_value")

        @app.meta.default
        def meta(files: list[str], /, verbose: bool = False):
            pass

        @app.command
        def cmd():
            pass

        # 'cmd' at index 0 engages the hierarchical path; --verbose bubbles to
        # the meta, creating a gap. 'b' appeared after --verbose so `files`
        # must not consume it; it is left over and raises.
        with pytest.raises(UnusedCliTokensError):
            app.meta(["cmd", "a", "--verbose", "b"], exit_on_error=False)

    def test_var_keyword_parent_does_not_suppress_suggestion(self):
        """A ``**kwargs`` catch-all on a parent meta must not claim every unknown
        option in strict-mode error hints; the nearest-neighbor suggestion for
        the child's own parameters should still appear.
        """
        app = App(parse_mode="strict", name="myapp", result_action="return_value")

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            **kwargs: str,
        ):
            return app(tokens)

        @app.command
        def sub(*, alpha: str = "unset"):
            return alpha

        # "--alpxa" is a deliberate misspelling of "--alpha" (chosen so the
        # typos pre-commit hook doesn't auto-correct it).
        with pytest.raises(UnknownOptionError, match=r"Did you mean --alpha\?"):
            app.meta(["sub", "--alpxa", "q"], exit_on_error=False)

    def test_meta_flag_between_command_tokens(self):
        """A meta flag placed between two command tokens (``sub --verbose leaf``)
        binds to the meta, exactly like pre- and post-command placements.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
        ):
            captured["verbose"] = verbose
            return app(tokens)

        sub = App(name="sub")
        app.command(sub)

        @sub.command
        def leaf(name: str):
            captured["name"] = name
            return name

        result = app.meta(["sub", "--verbose", "leaf", "alice"], exit_on_error=False)
        assert captured == {"verbose": True, "name": "alice"}
        assert result == "alice"

    def test_combined_short_meta_flags_terminate_with_unknown_residual(self):
        """``cmd -abc`` where the meta owns ``-a`` and ``-c``: both bind and the
        leftover ``-b`` errors as unknown (formerly an infinite loop because the
        meta's multi-character claimed part ``-ac`` could never be removed from
        the child's stream).
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            aa: Annotated[bool, Parameter(name=["--aa", "-a"])] = False,
            cc: Annotated[bool, Parameter(name=["--cc", "-c"])] = False,
        ):
            captured["aa"] = aa
            captured["cc"] = cc
            return app(tokens)

        @app.command
        def cmd(*args: str):
            captured["args"] = args

        with pytest.raises(UnknownOptionError):
            app.meta(["cmd", "-abc"], exit_on_error=False)
        assert captured == {"aa": True, "cc": True}

    def test_meta_short_option_with_attached_value_not_split_by_child(self):
        """``-uroot`` (meta ``-u`` + GNU-style attached value) must bind to the
        meta even when the value contains a character matching one of the
        child's short flags (``-r``); the child's combined-short misreading of
        the token must not win.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            user: Annotated[str, Parameter(name=["--user", "-u"])] = "default",
        ):
            captured["user"] = user
            return app(tokens)

        @app.command
        def cmd(*, recursive: Annotated[bool, Parameter(name=["--recursive", "-r"])] = False):
            captured["recursive"] = recursive

        app.meta(["cmd", "-uroot"], exit_on_error=False)
        assert captured == {"user": "root", "recursive": False}

    def test_malformed_meta_option_after_command_reports_missing_value(self):
        """A valid meta flag adjacent to a meta option missing its value must
        surface the real error (missing argument for the option), not an
        "Unknown option" error for the valid flag from the child scope.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            flag: bool = False,
            opt: str | None = None,
        ):
            captured["flag"] = flag
            captured["opt"] = opt
            return app(tokens)

        @app.command
        def cmd(*args: str):
            captured["args"] = args

        with pytest.raises(MissingArgumentError):
            app.meta(["cmd", "--flag", "--opt"], exit_on_error=False)

        captured.clear()
        app.meta(["cmd", "--flag", "--opt", "value"], exit_on_error=False)
        assert captured == {"flag": True, "opt": "value", "args": ()}


class TestScopedFlatParity:
    """Differential guard for hierarchical scoping.

    When only one level defines keyword parameters, the hierarchically-scoped
    parse must bind exactly what a flat parse of the same (non-command) tokens
    would — any divergence means the scoping probes and the real parser
    passes have fallen out of agreement.
    """

    @pytest.mark.parametrize(
        "argv",
        [
            ["--verbose", "cmd", "a", "b"],
            ["cmd", "--verbose", "a", "b"],
            ["cmd", "a", "--verbose", "b"],
            ["cmd", "a", "b", "--verbose"],
            ["--name", "n", "cmd", "a", "b"],
            ["cmd", "--name", "n", "a", "b"],
            ["cmd", "a", "b", "--name", "n"],
            ["--verbose", "cmd", "--name", "n", "a"],
            ["cmd", "--name=n", "--verbose", "a"],
        ],
    )
    def test_meta_only_params_match_flat_parse(self, argv):
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: bool = False,
            name: str = "unset",
        ):
            captured["meta"] = {"verbose": verbose, "name": name}
            return app(tokens)

        @app.command
        def cmd(*args: str):
            captured["args"] = args

        app.meta(argv, exit_on_error=False)

        flat = App(name="flat", result_action="return_value")
        flat_captured: dict[str, object] = {}

        @flat.default
        def flat_main(*args: str, verbose: bool = False, name: str = "unset"):
            flat_captured["meta"] = {"verbose": verbose, "name": name}
            flat_captured["args"] = args

        flat([t for t in argv if t != "cmd"], exit_on_error=False)

        assert captured["meta"] == flat_captured["meta"]
        assert captured["args"] == flat_captured["args"]

    @pytest.mark.parametrize(
        "argv",
        [
            ["cmd", "--verbose", "a", "b"],
            ["cmd", "a", "--verbose", "b"],
            ["cmd", "a", "b", "--verbose"],
        ],
    )
    def test_child_only_params_match_flat_parse(self, argv):
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(*tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)]):
            return app(tokens)

        @app.command
        def cmd(*args: str, verbose: bool = False):
            captured["verbose"] = verbose
            captured["args"] = args

        app.meta(argv, exit_on_error=False)

        flat = App(name="flat", result_action="return_value")
        flat_captured: dict[str, object] = {}

        @flat.default
        def flat_main(*args: str, verbose: bool = False):
            flat_captured["verbose"] = verbose
            flat_captured["args"] = args

        flat(argv[1:], exit_on_error=False)

        assert captured["verbose"] == flat_captured["verbose"]
        assert captured["args"] == flat_captured["args"]


class TestForwardedDelimiter:
    """A meta level's captured tokens are forwarded to another parse; the
    end-of-options delimiter must survive forwarding so the inner parse still
    sees post-delimiter tokens as protected.
    """

    def test_meta_forwarding_preserves_delimiter(self):
        """``cmd -- -pvn``: the forwarded stream keeps ``--`` so the child
        binds ``-pvn`` positionally instead of as its ``-p`` option.
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(*tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)]):
            captured["forwarded"] = tokens
            return app(tokens)

        @app.command
        def cmd(*args: str, opt: Annotated[str, Parameter(name=["--opt", "-p"])] = "unset"):
            captured["args"] = args
            captured["opt"] = opt

        app.meta(["cmd", "--", "w0", "-pvn"], exit_on_error=False)
        assert captured["forwarded"] == ("cmd", "--", "w0", "-pvn")
        assert captured["args"] == ("w0", "-pvn")
        assert captured["opt"] == "unset"

    def test_flat_meta_forwarding_preserves_delimiter(self):
        """The delimiter also survives when hierarchical scoping does not
        engage (e.g. a shadowed ``-h`` pseudo-command cuts command
        discovery short, so the meta binds via the flat path).
        """
        app = App(name="myapp", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def meta(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            host: Annotated[bool, Parameter(name=["--host", "-h"])] = False,
        ):
            captured["host"] = host
            return app(tokens)

        @app.command
        def cmd(*args: str):
            captured["args"] = args

        app.meta(["-h", "cmd", "w2", "--", "--opt", "-x"], exit_on_error=False)
        assert captured["host"] is True
        assert captured["args"] == ("w2", "--opt", "-x")

    def test_leaf_command_still_consumes_delimiter(self):
        """A leaf command (even with an allow_leading_hyphen ``*args``) keeps
        standard CLI behavior: the delimiter is a marker, not a value.
        """
        app = App(name="myapp", result_action="return_value")

        @app.default
        def main(*args: Annotated[str, Parameter(allow_leading_hyphen=True)]):
            return args

        assert app(["w0", "--", "-x"], exit_on_error=False) == ("w0", "-x")


class TestMergedShortNamespace:
    """Combined short-option tokens are resolved against the MERGED flag
    namespace of meta + child (child wins collisions after its command), with
    standard GNU rules: flags consume their character, the first value-taking
    option absorbs the remainder (or the next token) as its value, unknown
    characters are reported by the child.
    """

    @staticmethod
    def _build():
        app = App(name="demo", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def main(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(name=["--verbose", "-v"])] = False,
            user: Annotated[str, Parameter(name=["--user", "-u"])] = "nobody",
        ):
            captured["verbose"] = verbose
            captured["user"] = user
            return app(tokens)

        @app.command
        def cmd(
            *,
            extract: Annotated[bool, Parameter(name=["--extract", "-x"])] = False,
            file: Annotated[bool, Parameter(name=["--file", "-f"])] = False,
        ):
            captured["extract"] = extract
            captured["file"] = file

        return app, captured

    def test_mixed_combined_flags_across_scopes(self):
        """tar-style ``-xvf``: child and meta flags freely combined in one token."""
        app, captured = self._build()
        app.meta(["cmd", "-xvf"], exit_on_error=False)
        assert captured == {"verbose": True, "user": "nobody", "extract": True, "file": True}

    def test_meta_attached_value_after_child_flag(self):
        """``-xuroot``: child flag, then meta option absorbing the remainder as
        its attached value — even though 'r' would match nothing and 'o'/'t'
        are unknown; the value-taking option ends the scan.
        """
        app, captured = self._build()
        app.meta(["cmd", "-xuroot"], exit_on_error=False)
        assert captured == {"verbose": False, "user": "root", "extract": True, "file": False}

    def test_meta_option_takes_next_token_after_combined(self):
        """``-xu alice``: the meta option ends the token with no remainder, so
        the next stream token is its value.
        """
        app, captured = self._build()
        app.meta(["cmd", "-xu", "alice"], exit_on_error=False)
        assert captured == {"verbose": False, "user": "alice", "extract": True, "file": False}

    def test_unknown_residual_char_errors(self):
        """``-xvz``: known characters bind at their owners; the unknown ``-z``
        is reported by the child.
        """
        app, captured = self._build()
        with pytest.raises(UnknownOptionError, match="-z"):
            app.meta(["cmd", "-xvz"], exit_on_error=False)

    def test_meta_option_missing_value_in_combined(self):
        """``-xu`` at end of stream: proper missing-argument error at the meta."""
        app, captured = self._build()
        with pytest.raises(MissingArgumentError, match="-u"):
            app.meta(["cmd", "-xu"], exit_on_error=False)

    @pytest.mark.parametrize("argv", [["cmd", "-zu"], ["cmd", "-zv", "--verbose"]])
    def test_unknown_first_char_reported_intact(self, argv):
        """A token whose first character is unknown is not a combined-short
        group, so the child reports it whole instead of the meta claiming a
        later character (issue #1039).
        """
        app, captured = self._build()
        with pytest.raises(UnknownOptionError) as exc_info:
            app.meta(argv, exit_on_error=False, print_error=False)
        assert str(exc_info.value) == f"Unknown option: {argv[1]}. -z is not a recognized option."

    @staticmethod
    def _build_nested():
        app = App(name="demo", result_action="return_value")
        captured: dict[str, object] = {}

        @app.command
        def cmd(*, file: Annotated[bool, Parameter(name=["--file", "-f"])] = False):
            captured["file"] = file

        @app.meta.default
        def inner(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            quiet: Annotated[bool, Parameter(name=["--quiet", "-q"])] = False,
            output: Annotated[str, Parameter(name=["--output", "-o"])] = "text",
        ):
            captured["quiet"] = quiet
            captured["output"] = output
            return app(tokens)

        @app.meta.meta.default
        def outer(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(name=["--verbose", "-v"])] = False,
        ):
            captured["verbose"] = verbose
            return app.meta(tokens)

        return app, captured

    @pytest.mark.parametrize(
        "flags, expected",
        [
            ("-qv", {"quiet": True, "verbose": True, "output": "text", "file": False}),
            ("-fqv", {"quiet": True, "verbose": True, "output": "text", "file": True}),
            ("-qvojson", {"quiet": True, "verbose": True, "output": "json", "file": False}),
            ("-fovjson", {"quiet": False, "verbose": False, "output": "vjson", "file": True}),
        ],
    )
    def test_nested_meta_letters_are_known(self, flags, expected):
        """An intermediate meta's short flags count as known in the outer
        meta's scan: they neither trip the unknown-first-character rule nor
        let the outer meta claim letters of the intermediate's attached value.
        """
        app, captured = self._build_nested()
        app.meta.meta(["cmd", flags], exit_on_error=False)
        assert captured == expected

    @pytest.mark.parametrize(
        "argv, expected",
        [
            (["cmd", "-v"], {"outer_v": True, "inner_v": False, "outer_o": "", "inner_o": "", "file": False}),
            (["cmd", "-fv"], {"outer_v": True, "inner_v": False, "outer_o": "", "inner_o": "", "file": True}),
            (["cmd", "-o", "x"], {"outer_v": False, "inner_v": False, "outer_o": "x", "inner_o": "", "file": False}),
            (["cmd", "-fox"], {"outer_v": False, "inner_v": False, "outer_o": "x", "inner_o": "", "file": True}),
        ],
    )
    def test_nested_meta_shared_letter_outer_wins(self, argv, expected):
        """When nested metas share a short letter, a combined token binds it
        at the same level as the standalone option (the outer meta).
        """
        app = App(name="demo", result_action="return_value")
        captured: dict[str, object] = {}

        @app.command
        def cmd(*, file: Annotated[bool, Parameter(name=["--file", "-f"])] = False):
            captured["file"] = file

        @app.meta.default
        def inner(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            inner_v: Annotated[bool, Parameter(name=["--inner-v", "-v"])] = False,
            inner_o: Annotated[str, Parameter(name=["--inner-o", "-o"])] = "",
        ):
            captured["inner_v"] = inner_v
            captured["inner_o"] = inner_o
            return app(tokens)

        @app.meta.meta.default
        def outer(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            outer_v: Annotated[bool, Parameter(name=["--outer-v", "-v"])] = False,
            outer_o: Annotated[str, Parameter(name=["--outer-o", "-o"])] = "",
        ):
            captured["outer_v"] = outer_v
            captured["outer_o"] = outer_o
            return app.meta(tokens)

        app.meta.meta(argv, exit_on_error=False)
        assert captured == expected

    @staticmethod
    def _build_multi_token():
        app = App(name="demo", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def main(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(name=["--verbose", "-v"])] = False,
            quiet: Annotated[bool, Parameter(name=["--quiet", "-q"])] = False,
            wide: Annotated[bool, Parameter(name=["--wide", "-w"])] = False,
            meta_x: Annotated[bool, Parameter(name=["--meta-x", "-x"])] = False,
            point: Annotated[tuple[int, int] | None, Parameter(name=["--point", "-p"])] = None,
            tags: Annotated[list[str] | None, Parameter(name=["--tag", "-t"], consume_multiple=True)] = None,
        ):
            captured.update(verbose=verbose, quiet=quiet, wide=wide, meta_x=meta_x, point=point, tags=tags)
            return app(tokens)

        @app.command
        def cmd(pos: str = "", *, extract: Annotated[bool, Parameter(name=["--extract", "-x"])] = False):
            captured["pos"] = pos
            captured["extract"] = extract

        return app, captured

    @pytest.mark.parametrize(
        "argv, expected",
        [
            (["cmd", "-vp", "1", "2"], {"verbose": True, "point": (1, 2)}),
            (["cmd", "-vp1", "2"], {"verbose": True, "point": (1, 2)}),
            (["cmd", "-xp", "1", "2"], {"extract": True, "point": (1, 2)}),
            (["cmd", "-vt", "a", "b"], {"verbose": True, "tags": ["a", "b"]}),
            (["cmd", "-vt", "a", "b", "--", "c"], {"verbose": True, "tags": ["a", "b"], "pos": "c"}),
            (["cmd", "-tkey=val", "more"], {"tags": ["key=val", "more"]}),
            (["cmd", "-vtkey=val", "more"], {"verbose": True, "tags": ["key=val", "more"]}),
            # The follower is a combined token sharing ``-x`` with the child: the child's ``-x`` wins.
            (["cmd", "-vq", "-wx"], {"verbose": True, "quiet": True, "wide": True, "extract": True}),
            (["cmd", "-vp", "1", "2", "-wx"], {"verbose": True, "point": (1, 2), "wide": True, "extract": True}),
        ],
    )
    def test_meta_multi_token_option_in_combined(self, argv, expected):
        """A meta option ending a combined token takes as many following tokens
        as it would standalone, not exactly one (formerly ``-vt a b`` bound
        ``tags=['a']`` and gave ``b`` to the child's positional).
        """
        app, captured = self._build_multi_token()
        app.meta(argv, exit_on_error=False)
        defaults = {"verbose": False, "quiet": False, "wide": False, "meta_x": False, "point": None, "tags": None}
        assert captured == {**defaults, "pos": "", "extract": False, **expected}

    def test_meta_multi_token_option_in_combined_missing_value(self):
        """Too few values for the meta option: the meta reports it."""
        app, _ = self._build_multi_token()
        with pytest.raises(MissingArgumentError, match="-p requires 2"):
            app.meta(["cmd", "-vp", "1"], exit_on_error=False, print_error=False)

    @pytest.mark.parametrize(
        "flags, expected",
        [
            ("-vn=sue", {"verbose": True, "user": "nobody", "name": "sue", "count": 0}),
            ("-vc=-1", {"verbose": True, "user": "nobody", "name": "", "count": -1}),
            ("-xu=nan", {"verbose": False, "user": "nan", "name": "", "count": 0}),
        ],
    )
    def test_combined_with_equals_value(self, flags, expected):
        """A combined token whose value is attached with ``=`` (``-vn=bob``)
        still goes through the merged scan, so no level misreads the other's
        letters (formerly ``-vn=sue`` bound ``user='e'``).
        """
        app = App(name="demo", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def main(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(name=["--verbose", "-v"])] = False,
            user: Annotated[str, Parameter(name=["--user", "-u"])] = "nobody",
        ):
            captured["verbose"] = verbose
            captured["user"] = user
            return app(tokens)

        @app.command
        def cmd(
            *,
            extract: Annotated[bool, Parameter(name=["--extract", "-x"])] = False,
            name: Annotated[str, Parameter(name=["--name", "-n"])] = "",
            count: Annotated[int, Parameter(name=["--count", "-c"])] = 0,
        ):
            captured["name"] = name
            captured["count"] = count

        app.meta(["cmd", flags], exit_on_error=False)
        assert captured == expected

    @pytest.mark.parametrize("parse_mode", ["fallthrough", "strict"])
    @pytest.mark.parametrize("token, expected", [("-vu=sue", "sue"), ("-vu=", ""), ("-vu==sue", "=sue")])
    def test_combined_with_equals_value_before_command(self, parse_mode, token, expected):
        """The meta parses its leading tokens twice; only one ``=`` is the separator."""
        app = App(name="demo", result_action="return_value", parse_mode=parse_mode)

        @app.command
        def cmd():
            pass

        @app.meta.default
        def main(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(name="-v")] = False,
            user: Annotated[str, Parameter(name="-u")] = "nobody",
        ):
            return tokens, verbose, user

        assert app.meta([token, "cmd"], exit_on_error=False) == (("cmd",), True, expected)

    @pytest.mark.parametrize(
        "flags, expected",
        [
            ("-xv=false", {"verbose": False, "user": "nobody", "quiet": 0, "extract": True}),
            ("-xv=true", {"verbose": True, "user": "nobody", "quiet": 0, "extract": True}),
            ("-vx=false", {"verbose": True, "user": "nobody", "quiet": 0, "extract": False}),
            ("-xq=3", {"verbose": False, "user": "nobody", "quiet": 3, "extract": True}),
        ],
    )
    def test_combined_flag_with_equals_value(self, flags, expected):
        """A ``=value`` after a flag in a combined token belongs to that flag."""
        app = App(name="demo", result_action="return_value")
        captured: dict[str, object] = {}

        @app.meta.default
        def main(
            *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
            verbose: Annotated[bool, Parameter(name=["--verbose", "-v"])] = False,
            user: Annotated[str, Parameter(name=["--user", "-u"])] = "nobody",
            quiet: Annotated[int, Parameter(name=["--quiet", "-q"], count=True)] = 0,
        ):
            captured.update(verbose=verbose, user=user, quiet=quiet)
            return app(tokens)

        @app.command
        def cmd(*, extract: Annotated[bool, Parameter(name=["--extract", "-x"])] = False):
            captured["extract"] = extract

        app.meta(["cmd", flags], exit_on_error=False)
        assert captured == expected
