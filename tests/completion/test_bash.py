"""Tests for bash completion script generation."""

import subprocess
import textwrap
from pathlib import Path
from typing import Annotated, Literal

import pytest
from attrs import define

from cyclopts import App, Parameter
from cyclopts.completion.bash import generate_completion_script

from .apps import (
    app_basic,
    app_deploy,
    app_disabled_negative,
    app_enum,
    app_list_annotated_path,
    app_list_path,
    app_multiple_positionals,
    app_negative,
    app_nested,
    app_path,
    app_positional_literal,
    app_positional_path,
    app_var_keyword,
)


def test_generate_completion_script_invalid_prog_name():
    """Test that invalid prog_name raises ValueError."""
    with pytest.raises(ValueError, match="Invalid prog_name"):
        generate_completion_script(app_basic, "invalid prog")

    with pytest.raises(ValueError, match="Invalid prog_name"):
        generate_completion_script(app_basic, "")

    with pytest.raises(ValueError, match="Invalid prog_name"):
        generate_completion_script(app_basic, "prog$name")


def test_generate_completion_script_creates_script():
    """Test that bash completion generates a script."""
    script = generate_completion_script(app_basic, "basic")
    assert script
    assert "# Bash completion for basic" in script
    assert "complete -F _basic basic" in script


def test_basic_option_completion(bash_tester):
    """Test basic option name completion."""
    tester = bash_tester(app_basic, "basic")

    assert "--verbose" in tester.completion_script
    assert "--count" in tester.completion_script
    assert "--help" in tester.completion_script


def test_command_completion(bash_tester):
    """Test command completion."""
    tester = bash_tester(app_basic, "basic")

    assert "deploy" in tester.completion_script


def test_literal_value_completion(bash_tester):
    """Test Literal type value completion."""
    tester = bash_tester(app_basic, "basic")

    assert "dev" in tester.completion_script
    assert "staging" in tester.completion_script
    assert "prod" in tester.completion_script


def test_enum_value_completion(bash_tester):
    """Test Enum type value completion."""
    tester = bash_tester(app_enum, "enumapp")

    assert "fast" in tester.completion_script
    assert "slow" in tester.completion_script


def test_nested_subcommand_completion(bash_tester):
    """Test nested subcommand completion."""
    tester = bash_tester(app_nested, "nested")

    assert "config" in tester.completion_script
    assert "get" in tester.completion_script
    assert "set" in tester.completion_script


def test_path_completion_action(bash_tester):
    """Test that Path types trigger file completion."""
    tester = bash_tester(app_path, "pathapp")

    assert tester.validate_script_syntax()


def test_negative_flag_completion(bash_tester):
    """Test negative flag handling."""
    tester = bash_tester(app_negative, "negapp")

    assert "--verbose" in tester.completion_script
    assert "--no-verbose" in tester.completion_script
    assert "--colors" in tester.completion_script
    assert "--no-colors" in tester.completion_script


def test_disabled_negative_flag_completion(bash_tester):
    """Test that negative flags are not generated when disabled via App default_parameter."""
    tester = bash_tester(app_disabled_negative, "disabledneg")

    assert "--param" in tester.completion_script
    assert "--empty-param" not in tester.completion_script


def test_script_syntax_validation(bash_tester):
    """Test that generated script has valid bash syntax."""
    tester = bash_tester(app_basic, "basic")

    assert tester.validate_script_syntax()


def test_completion_function_naming(bash_tester):
    """Test that completion function uses correct naming convention."""
    tester = bash_tester(app_basic, "myapp")

    assert "_myapp" in tester.completion_script or "_myapp_completion" in tester.completion_script
    assert "complete -F" in tester.completion_script


def test_special_characters_in_choices(bash_tester):
    """Test that special characters in choices are properly escaped."""
    app = App(name="special")

    @app.default
    def main(
        value: Annotated[
            Literal["normal", "with space", "with'quote", "with$dollar"],
            Parameter(help="Test value"),
        ] = "normal",
    ):
        """Test app with special characters."""
        pass

    tester = bash_tester(app, "special")
    assert tester.validate_script_syntax()


def test_help_descriptions(bash_tester):
    """Test that completion script contains relevant option and command names.

    Note: Bash completion uses a minimal format (compgen -W) without descriptions,
    unlike zsh/fish which support inline descriptions.
    """
    tester = bash_tester(app_basic, "basic")

    assert "--verbose" in tester.completion_script
    assert "deploy" in tester.completion_script


def test_description_escaping(bash_tester):
    """Test that descriptions with special chars are properly escaped."""
    app = App(name="escape_test")

    @app.default
    def main(
        param1: Annotated[str, Parameter(help="Test 'single' quotes")] = "",
        param2: Annotated[str, Parameter(help='Test "double" quotes')] = "",
        param3: Annotated[str, Parameter(help="Test $variable and `backticks`")] = "",
    ):
        """Test app."""

    tester = bash_tester(app, "escape_test")
    assert tester.validate_script_syntax()


def test_special_chars_in_literal_choices(bash_tester):
    """Test that Literal choices with special characters are properly escaped."""
    app = App(name="special_choices")

    @app.default
    def main(
        choice: Annotated[Literal["foo bar", "baz()", "test[1]"], Parameter()] = "foo bar",
    ):
        """Test app with special chars in choices."""

    tester = bash_tester(app, "special_choices")
    assert tester.validate_script_syntax()


def test_unicode_in_descriptions(bash_tester):
    """Test that apps with Unicode descriptions generate valid bash syntax.

    Note: Bash completion doesn't include descriptions, so we only verify
    syntax validity and presence of the options.
    """
    app = App(name="unicode_test")

    @app.default
    def main(
        emoji: Annotated[str, Parameter(help="Enable 🚀 rocket mode")] = "",
        chinese: Annotated[str, Parameter(help="中文描述")] = "",
        arabic: Annotated[str, Parameter(help="وصف بالعربية")] = "",
    ):
        """Test app with Unicode."""

    tester = bash_tester(app, "unicode_test")
    assert "--emoji" in tester.completion_script
    assert tester.validate_script_syntax()


def test_deeply_nested_commands(bash_tester):
    """Test completion for deeply nested commands (3+ levels)."""
    root = App(name="root")
    level1 = App(name="level1")
    level2 = App(name="level2")
    level3 = App(name="level3")

    @level3.command
    def action(value: str):
        """Perform action at level 3."""
        pass

    level2.command(level3)
    level1.command(level2)
    root.command(level1)

    tester = bash_tester(root, "root")

    assert "level1" in tester.completion_script
    assert "level2" in tester.completion_script
    assert "level3" in tester.completion_script
    assert "action" in tester.completion_script
    assert tester.validate_script_syntax()


def test_nested_command_disambiguation(bash_tester):
    """Test that nested commands are properly disambiguated.

    This test verifies that the helper function correctly distinguishes between
    commands with overlapping names (e.g., 'config get' vs 'admin get').
    """
    root = App(name="myapp")

    config = App(name="config")
    admin = App(name="admin")

    @config.command(name="get")
    def config_get(key: Annotated[str, Parameter(help="Config key")] = ""):
        """Get config value."""
        pass

    @config.command(name="set")
    def config_set(key: str = "", value: str = ""):
        """Set config value."""
        pass

    @admin.command(name="get")
    def admin_get(user: Annotated[str, Parameter(help="Username")] = ""):
        """Get admin user."""
        pass

    root.command(config)
    root.command(admin)

    tester = bash_tester(root, "myapp")

    script = tester.completion_script

    assert "cmd_path" in script, "Should use command path detection"

    config_lines = [line for line in script.split("\n") if "config" in line.lower()]
    admin_lines = [line for line in script.split("\n") if "admin" in line.lower()]

    assert any("config" in line for line in config_lines), "Should have config-specific completions"
    assert any("admin" in line for line in admin_lines), "Should have admin-specific completions"

    assert tester.validate_script_syntax()


def test_helper_function_generation(bash_tester):
    """Test that command path detection logic works correctly.

    Note: Bash always generates cmd_path detection logic (even for root-only apps)
    unlike fish which conditionally generates helper functions. This is fine since
    the logic is minimal and doesn't hurt performance.
    """
    root_only = App(name="rootonly")

    @root_only.default
    def main(verbose: bool = False):
        """Root only app."""
        pass

    tester_root = bash_tester(root_only, "rootonly")
    assert tester_root.validate_script_syntax()

    nested = App(name="nested")
    sub = App(name="sub")

    @sub.default
    def action():
        """Sub action."""
        pass

    nested.command(sub)

    tester_nested = bash_tester(nested, "nested")
    assert "cmd_path" in tester_nested.completion_script
    assert tester_nested.validate_script_syntax()


def test_optional_path_completion(bash_tester):
    """Test that Optional[Path] and Path | None generate file completion."""
    tester = bash_tester(app_path, "pathapp")

    assert "compgen -f" in tester.completion_script or "compgen -d" in tester.completion_script


def test_no_file_completion_for_strings(bash_tester):
    """Test that string options don't default to file completion."""
    app = App(name="strtest")

    @app.default
    def main(
        name: Annotated[str, Parameter(help="Name")] = "default",
    ):
        """Test app."""

    tester = bash_tester(app, "strtest")
    assert tester.validate_script_syntax()


def test_empty_iterable_flag_completion(bash_tester):
    """Test that --empty-* flags for list parameters are treated as flags.

    Regression test for issue where --empty-items on list[str] parameters
    would expect a value instead of being treated as a flag.
    """
    app = App(name="listapp")

    @app.command
    def process(
        items: Annotated[list[str], Parameter(help="Items to process")],
        tags: Annotated[list[str] | None, Parameter(help="Optional tags")] = None,
    ):
        """Process items."""
        pass

    tester = bash_tester(app, "listapp")

    assert "--items" in tester.completion_script
    assert "--empty-items" in tester.completion_script
    assert "--tags" in tester.completion_script
    assert "--empty-tags" in tester.completion_script

    lines = tester.completion_script.split("\n")
    options_line = None
    for line in lines:
        if "options_with_values" in line:
            options_line = line
            break

    if options_line:
        assert "--empty-items" not in options_line, "Empty flags should not be in options_with_values"
        assert "--empty-tags" not in options_line, "Empty flags should not be in options_with_values"

    assert tester.validate_script_syntax()


def test_helper_function_skips_option_values(bash_tester):
    """Test that helper function correctly identifies and skips option values.

    Critical bug fix test: ensures that when building command path,
    the helper function skips values for options that take arguments.
    Without this, 'myapp --config file.yaml subcommand' would incorrectly
    extract [file.yaml, subcommand] instead of [subcommand].
    """
    app = App(name="myapp")
    sub = App(name="sub")

    @sub.default
    def action():
        """Subcommand action."""
        pass

    @app.default
    def main(
        config: Annotated[str, Parameter(help="Config file path")],
        verbose: bool = False,
    ):
        """Main app."""
        pass

    app.command(sub)

    tester = bash_tester(app, "myapp")
    script = tester.completion_script

    assert "options_with_values" in script, "Helper should track options that take values"
    assert "--config" in script or "config" in script

    lines = script.split("\n")
    options_line = None
    for line in lines:
        if "options_with_values" in line and "local" in line:
            options_line = line
            break

    assert options_line is not None, "Should have a line setting options_with_values"
    assert "--config" in options_line or "config" in options_line, "Should include --config in options_with_values"
    assert "--verbose" not in options_line, "Flags should not be in options_with_values"

    skip_check = [line for line in lines if "skip_next" in line]
    assert len(skip_check) > 0, "Helper should use skip_next logic to skip option values"

    assert tester.validate_script_syntax()


def test_positional_literal_completion(bash_tester):
    """Test that positional Literal arguments generate completions.

    Regression test for issue #605: positional Literal arguments should
    suggest their choices in bash completion.
    """
    tester = bash_tester(app_positional_literal, "poslit")

    assert "foo" in tester.completion_script
    assert "bar" in tester.completion_script
    assert "baz" in tester.completion_script
    assert tester.validate_script_syntax()


@pytest.mark.parametrize("with_option", [False, True])
def test_single_positional_choices_stop_once_filled(bash_tester, with_option):
    """A command's only positional offers its choices for one slot, not every word after it."""
    app = App(name="prog")

    if with_option:

        @app.command(name="cmd")
        def cmd_with_option(env: Literal["dev", "prod"], *, region: Literal["us", "eu"] = "us"):
            pass

    else:

        @app.command
        def cmd(env: Literal["dev", "prod"]):
            pass

    tester = bash_tester(app, "prog")
    assert sorted(tester.get_completions("prog cmd ")) == ["dev", "prod"]
    assert tester.get_completions("prog cmd dev ") == []
    if with_option:
        assert sorted(tester.get_completions("prog cmd --region ")) == ["eu", "us"]
        assert sorted(tester.get_completions("prog cmd --region us ")) == ["dev", "prod"]
        assert tester.get_completions("prog cmd dev --region us ") == []


def test_single_positional_path_stops_once_filled(bash_tester, tmp_path):
    (tmp_path / "ab.txt").write_text("x")
    tester = bash_tester(app_positional_path, "pathpos")
    assert tester.get_completions("pathpos process a") == ["ab.txt"]
    assert tester.get_completions("pathpos process ab.txt a") == []


def test_positional_counted_after_single_dash_long_flag(bash_tester):
    """``-force`` is one flag, not ``-e`` with a value."""
    app = App(name="prog")

    @app.command
    def cmd(
        env: Literal["dev", "prod"],
        *,
        force: Annotated[bool, Parameter(name="-force")] = False,
        verbose: Annotated[bool, Parameter(alias="-v")] = False,
        extra: Annotated[str, Parameter(alias="-e")] = "",
    ):
        pass

    tester = bash_tester(app, "prog")
    assert sorted(tester.get_completions("prog cmd -force ")) == ["dev", "prod"]
    assert tester.get_completions("prog cmd -force dev ") == []


def test_single_positional_offered_after_combined_short_options(bash_tester):
    """The value of a combined short option (``-vn VALUE``) is not a positional."""
    app = App(name="prog")

    @app.command
    def cmd(
        env: Literal["dev", "prod"],
        *,
        verbose: Annotated[bool, Parameter(alias="-v")] = False,
        num: Annotated[int, Parameter(alias=("-n", "-level"))] = 0,
    ):
        pass

    tester = bash_tester(app, "prog")
    for options in ("-vn 3", "-vn3", "-n3", "-vn=3", "-level 3"):
        assert sorted(tester.get_completions(f"prog cmd {options} ")) == ["dev", "prod"]
        assert tester.get_completions(f"prog cmd {options} dev ") == []


@pytest.mark.parametrize(
    "option",
    ["--url http://localhost:80", "--url=http://localhost:80", "--url :80", "--url a@b", "--env K=V"],
)
def test_single_positional_offered_after_split_option_value(bash_tester, option):
    """A value that bash 4+ splits at ``=``, ``:`` or ``@`` is still one value."""
    app = App(name="prog")

    @app.command
    def cmd(target: Literal["dev", "prod"], *, url: str = "", env: dict[str, str] | None = None):
        pass

    tester = bash_tester(app, "prog")
    assert sorted(tester.get_completions(f"prog cmd {option} ")) == ["dev", "prod"]
    assert tester.get_completions(f"prog cmd {option} dev ") == []


@pytest.mark.parametrize("option", ["--env.key V", "--num_workers 3", "--other x"])
def test_single_positional_offered_after_unlisted_option(bash_tester, option):
    """A long option the script can't list (dict key, underscore spelling, ``**kwargs``) takes a value."""
    app = App(name="prog")

    @app.command
    def cmd(
        target: Literal["dev", "prod"],
        *,
        env: dict[str, str] | None = None,
        num_workers: int = 1,
        verbose: bool = False,
        **kwargs: str,
    ):
        pass

    tester = bash_tester(app, "prog")
    assert sorted(tester.get_completions(f"prog cmd {option} ")) == ["dev", "prod"]
    assert tester.get_completions(f"prog cmd {option} dev ") == []
    for flag in ("--verbose", "--no-verbose"):
        assert tester.get_completions(f"prog cmd {flag} dev ") == []


@pytest.mark.parametrize("flag", ["--dry-run", "--dry_run", "--no_dry_run"])
def test_positional_counted_after_underscore_flag(bash_tester, flag):
    """A flag takes no value in its underscore spelling either."""
    app = App(name="prog")

    @app.command
    def cmd(src: Literal["dev", "prod"], dst: Literal["east", "west"], *, dry_run: bool = False):
        pass

    tester = bash_tester(app, "prog")
    assert sorted(tester.get_completions(f"prog cmd {flag} dev ")) == ["east", "west"]


def test_single_positional_offered_after_launcher_positional(bash_tester):
    """A meta app's positional precedes the command name, so it doesn't fill the command's slot."""
    app = App(name="prog")

    @app.command
    def cmd(env: Literal["dev", "prod"]):
        pass

    @app.meta.default
    def launcher(user: str, /, *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)]):
        pass

    tester = bash_tester(app.meta, "prog")
    assert sorted(tester.get_completions("prog bob cmd ")) == ["dev", "prod"]
    assert tester.get_completions("prog bob cmd dev ") == []


def test_multiple_positional_literal_position_aware(bash_tester):
    """Test that multiple positional Literals complete position-aware choices.

    When a command has multiple positional arguments with distinct choice sets,
    the completion should only suggest choices for the current position, not
    all choices from all positionals.

    This test validates that the generated bash script uses a case statement
    to provide position-aware completion rather than combining all choices.
    """
    tester = bash_tester(app_multiple_positionals, "multipos")
    script = tester.completion_script

    # Should use positional_count variable for position tracking
    assert "positional_count" in script

    # Should use case statement for position-aware completion
    assert "case ${positional_count} in" in script

    # Position 0 should offer first parameter choices
    assert "0)" in script
    # Should have first positional choices in position 0
    lines = script.split("\n")
    in_case_0 = False
    found_first_choices = False
    for i, line in enumerate(lines):
        if "case ${positional_count}" in line:
            in_case_0 = True
        elif in_case_0 and "0)" in line:
            # Check lines until we hit ";;"
            case_content = []
            for j in range(i + 1, min(i + 10, len(lines))):
                if ";;" in lines[j]:
                    break
                case_content.append(lines[j])
            case_str = "\n".join(case_content)

            if "red" in case_str and "blue" in case_str:
                found_first_choices = True
                # Make sure cat/dog aren't in the same case
                assert "cat" not in case_str
                assert "dog" not in case_str
            break

    assert found_first_choices, "First positional choices not found in position 0"

    # Position 1 should offer second parameter choices
    assert "1)" in script
    in_case_1 = False
    found_second_choices = False
    for i, line in enumerate(lines):
        if in_case_1 and "1)" in line:
            # Check lines until we hit ";;"
            case_content = []
            for j in range(i + 1, min(i + 10, len(lines))):
                if ";;" in lines[j]:
                    break
                case_content.append(lines[j])
            case_str = "\n".join(case_content)

            if "cat" in case_str and "dog" in case_str:
                found_second_choices = True
                # Make sure red/blue aren't in the same case
                assert "red" not in case_str
                assert "blue" not in case_str
            break
        elif "case ${positional_count}" in line:
            in_case_1 = True

    assert found_second_choices, "Second positional choices not found in position 1"

    assert tester.validate_script_syntax()


def test_positional_with_keyword_options(bash_tester):
    """Test positional completion when command also has keyword-only options.

    Regression test: When a command has both positional arguments and keyword-only
    options that take values (like --environment), completion after the command name
    should suggest the positional choices, not empty.

    For example:
    - 'deploy deploy <TAB>' should suggest ['web', 'api', 'worker']
    - 'deploy deploy --environment <TAB>' should suggest ['dev', 'staging', 'prod']

    This ensures the case "$prev" default (*) case handles positionals correctly.
    """
    tester = bash_tester(app_deploy, "deploy")
    script = tester.completion_script

    # Should have a case statement that switches on the previous word.
    # The dispatch key is now ``$_value_prev`` (resolved through ``=`` for
    # ``--opt=value`` form), but it still represents the same prev-word
    # logic.
    assert 'case "$_value_prev"' in script or 'case "${prev}"' in script

    # Should suggest positional choices in the script
    assert "web" in script
    assert "api" in script
    assert "worker" in script

    # Should also have environment option completion
    assert "--environment" in script
    assert "dev" in script
    assert "staging" in script
    assert "prod" in script

    assert tester.validate_script_syntax()


def test_positional_not_treated_as_command(bash_tester):
    """Test that positional argument values are not mistaken for subcommands.

    Regression test: When a command takes positional arguments, those argument
    values should not be added to cmd_path (command hierarchy). For example,
    'deploy production us-east' should be recognized as the 'deploy' command
    with two positionals, NOT as command path ['deploy', 'production'].

    This was a critical bug where the second positional would fail to complete
    because 'production' was incorrectly treated as a subcommand.
    """
    import subprocess
    from typing import Literal

    app = App(name="deploy")

    @app.command
    def deploy(
        environment: Literal["production", "staging"],
        region: Literal["us-east", "us-west", "eu"],
        /,
    ):
        """Deploy to environment and region."""
        pass

    tester = bash_tester(app, "cyclopts-demo")
    script = tester.completion_script

    # Should have all_commands list that only includes "deploy"
    assert "all_commands" in script
    assert "deploy" in script

    # Test that 'production' and 'staging' are NOT in all_commands
    # (they're positional values, not commands)
    lines = script.split("\n")
    all_commands_line = None
    for line in lines:
        if "local all_commands=" in line:
            all_commands_line = line
            break

    assert all_commands_line is not None
    assert "production" not in all_commands_line
    assert "staging" not in all_commands_line
    assert "us-east" not in all_commands_line

    # Verify the completion actually works with a bash subprocess test
    test_script = f"""
source /dev/stdin << 'COMPLETION_SCRIPT'
{script}
COMPLETION_SCRIPT

# Simulate: cyclopts-demo deploy production <TAB>
COMP_WORDS=(cyclopts-demo deploy production "")
COMP_CWORD=3
_cyclopts_demo

# Should get region completions
if [ ${{#COMPREPLY[@]}} -eq 0 ]; then
    echo "FAIL: No completions"
    exit 1
fi

# Check that we got the expected completions
found_useast=0
found_uswest=0
found_eu=0
for item in "${{COMPREPLY[@]}}"; do
    if [ "$item" = "us-east" ]; then found_useast=1; fi
    if [ "$item" = "us-west" ]; then found_uswest=1; fi
    if [ "$item" = "eu" ]; then found_eu=1; fi
done

if [ $found_useast -eq 1 ] && [ $found_uswest -eq 1 ] && [ $found_eu -eq 1 ]; then
    exit 0
else
    echo "FAIL: Missing expected completions"
    exit 1
fi
"""

    result = subprocess.run(
        ["bash", "-c", test_script],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, f"Completion test failed: {result.stdout}\n{result.stderr}"
    assert tester.validate_script_syntax()


def test_positional_path_completion(bash_tester):
    """Test that positional Path arguments generate file completion.

    Regression test: positional Path arguments should use file completion
    (compgen -f) instead of empty completion.
    """
    tester = bash_tester(app_positional_path, "pathpos")
    script = tester.completion_script

    # Should have file completion flag for positional Path
    assert "compgen -f" in script
    assert tester.validate_script_syntax()


def test_literal_with_show_choices_false(bash_tester):
    """Test that Literal with show_choices=False still provides completions.

    Regression test: When show_choices=False is set on a Literal parameter,
    the choices should still be available for shell completion, even though
    they are hidden from the help text.
    """
    app = App(name="deploy")

    @app.default
    def main(
        env: Annotated[
            Literal["dev", "staging", "prod"],
            Parameter(help="Environment to deploy to", show_choices=False),
        ],
    ):
        """Deploy to environment."""
        pass

    tester = bash_tester(app, "deploy")
    script = tester.completion_script

    # Choices should be in completion script even with show_choices=False
    assert "dev" in script
    assert "staging" in script
    assert "prod" in script


def test_command_with_multiple_names_and_aliases(bash_tester):
    """Test that commands registered with multiple names/aliases all appear in completions.

    Regression test for groups_from_app() deduplication - ensures all registered
    names are included in completion scripts.
    """
    app = App(name="myapp")
    sub = App()

    @sub.default
    def action(value: str = ""):
        """Perform an action."""
        pass

    app.command(sub, name="foo", alias=["bar", "baz"])

    tester = bash_tester(app, "myapp")
    script = tester.completion_script

    assert "foo" in script, "Primary name should be in completion script"
    assert "bar" in script, "First alias should be in completion script"
    assert "baz" in script, "Second alias should be in completion script"

    assert tester.validate_script_syntax()


def test_list_path_completion(bash_tester):
    """Test that list[Path] arguments generate file completion.

    Regression test for issue #654: list[Path] arguments should use
    file completion (compgen -f) just like Path arguments.
    """
    tester = bash_tester(app_list_path, "listpath")
    script = tester.completion_script

    assert "compgen -f" in script, "list[Path] should generate file completion"
    assert tester.validate_script_syntax()


def test_list_annotated_path_completion(bash_tester):
    """Test that list[Annotated[Path, ...]] arguments generate file completion."""
    tester = bash_tester(app_list_annotated_path, "listannotatedpath")
    script = tester.completion_script

    assert "compgen -f" in script, "list[ExistingFile] should generate file completion"
    assert tester.validate_script_syntax()


def test_list_path_multi_positional_default_case(bash_tester):
    """Test that list[Path] positional uses file completion at every later position.

    When a ``list[Path]`` follows a scalar positional, position 0 takes the
    scalar's completion and *every* later position is owned by the iterable
    (collapsed onto the ``*)`` default — there's no separate numbered case
    for the iterable). End-to-end: position 1, 2, … all offer files.
    """
    import os
    import tempfile
    from pathlib import Path as _Path
    from typing import Literal

    app = App(name="testapp")

    @app.command
    def cmd(first: Literal["a", "b"], files: list[_Path], /):
        pass

    tester = bash_tester(app, "testapp")
    assert tester.validate_script_syntax()

    with tempfile.TemporaryDirectory() as td:
        (_Path(td) / "x.txt").write_text("x")
        cwd = _Path.cwd()
        try:
            os.chdir(td)
            pos0 = tester.get_completions("testapp cmd ")
            pos1 = tester.get_completions("testapp cmd a ")
            pos2 = tester.get_completions("testapp cmd a x.txt ")
        finally:
            os.chdir(cwd)

    assert {"a", "b"} <= set(pos0)
    assert pos1, f"expected file completion at position 1, got {pos1!r}"
    assert pos2, f"expected file completion at position 2, got {pos2!r}"


def test_colon_in_command_name(bash_tester):
    """Test that colons in command names work correctly in bash completion.

    Unlike zsh where colons are special in _describe format, bash handles
    colons without special escaping in compgen -W word lists.
    """
    app = App(name="myapp")

    sub = App()

    @sub.default
    def action(value: str = ""):
        """Perform an action."""
        pass

    # Register command with colon in name
    app.command(sub, name="utility:ping")

    tester = bash_tester(app, "myapp")
    script = tester.completion_script

    # Command name should appear in the script
    assert "utility:ping" in script, "Command name with colon should appear in script"

    assert tester.validate_script_syntax()


def test_glob_chars_in_command_name(bash_tester):
    """Test that glob characters in command names are properly escaped.

    Regression test: Command names containing glob characters like * ? [ ]
    should be escaped in case patterns to prevent glob matching.
    """
    app = App(name="myapp")

    sub1 = App()

    @sub1.default
    def action1():
        """Action with brackets."""
        pass

    # Register command with brackets in name (unusual but possible)
    app.command(sub1, name="test[1]")

    tester = bash_tester(app, "myapp")
    script = tester.completion_script

    # Brackets should be escaped in case patterns
    # The pattern should be "test\[1\]" not "test[1]"
    assert r"test\[1\]" in script, "Brackets in command name should be escaped in case patterns"

    assert tester.validate_script_syntax()


# --- Choice values containing whitespace / shell metacharacters --------------
#
# Regression tests for the bug where ``compgen -W '<choices>'`` whitespace-
# tokenized the choice list (so ``"hello world"`` became two completions)
# and the surrounding ``$(...)`` re-parsed backticks even inside single
# quotes. Choices now go through an array + prefix-match loop, which keeps
# every value intact.


def test_choice_with_whitespace(bash_tester):
    """A choice value containing a space stays a single completion."""
    app = App(name="ws")

    @app.default
    def m(x: Literal["hello world", "normal"] = "normal", /):
        """Whitespace in choice."""

    tester = bash_tester(app, "ws")
    assert tester.validate_script_syntax()
    completions = tester.get_completions("ws ")
    # ``%q``-escaped so readline inserts it as one word.
    assert "hello\\ world" in completions
    assert "hello" not in completions
    assert "world" not in completions


def test_choice_with_single_quote(bash_tester):
    """A choice value containing a single quote round-trips intact."""
    app = App(name="sq")

    @app.default
    def m(x: Literal["a'b", "normal"] = "normal", /):
        """Single quote in choice."""

    tester = bash_tester(app, "sq")
    assert tester.validate_script_syntax()
    completions = tester.get_completions("sq ")
    assert "a\\'b" in completions


def test_choice_with_backtick(bash_tester):
    r"""A choice value containing a backtick does not break the script.

    Previously ``compgen -W 'a`b ...'`` inside ``$(...)`` raised
    ``bad substitution: no closing "\`"`` because ``$(...)`` re-scans for
    backticks even inside single quotes.
    """
    app = App(name="btk")

    @app.default
    def m(x: Literal["a`b", "normal"] = "normal", /):
        """Backtick in choice."""

    tester = bash_tester(app, "btk")
    assert tester.validate_script_syntax()
    completions = tester.get_completions("btk ")
    assert "a\\`b" in completions


def test_choice_with_dollar(bash_tester):
    """A choice value containing $ is not parameter-expanded."""
    app = App(name="dol")

    @app.default
    def m(x: Literal["$home", "normal"] = "normal", /):
        """Dollar in choice."""

    tester = bash_tester(app, "dol")
    assert tester.validate_script_syntax()
    completions = tester.get_completions("dol ")
    assert "\\$home" in completions


def test_choice_value_after_option(bash_tester):
    """Tricky choices also survive the ``--opt <choice>`` value-completion path."""
    app = App(name="optchoice")

    @app.default
    def m(env: Annotated[Literal["a b", "c'd", "e`f"], Parameter(help="env")] = "a b"):
        """Tricky choices behind a keyword option."""

    tester = bash_tester(app, "optchoice")
    assert tester.validate_script_syntax()
    completions = tester.get_completions("optchoice --env ")
    assert {"a\\ b", "c\\'d", "e\\`f"} <= set(completions)


# --- --opt=value form -------------------------------------------------------
#
# In real interactive bash, ``--env=dev`` tokenizes through COMP_WORDBREAKS
# to ``--env`` ``=`` ``dev`` with ``$prev == "="``. Cyclopts now resolves
# through the equals sign to the actual option name two slots back, so the
# same case-statement dispatch covers both ``--opt val`` and ``--opt=val``.


def test_eq_form_literal_choices(bash_tester):
    """``--env=`` should offer the same Literal choices as ``--env ``."""
    tester = bash_tester(app_basic, "basic")
    completions = tester.get_completions("basic deploy --env=")
    assert {"dev", "staging", "prod"} <= set(completions)


def test_eq_form_literal_choices_partial(bash_tester):
    """``--env=d`` should narrow the choices to those starting with ``d``."""
    tester = bash_tester(app_basic, "basic")
    completions = tester.get_completions("basic deploy --env=d")
    assert "dev" in completions
    assert "staging" not in completions
    assert "prod" not in completions


def test_eq_form_path_completion(bash_tester):
    """``--input-file=`` should still offer file completion."""
    import os
    import tempfile
    from pathlib import Path as _Path

    app = App(name="ekw")

    @app.default
    def m(input_file: Annotated[_Path, Parameter(help="In")] = _Path()):
        """Path keyword."""

    tester = bash_tester(app, "ekw")
    with tempfile.TemporaryDirectory() as td:
        (_Path(td) / "sample.txt").write_text("x")
        cwd = _Path.cwd()
        try:
            os.chdir(td)
            completions = tester.get_completions("ekw --input-file=")
        finally:
            os.chdir(cwd)
    assert completions, f"expected file completion, got {completions!r}"


def test_eq_form_space_form_still_works(bash_tester):
    """The ``--env <value>`` form must remain functional after the eq fix."""
    tester = bash_tester(app_basic, "basic")
    completions = tester.get_completions("basic deploy --env ")
    assert {"dev", "staging", "prod"} <= set(completions)


@pytest.mark.parametrize("option", ["--env=dev", "--point=1 2", "--point=[1,2]", "--verbose=true"])
def test_eq_form_value_is_not_a_positional(bash_tester, option):
    """The words of ``--opt=value`` must not shift the command path or the positional slots."""
    app = App(name="eqpos")

    @app.command
    def paint(
        color: Literal["red", "blue"],
        shape: Literal["box", "ball"] = "box",
        *,
        env: str = "",
        point: tuple[int, int] = (0, 0),
        verbose: bool = False,
    ):
        """Two positionals."""

    @app.command
    def dev():
        """Shares its name with an option value."""

    tester = bash_tester(app, "eqpos")
    assert sorted(tester.get_completions(f"eqpos paint {option} ")) == ["blue", "red"]
    assert sorted(tester.get_completions(f"eqpos paint {option} red ")) == ["ball", "box"]
    assert sorted(tester.get_completions(f"eqpos paint red {option} ")) == ["ball", "box"]


# --- Repeatable value-options ----------------------------------------------
#
# Bash already re-offers used flags / values by design, but lock the
# behavior in via tests so it stays consistent with zsh after Group D.


def test_value_option_repeatable_space_form(bash_tester):
    """``--env dev --env<TAB>`` should still offer choices."""
    tester = bash_tester(app_basic, "basic")
    completions = tester.get_completions("basic deploy --env dev --env ")
    assert {"dev", "staging", "prod"} <= set(completions)


def test_value_option_repeatable_eq_form(bash_tester):
    """``--env=dev --env=<TAB>`` should still offer choices."""
    tester = bash_tester(app_basic, "basic")
    completions = tester.get_completions("basic deploy --env=dev --env=")
    assert {"dev", "staging", "prod"} <= set(completions)


# --- Naked-TAB at no-arg subcommand: known per-shell divergence -------------
#
# See the doc note at the top of test_behavior.py. Bash gates ``--*``
# suggestions behind ``cur == -*`` so naked-TAB at a no-arg subcommand
# returns nothing rather than mixing flags into the suggestion list. zsh's
# ``_arguments`` always offers help / version. We treat the bash behavior
# as the right default and lock it in here.


def test_naked_tab_at_no_arg_subcommand_returns_nothing(bash_tester):
    """Pressing TAB after a no-arg subcommand + space should be empty."""
    app = App(name="probe")

    @app.command
    def noarg():
        """No-arg subcommand."""

    tester = bash_tester(app, "probe")
    completions = tester.get_completions("probe noarg ")
    assert completions == []


def test_dash_tab_at_no_arg_subcommand_offers_help(bash_tester):
    """Typing ``-<TAB>`` at the same point still surfaces ``--help``."""
    app = App(name="probe")

    @app.command
    def noarg():
        """No-arg subcommand."""

    tester = bash_tester(app, "probe")
    completions = tester.get_completions("probe noarg -")
    assert "--help" in completions


# --- Multi-iterable positionals: rest-owner collapse ------------------------
#
# An iterable positional (``list[X]`` / ``set[X]`` / ``*args``) greedily
# consumes all positions starting at its index. Sibling positional-or-keyword
# args declared after it still need their ``--name`` keyword forms but should
# never get their own positional case branch. Bash isn't fatal here (unlike
# zsh's "doubled rest argument" error), but emitting per-position branches
# for those siblings would surface wrong completions when the iterables have
# a completable type (Path / Literal / Enum).


def test_multi_iterable_positionals_rest_owner_collapse(bash_tester):
    """Multiple iterable positionals collapse to a single rest-owner.

    The first iterable (``envs``) owns position 0 and the ``*)`` default;
    the second iterable (``regions``) is keyword-only-via-default and must
    not get its own ``1)`` case, otherwise position 1 would offer
    ``us / eu`` when ``envs`` has actually consumed it as ``dev / prod``.
    """
    app = App(name="multi_iter")

    @app.command
    def deploy(
        envs: list[Literal["dev", "prod"]],
        regions: list[Literal["us", "eu"]] | None = None,
    ):
        """Deploy.

        Parameters
        ----------
        envs
            Environments.
        regions
            Regions.
        """

    tester = bash_tester(app, "multi_iter")
    assert tester.validate_script_syntax()

    # Position 0 offers envs; position 1 must continue offering envs (not
    # regions), because envs greedily owns positions ≥ 0.
    pos0 = tester.get_completions("multi_iter deploy ")
    assert {"dev", "prod"} <= set(pos0)
    pos1 = tester.get_completions("multi_iter deploy dev ")
    assert {"dev", "prod"} <= set(pos1)
    assert "us" not in pos1 and "eu" not in pos1

    # ``--regions`` keyword form still works.
    via_kw = tester.get_completions("multi_iter deploy dev --regions ")
    assert {"us", "eu"} <= set(via_kw)


def test_multi_iterable_after_scalar_positional(bash_tester):
    """Scalar positionals before the first iterable keep their own cases."""
    app = App(name="mixed_iter")

    @app.command
    def cmd(
        kind: Literal["a", "b"],
        items: list[Literal["x", "y"]],
    ):
        """Mixed scalar + iterable.

        Parameters
        ----------
        kind
            Kind.
        items
            Items.
        """

    tester = bash_tester(app, "mixed_iter")
    assert tester.validate_script_syntax()

    pos0 = tester.get_completions("mixed_iter cmd ")
    assert {"a", "b"} <= set(pos0)
    pos1 = tester.get_completions("mixed_iter cmd a ")
    assert {"x", "y"} <= set(pos1)
    pos2 = tester.get_completions("mixed_iter cmd a x ")
    assert {"x", "y"} <= set(pos2)


def test_bash_path_completion_reflects_caller_cwd(bash_tester):
    """Path completion must inspect the caller's cwd, not the harness tmpdir.

    Reproduces the Copilot finding: ``BashCompletionTester.get_completions()``
    forces ``cwd=`` to the temporary directory holding the comp-script, so a
    test that ``os.chdir()``-es into a target directory before calling
    ``get_completions()`` has the chdir overridden by the driver. Path
    completion then lists files from the comp-script's tmpdir instead of the
    intended directory. The driver should inherit the caller's cwd.
    """
    import os
    import tempfile
    from pathlib import Path as _Path

    app = App(name="pcwd")

    @app.default
    def m(output: Annotated[_Path, Parameter(help="Out")] = _Path()):
        """Path keyword."""

    tester = bash_tester(app, "pcwd")
    with tempfile.TemporaryDirectory() as td:
        (_Path(td) / "myfile.txt").write_text("x")
        cwd = _Path.cwd()
        try:
            os.chdir(td)
            completions = tester.get_completions("pcwd --output ")
        finally:
            os.chdir(cwd)

    assert "myfile.txt" in completions, (
        f"expected 'myfile.txt' from caller cwd, got {completions!r} (driver likely overrode cwd to its own tmpdir)"
    )


def test_var_keyword_skipped(bash_tester):
    """``**kwargs`` emits no spec; siblings still complete."""
    tester = bash_tester(app_var_keyword, "varkw")
    assert "KEYWORD" not in tester.completion_script
    assert "--verbose" in tester.completion_script


def test_hidden_positional_occupies_a_slot(bash_tester):
    app = App(name="hidpos")

    @app.default
    def main(
        secret: Annotated[Literal["s1", "s2"], Parameter(show=False)],
        env: Literal["dev", "prod"],
        region: Literal["us", "eu"],
    ):
        pass

    tester = bash_tester(app, "hidpos")
    assert tester.get_completions("hidpos ") == []
    assert sorted(tester.get_completions("hidpos tok ")) == ["dev", "prod"]
    assert sorted(tester.get_completions("hidpos tok dev ")) == ["eu", "us"]


def test_tuple_positional_takes_one_slot_per_value(bash_tester):
    app = App(name="tuplepos")

    @app.default
    def main(point: tuple[int, int], color: Literal["red", "blue"]):
        pass

    tester = bash_tester(app, "tuplepos")
    assert tester.get_completions("tuplepos ") == []
    assert tester.get_completions("tuplepos 1 ") == []
    assert sorted(tester.get_completions("tuplepos 1 2 ")) == ["blue", "red"]


def test_mixed_arity_union_positional_takes_one_slot(bash_tester):
    """The parser picks a union's member from the tokens, so a static script assumes one word."""
    app = App(name="unionpos")

    @app.default
    def main(value: str | tuple[int, int], color: Literal["red", "blue"], /):
        pass

    tester = bash_tester(app, "unionpos")
    assert sorted(tester.get_completions("unionpos foo ")) == ["blue", "red"]


def test_multi_word_option_value_is_not_a_positional(bash_tester):
    app = App(name="tupleopt")

    @app.default
    def main(
        color: Literal["red", "blue"],
        shape: Literal["box", "ball"] = "box",
        *,
        point: tuple[int, int] = (0, 0),
        label: str = "",
    ):
        pass

    tester = bash_tester(app, "tupleopt")
    assert sorted(tester.get_completions("tupleopt --point 1 2 ")) == ["blue", "red"]
    assert sorted(tester.get_completions("tupleopt --point 1 2 red ")) == ["ball", "box"]
    assert sorted(tester.get_completions("tupleopt --label x red ")) == ["ball", "box"]


def test_option_name_that_is_a_flag_elsewhere_skips_one_word(bash_tester):
    app = App(name="shared")

    @app.command
    def a(*, point: tuple[int, int] = (0, 0)):
        pass

    @app.command
    def b(
        color: Literal["red", "blue"],
        shape: Literal["box", "ball"] = "box",
        *,
        point: bool = False,
        quiet: bool = False,
    ):
        pass

    tester = bash_tester(app, "shared")
    assert sorted(tester.get_completions("shared b --point --quiet red ")) == ["ball", "box"]


def test_list_of_tuples_option_skips_one_tuple(bash_tester):
    app = App(name="pairs")

    @app.default
    def main(
        color: Literal["red", "blue"],
        shape: Literal["box", "ball"] = "box",
        *,
        pair: list[tuple[int, str]] | None = None,
    ):
        pass

    tester = bash_tester(app, "pairs")
    assert sorted(tester.get_completions("pairs --pair 1 one ")) == ["blue", "red"]
    assert sorted(tester.get_completions("pairs --pair 1 one red ")) == ["ball", "box"]


@define
class _Point:
    x: int
    y: int


def test_class_option_value_is_one_word_per_field_or_one_json_word(bash_tester):
    app = App(name="classopt")

    @app.default
    def main(color: Literal["red", "blue"], shape: Literal["box", "ball"] = "box", *, point: _Point | None = None):
        pass

    tester = bash_tester(app, "classopt")
    value = '{"x":1,"y":2}'
    assert sorted(tester.get_completions("classopt --point 1 2 ")) == ["blue", "red"]
    assert sorted(tester.get_completions("classopt --point 1 2 red ")) == ["ball", "box"]
    assert sorted(tester.get_completions(f"classopt --point '{value}' ")) == ["blue", "red"]
    assert sorted(tester.get_completions(f"classopt --point '{value}' red ")) == ["ball", "box"]


def test_list_of_tuples_option_as_one_json_word(bash_tester):
    app = App(name="jsonpairs")

    @app.default
    def main(
        color: Literal["red", "blue"],
        shape: Literal["box", "ball"] = "box",
        *,
        pair: list[tuple[int, int]] | None = None,
    ):
        pass

    tester = bash_tester(app, "jsonpairs")
    assert sorted(tester.get_completions("jsonpairs --pair '[1,2]' ")) == ["blue", "red"]
    assert sorted(tester.get_completions("jsonpairs --pair '[1,2]' red ")) == ["ball", "box"]
    assert sorted(tester.get_completions("jsonpairs --pair 1 2 red ")) == ["ball", "box"]


# --- Path segment completion (#1146) -----------------------------------------
#
# Bash 4+ switches on ``compopt -o filenames`` only in path slots; a global
# ``complete -o filenames`` would make readline treat command names and
# choices as filenames too. Bash 3.2 has no ``compopt`` and falls back to the
# global registration, with candidates added raw since readline then quotes
# them itself. The non-interactive harness can't observe readline's
# slash-versus-space choice, so these tests pin the registration and the
# candidates each mode produces.


def test_registration_gated_on_bash_version(bash_tester):
    tester = bash_tester(app_positional_path, "pathpos")
    script = tester.completion_script
    assert (
        textwrap.dedent(
            """\
        if (( BASH_VERSINFO[0] >= 4 )); then
          complete -F _pathpos pathpos
        else
          _pathpos_filenames=1
          complete -o filenames -F _pathpos pathpos
        fi
        """
        )
        in script
    )
    assert script.count("compopt -o filenames") == 1
    assert tester.validate_script_syntax()


def test_choice_slot_does_not_enable_filenames(bash_tester):
    """A slot offering only choices leaves readline's filename handling off."""
    tester = bash_tester(app_positional_literal, "poslit")
    assert "compopt" not in tester.completion_script


@pytest.mark.parametrize(
    ("filenames_mode", "expected"),
    [
        (False, {"hello\\ world", "a\\'b", "\\$home", "normal"}),
        (True, {"hello world", "a'b", "$home", "normal"}),
    ],
)
def test_choice_escaping_follows_mode(bash_tester, filenames_mode, expected):
    """Choices are %q-escaped, or raw when readline quotes them (bash 3.2)."""
    app = App(name="rawchoice")

    @app.default
    def m(x: Literal["hello world", "a'b", "$home", "normal"] = "normal", /):
        """Choices with spaces and special characters."""

    tester = bash_tester(app, "rawchoice")
    tester.filenames_mode = filenames_mode
    assert set(tester.get_completions("rawchoice ")) == expected


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ('"a\\b', ["a\\\\b.txt"]),  # double quotes keep a backslash before an ordinary char
        ('"a\\\\b', ["a\\\\b.txt"]),
        ("'a\\b", ["a\\b.txt"]),
        ("a\\b", ["ab.txt"]),  # unquoted, the backslash only escapes the ``b``
    ],
)
def test_path_prefix_backslash_follows_quoting(bash_tester, tmp_path, typed, expected):
    (tmp_path / "a\\b.txt").write_text("x")
    (tmp_path / "ab.txt").write_text("x")
    tester = bash_tester(app_positional_path, "pathpos")
    assert tester.get_completions(f"pathpos process {typed}") == expected


def test_path_with_space_is_raw_in_filenames_mode(bash_tester, tmp_path):
    (tmp_path / "a b.txt").write_text("x")
    tester = bash_tester(app_positional_path, "pathpos")
    tester.filenames_mode = True
    assert tester.get_completions("pathpos process a") == ["a b.txt"]


def test_path_completes_nested_segment(bash_tester, tmp_path):
    (tmp_path / "subdir").mkdir()
    (tmp_path / "subdir" / "inner.txt").write_text("x")
    tester = bash_tester(app_positional_path, "pathpos")
    assert "subdir" in tester.get_completions("pathpos process sub")
    assert tester.get_completions("pathpos process subdir/inn") == ["subdir/inner.txt"]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("my\\ dir/", "my\\ dir/a\\ b.txt"),
        ("'my dir/", "my dir/a b.txt"),
        ('"my dir/', "my dir/a b.txt"),
    ],
)
def test_path_completes_inside_quoted_directory(bash_tester, tmp_path, typed, expected):
    """An escaped or quoted prefix is dequoted before it reaches compgen."""
    (tmp_path / "my dir").mkdir()
    (tmp_path / "my dir" / "a b.txt").write_text("x")
    tester = bash_tester(app_positional_path, "pathpos")
    assert tester.get_completions(f"pathpos process {typed}") == [expected]


def test_path_with_space_is_one_candidate(bash_tester, tmp_path):
    (tmp_path / "a b.txt").write_text("x")
    tester = bash_tester(app_positional_path, "pathpos")
    assert tester.get_completions("pathpos process a") == ["a\\ b.txt"]


# --- Readline insertion in a live interactive bash ----------------------------
#
# Bash 4+ takes the ``compopt`` path and bash 3.2 (macOS's /bin/bash) the
# ``complete -o filenames`` fallback; CI covers both through its Linux and
# macOS runners.

app_live = App(name="live")


@app_live.command
def sign(apk: Path):
    pass


@app_live.command
def docs():
    pass


@app_live.command
def pick(value: Literal["hello world", "normal"]):
    pass


@pytest.fixture
def live_tree(tmp_path):
    (tmp_path / "src" / "inner").mkdir(parents=True)
    (tmp_path / "src" / "inner" / "file.txt").write_text("x")
    (tmp_path / "my dir").mkdir()
    (tmp_path / "my dir" / "a b.txt").write_text("x")


@pytest.mark.slow
@pytest.mark.usefixtures("live_tree")
@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("live sign ./sr", "live sign ./src/"),
        ("live sign ./src/in", "live sign ./src/inner/"),
        ("live sign ./src/inner/", "live sign ./src/inner/file.txt "),
        ("live sign my", "live sign my\\ dir/"),
        ("live sign my\\ dir/a", "live sign my\\ dir/a\\ b.txt "),
        ("live sign 'my dir/a", "live sign 'my dir/a b.txt' "),
        ("live pick hello", "live pick hello\\ world "),
        ("live pick 'hello w", "live pick 'hello world' "),
        ('live pick "hello w', 'live pick "hello world" '),
    ],
)
def test_live_path_and_choice_insertion(bash_interactive, typed, expected):
    """Directories get a trailing slash and values are quoted exactly once."""
    assert bash_interactive(app_live, "live", typed) == expected


@pytest.mark.slow
@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("'end", r"'end'\''' "),
        ('"finish', r'"finish\"" '),
        ("'it\ts", r"'it'\''s here' "),
        ("'ab'\\''", r"'ab'\'''\''c' "),
    ],
)
def test_live_quote_boundaries(bash_interactive, typed, expected):
    """Close the value exactly once, including after a second Tab."""
    app = App(name="quoted")

    @app.default
    def m(value: Literal["end'", 'finish"', "it's here", "it'd work", "ab''c"], /):
        pass

    assert bash_interactive(app, "quoted", f"quoted {typed}") == f"quoted {expected}"


app_live_mixed = App(name="mixed")


@app_live_mixed.default
def mixed_root(path: Path | None = None, /):
    pass


@app_live_mixed.command(name="docs")
def mixed_docs():
    pass


@pytest.mark.slow
def test_live_mixed_slot_directory_does_not_hijack_command(bash_interactive, bash_major_version, tmp_path):
    """A slot taking a path or a subcommand keeps filename handling off while a subcommand matches."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "src").mkdir()
    expected = "mixed docs " if bash_major_version >= 4 else "mixed docs/"
    assert bash_interactive(app_live_mixed, "mixed", "mixed do") == expected
    assert bash_interactive(app_live_mixed, "mixed", "mixed sr") == "mixed src/"


@pytest.mark.slow
@pytest.mark.usefixtures("live_tree")
def test_live_escaped_choice_prefix_narrows(bash_interactive):
    assert bash_interactive(app_live, "live", "live pick hello\\ w") == "live pick hello\\ world "


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("hello\\ w", "hello\\ world"),
        ("'hello w", "hello world"),
        ('"hello w', "hello world"),
    ],
)
def test_choice_matches_escaped_or_quoted_prefix(bash_tester, typed, expected):
    app = App(name="escchoice")

    @app.default
    def m(x: Literal["hello world", "hello there"] = "hello there", /):
        """Choices sharing a prefix."""

    tester = bash_tester(app, "escchoice")
    assert tester.get_completions(f"escchoice {typed}") == [expected]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("'it", r"it'\''s here"),
        ('"say', r"say \"hi\" for \$5"),
        ('"wow', r'wow"\!"that works'),
        ('"bang', r'bang"\!""'),
        (r'"try"\!"o', "one"),
        (r'"mixed"\!"o!', r'o"\!"ne'),
        (r'"alpha"\!"!', r'""\!"ne'),
        (r"'ab'\''", r"''\''c"),
    ],
)
def test_choice_escapes_special_characters_inside_quotes(bash_tester, typed, expected):
    app = App(name="quoted")

    @app.default
    def m(
        x: Literal[
            "it's here",
            'say "hi" for $5',
            "wow!that works",
            "bang!",
            "try!one",
            "try!two",
            "mixed!o!ne",
            "alpha!!ne",
            "ab''c",
        ],
        /,
    ):
        pass

    assert bash_tester(app, "quoted").get_completions(f"quoted {typed}") == [expected]


def test_choice_matches_literal_backslash_in_double_quotes(bash_tester):
    """Inside double quotes bash keeps a backslash before an ordinary character."""
    app = App(name="bschoice")

    @app.default
    def m(x: Literal["a\\b", "ab"] = "ab", /):
        """Choices differing only by a backslash."""

    tester = bash_tester(app, "bschoice")
    assert tester.get_completions('bschoice "a\\b') == ["a\\\\b"]


def test_completion_helpers_do_not_leak_into_shell(bash_available, tmp_path):
    """Helper variables are function-local, so TAB leaves the user's shell untouched."""
    if not bash_available:
        pytest.skip("bash not available")
    script = tmp_path / "live.bash"
    script.write_text(generate_completion_script(app_live, "live"))
    driver = textwrap.dedent(
        """\
        source "$1"
        COMP_WORDS=(live pick h)
        COMP_CWORD=2
        _live
        echo "${_cur-unset} ${_x-unset} ${_q-unset} ${_i-unset} ${_rl_raw-unset} ${_line-unset}"
        echo "${_apostrophe-unset} ${_bang-unset} ${_keep-unset} ${_oq-unset}"
        """
    )
    result = subprocess.run(["bash", "-c", driver, "_", str(script)], capture_output=True, text=True, timeout=5)
    assert result.stdout.split() == ["unset"] * 10


@pytest.mark.slow
def test_live_directory_does_not_hijack_command(bash_interactive, bash_major_version, tmp_path):
    """Bash 4+ limits filename handling to path slots; 3.2 can only register it globally."""
    (tmp_path / "docs").mkdir()
    expected = "live docs " if bash_major_version >= 4 else "live docs/"
    assert bash_interactive(app_live, "live", "live do") == expected
