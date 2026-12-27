r"""Shell-completion test harness.

Each shell exposes two capabilities:

* ``validate_script_syntax()`` - runs ``{bash,zsh,fish} -n`` on the generated
  script. Already non-interactive.
* ``get_completions(partial)`` - returns the list of suggestions a user would
  see for a partial command line.

  * **Bash** - spawn ``bash -c``, source the completion script, populate
    ``COMP_WORDS`` using a ``COMP_WORDBREAKS``-aware tokenizer (default
    ``WORDBREAKS`` includes ``=`` and ``:``, which matters for ``--opt=value``
    and ``host:port`` forms), invoke the registered ``_<prog>`` function, and
    print ``COMPREPLY``. No TTY, no timing. Bash 3.2-safe (the mac-stock
    version).
  * **Fish** - use fish's built-in ``complete -C '<partial>'`` flag. Prints
    ``completion\tdescription`` one per line. Deterministic since fish 3.0.
  * **Zsh** - drive an interactive ``zsh -i`` via ``pexpect`` and ask it to
    *list* matches without modifying the line by sending the
    ``list-choices`` widget (``\e\C-d``). Matches are screen-scraped between
    two prompt sentinels. Skipped if ``pexpect`` is unavailable.
"""

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path

import pytest


class CompletionTesterBase(ABC):
    """Base class for shell completion testers."""

    def __init__(self, completion_script: str, prog_name: str):
        self.completion_script = completion_script
        self.prog_name = prog_name

    @abstractmethod
    def validate_script_syntax(self) -> bool:
        """Return True if the generated script is syntactically valid for this shell."""

    @abstractmethod
    def get_completions(self, partial_command: str) -> list[str]:
        """Return the completion suggestions a real shell would offer for ``partial_command``."""


# --- Bash --------------------------------------------------------------------


_BASH_FUNC_RE = re.compile(r"^\s*complete -F (\S+) ", re.MULTILINE)


class BashCompletionTester(CompletionTesterBase):
    """Bash completion tester using a non-interactive ``bash -c`` driver.

    The generated script picks its quoting mode from the running bash's
    version. ``filenames_mode`` pins it instead, so results don't depend on
    which bash runs the tests: ``False`` is the bash 4+ mode, ``True`` the
    bash 3.2 ``complete -o filenames`` mode.
    """

    filenames_mode: bool = False

    def validate_script_syntax(self) -> bool:
        with tempfile.TemporaryDirectory() as tmpdir:
            comp_file = Path(tmpdir) / f"{self.prog_name}_completion.bash"
            comp_file.write_text(self.completion_script)
            result = subprocess.run(
                ["bash", "-n", str(comp_file)],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return result.returncode == 0

    def get_completions(self, partial_command: str) -> list[str]:
        match = _BASH_FUNC_RE.search(self.completion_script)
        if not match:
            raise RuntimeError("Could not locate 'complete -F <fn>' line in generated bash script")
        func_name = match.group(1)

        with tempfile.TemporaryDirectory() as tmpdir:
            comp_file = Path(tmpdir) / f"{self.prog_name}_completion.bash"
            comp_file.write_text(self.completion_script)

            # Tokenize the line the way real interactive bash does: split on
            # whitespace AND on every char in ``COMP_WORDBREAKS`` (default:
            # space tab newline " ' < > = ; | & ( : @). Each break char outside quotes becomes
            # its own word. Without this the driver can't probe ``--opt=value``
            # or ``host:port`` style completions.
            driver = (
                'source "$1"\n'
                f"{func_name}_filenames={int(self.filenames_mode)}\n"
                'COMP_LINE="$2"\n'
                "COMP_POINT=${#COMP_LINE}\n"
                "COMP_WORDS=()\n"
                "COMPREPLY=()\n"
                "_word=''\n"
                "for ((_k=0; _k<${#COMP_LINE}; _k++)); do\n"
                '  _ch="${COMP_LINE:$_k:1}"\n'
                '  case "$_ch" in\n'
                "    ' '|$'\\t'|$'\\n')\n"
                '      [[ -n "$_word" ]] && { COMP_WORDS+=("$_word"); _word=""; }\n'
                "      ;;\n"
                # A backslash escape or a quoted run stays inside the current
                # word, as in bash's own COMP_WORDS split; an unclosed quote
                # runs to the end of the line.
                "    \\\\)\n"
                '      _word+="$_ch${COMP_LINE:$((_k+1)):1}"; ((_k++))\n'
                "      ;;\n"
                "    '\"'|\"'\")\n"
                '      _word+="$_ch"; _qc="$_ch"\n'
                "      for ((_k=_k+1; _k<${#COMP_LINE}; _k++)); do\n"
                '        _ch="${COMP_LINE:$_k:1}"; _word+="$_ch"\n'
                '        [[ "$_ch" == "$_qc" ]] && break\n'
                "      done\n"
                "      ;;\n"
                "    '<'|'>'|'='|';'|'|'|'&'|'('|':'|'@')\n"
                '      [[ -n "$_word" ]] && { COMP_WORDS+=("$_word"); _word=""; }\n'
                '      COMP_WORDS+=("$_ch")\n'
                "      ;;\n"
                "    *)\n"
                '      _word+="$_ch"\n'
                "      ;;\n"
                "  esac\n"
                "done\n"
                # Final word: trailing whitespace means there's an empty
                # "current word" the user is about to type; otherwise the
                # accumulated word is the current word. A trailing break char
                # (``--user=``) is itself the current word, as in real bash.
                'if [[ "${COMP_LINE: -1}" == " " || "${COMP_LINE: -1}" == $\'\\t\' ]]; then\n'
                '  [[ -n "$_word" ]] && COMP_WORDS+=("$_word")\n'
                '  COMP_WORDS+=("")\n'
                'elif [[ -n "$_word" ]]; then\n'
                '  COMP_WORDS+=("$_word")\n'
                "fi\n"
                "COMP_CWORD=$(( ${#COMP_WORDS[@]} - 1 ))\n"
                f'"{func_name}" "$3" "${{COMP_WORDS[COMP_CWORD]}}" "${{COMP_WORDS[COMP_CWORD-1]:-}}" >/dev/null\n'
                'printf "%s\\n" "${COMPREPLY[@]}"\n'
            )

            # Inherit the caller's cwd (don't pin to ``tmpdir``): tests that
            # ``os.chdir()`` into a target directory before calling
            # ``get_completions()`` rely on path completion seeing that
            # directory. The comp-script itself is sourced via an absolute
            # path, so cwd is otherwise irrelevant.
            result = subprocess.run(
                ["bash", "-c", driver, "_", str(comp_file), partial_command, self.prog_name],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"bash driver failed (exit {result.returncode}): {result.stderr.strip() or result.stdout.strip()}"
                )
            return [line for line in result.stdout.splitlines() if line]


def _check_bash_available() -> bool:
    try:
        result = subprocess.run(["bash", "--version"], capture_output=True, text=True, timeout=2)
        return result.returncode == 0 and "bash" in result.stdout.lower()
    except (subprocess.SubprocessError, FileNotFoundError):
        return False


def _bash_major_version() -> int:
    """Major version of the ``bash`` found on PATH."""
    result = subprocess.run(["bash", "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True, text=True, timeout=2)
    return int(result.stdout.strip())


@pytest.fixture(scope="session")
def bash_available():
    """Whether ``bash`` is on PATH, enforcing ``CYCLOPTS_TEST_BASH_MAJOR`` when it is set.

    Generated scripts behave differently on bash 3.2 and 4+, and the live
    tests expect whichever one runs. CI sets ``CYCLOPTS_TEST_BASH_MAJOR`` per
    runner so that a missing bash, or a different one earlier on PATH, fails
    every bash test instead of skipping them or silently testing the other
    version.
    """
    available = _check_bash_available()
    if expected := os.environ.get("CYCLOPTS_TEST_BASH_MAJOR"):
        if not available:
            pytest.fail(f"CYCLOPTS_TEST_BASH_MAJOR={expected} but bash is not available")
        if (actual := _bash_major_version()) != int(expected):
            pytest.fail(f"CYCLOPTS_TEST_BASH_MAJOR={expected} but bash on PATH is major version {actual}")
    return available


@pytest.fixture
def bash_tester(bash_available):
    if not bash_available:
        pytest.skip("bash not available")

    def _make_tester(app, prog_name="testapp"):
        script = app.generate_completion(prog_name=prog_name, shell="bash")
        return BashCompletionTester(script, prog_name)

    return _make_tester


_BASH_LINE_RE = re.compile(r"RES1:(.*?)\r?\n")


@pytest.fixture(scope="session")
def bash_major_version(bash_available) -> int:
    """Major version of the ``bash`` on PATH; skips when bash is unavailable."""
    if not bash_available:
        pytest.skip("bash not available")
    return _bash_major_version()


@pytest.fixture
def bash_interactive(bash_available):
    r"""Press TAB in a real interactive bash and return the resulting command line.

    The non-interactive ``bash_tester`` driver only reads ``COMPREPLY``. What
    readline then inserts (a trailing ``/`` versus a space, its own filename
    quoting) depends on ``-o filenames``/``compopt``, which only take effect
    in a live completion, so this spawns ``bash -i`` in a pty.

    The partial line is followed by a single TAB. The result is read back
    by commenting the line out (``C-a #``), submitting it, and printing the
    last history entry, which is the line exactly as readline left it.
    """
    if not bash_available:
        pytest.skip("bash not available")
    try:
        import pexpect
    except ImportError:
        pytest.skip("pexpect not available")

    def _complete(app, prog_name: str, partial_command: str) -> str:
        script = app.generate_completion(prog_name=prog_name, shell="bash")
        with tempfile.TemporaryDirectory() as tmpdir:
            td = Path(tmpdir)
            comp_file = td / "completion.bash"
            comp_file.write_text(script)
            inputrc = td / "inputrc"
            inputrc.write_text("set bell-style none\n")
            env_vars = {
                "HOME": str(td),
                "INPUTRC": str(inputrc),
                "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin"),
                "PS1": "BTEST> ",
                "TERM": "dumb",
            }
            child = pexpect.spawn(
                "bash --norc --noprofile -i",
                cwd=str(Path.cwd()),
                encoding="utf-8",
                env=env_vars,  # pyright: ignore[reportArgumentType]
                timeout=5,
                dimensions=(40, 400),
            )
            try:
                child.expect("BTEST> ")
                child.sendline(f"source {comp_file}")
                child.expect("BTEST> ")
                child.send(partial_command + "\t")
                child.send("\x01#\r")
                child.expect("BTEST> ")
                # ``RES%s`` keeps the echoed command itself from matching ``RES1:``.
                child.sendline("printf 'RES%s:%s\\n' 1 \"$(fc -ln -1)\"")
                child.expect(_BASH_LINE_RE)
                line = child.match.group(1)  # pyright: ignore[reportAttributeAccessIssue,reportOptionalMemberAccess]
                child.sendline("exit")
                child.expect(pexpect.EOF)
            finally:
                # ptyprocess allows only 0.1s per signal for the child to be
                # reaped, which a loaded CI runner can exceed even after SIGKILL;
                # the clean ``exit`` above avoids relying on it.
                child.close(force=True)
        return line.lstrip().removeprefix("#")

    return _complete


# --- Fish --------------------------------------------------------------------


class FishCompletionTester(CompletionTesterBase):
    """Fish completion tester using the built-in non-interactive ``complete -C`` flag."""

    def validate_script_syntax(self) -> bool:
        with tempfile.TemporaryDirectory() as tmpdir:
            comp_file = Path(tmpdir) / f"{self.prog_name}.fish"
            comp_file.write_text(self.completion_script)
            result = subprocess.run(
                ["fish", "-n", str(comp_file)],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return result.returncode == 0

    def get_completions(self, partial_command: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmpdir:
            comp_file = Path(tmpdir) / f"{self.prog_name}.fish"
            comp_file.write_text(self.completion_script)

            # Pass the completion file and partial line as argv items so fish
            # treats them as data — manual single-quote escaping breaks for
            # partials containing backslashes or other shell metacharacters.
            script = "source $argv[1]; complete -C $argv[2]"
            # Inherit the caller's cwd so path completion reflects whatever
            # directory the test ``os.chdir()``-ed into. The comp-script is
            # sourced via an absolute path.
            result = subprocess.run(
                ["fish", "-c", script, str(comp_file), partial_command],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"fish driver failed (exit {result.returncode}): {result.stderr.strip() or result.stdout.strip()}"
                )
            # ``complete -C`` prints the *full* token that would replace the
            # current word ("completion\tdescription" per line). For
            # ``--opt=p`` the returned token is ``--opt=prod``, but bash's
            # driver splits on ``=`` (COMP_WORDBREAKS) and zsh's compsys
            # consumes the ``--opt=`` prefix via ``compset -P`` — both yield
            # ``prod`` directly. Strip the matching prefix here so the
            # cross-shell behavioral assertions can compare values uniformly.
            current_word = "" if partial_command.endswith(" ") else partial_command.rsplit(maxsplit=1)[-1]
            eq_prefix = current_word[: current_word.rindex("=") + 1] if "=" in current_word else ""

            completions = []
            for line in result.stdout.splitlines():
                if not line:
                    continue
                token = line.split("\t", 1)[0]
                if eq_prefix and token.startswith(eq_prefix):
                    token = token[len(eq_prefix) :]
                completions.append(token)
            return completions


def _check_fish_available() -> bool:
    try:
        result = subprocess.run(["fish", "--version"], capture_output=True, text=True, timeout=2)
        return result.returncode == 0 and "fish" in result.stdout.lower()
    except (subprocess.SubprocessError, FileNotFoundError):
        return False


@pytest.fixture(scope="session")
def fish_available():
    return _check_fish_available()


@pytest.fixture
def fish_tester(fish_available):
    if not fish_available:
        pytest.skip("fish not available")

    def _make_tester(app, prog_name="testapp"):
        script = app.generate_completion(prog_name=prog_name, shell="fish")
        return FishCompletionTester(script, prog_name)

    return _make_tester


# --- Zsh ---------------------------------------------------------------------


_ZSH_ANSI_RE = re.compile(r"\x1b\[[\d;?]*[a-zA-Z]|\x1b[=>()][a-zA-Z0-9]?|\x1b[=>]|\r|\x07|\x0e|\x0f")
# zsh's listing widget separates *columns* with two-or-more spaces and uses a
# single backslash to escape characters within a match value (so
# ``hello world`` is rendered ``hello\ world``, not split). Splitting on
# single spaces would merge those into the column gap.
_ZSH_COLUMN_GAP = re.compile(r" {2,}")


def _zsh_unescape_match(token: str) -> str:
    r"""Reverse the ``\X``-style display escape zsh applies to listed matches."""
    out: list[str] = []
    i = 0
    while i < len(token):
        if token[i] == "\\" and i + 1 < len(token):
            out.append(token[i + 1])
            i += 2
        else:
            out.append(token[i])
            i += 1
    return "".join(out)


class ZshCompletionTester(CompletionTesterBase):
    r"""Zsh completion tester driven via ``pexpect``.

    zsh's completion helpers (``_arguments``, ``_describe``, ``_files``) only
    run inside a real zle widget context, so the driver spawns an interactive
    ``zsh -i`` in a pty. To get matches without zsh inserting / cycling
    through them, the partial line is followed by the ``list-choices`` widget
    (``\e\C-d``), which lists matches in place and leaves the buffer
    untouched. Output is screen-scraped between two prompt sentinels and
    stripped of ANSI.

    Notes
    -----
    * Skipped if ``pexpect`` is not importable (e.g. Windows).
    * The TERM is forced to ``dumb`` to minimize control-byte noise.
    * ``ZDOTDIR`` is pointed at a temp dir so the host's ``.zshrc`` cannot
      perturb completion (custom widgets, ``zstyle`` settings, oh-my-zsh).
    """

    def validate_script_syntax(self) -> bool:
        with tempfile.TemporaryDirectory() as tmpdir:
            comp_file = Path(tmpdir) / f"_cyclopts_{self.prog_name}"
            comp_file.write_text(self.completion_script)
            result = subprocess.run(
                ["zsh", "-n", str(comp_file)],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return result.returncode == 0

    def get_completions(self, partial_command: str) -> list[str]:
        try:
            import pexpect
        except ImportError:
            pytest.skip("pexpect not available")

        with tempfile.TemporaryDirectory() as tmpdir:
            td = Path(tmpdir)
            (td / f"_cyclopts_{self.prog_name}").write_text(self.completion_script)

            (td / ".zshrc").write_text(
                "PROMPT='ZTEST> '\n"
                f"fpath=({td} $fpath)\n"
                "autoload -Uz compinit && compinit -u\n"
                # Force "list, don't insert" semantics so we always see the
                # full set of matches even when there's only one.
                "unsetopt MENU_COMPLETE AUTO_MENU AUTO_LIST\n"
                "setopt NO_BEEP NO_LIST_BEEP\n"
                # Suppress descriptions/headers so each line is just matches.
                "zstyle ':completion:*' format ''\n"
                "zstyle ':completion:*:descriptions' format ''\n"
                "zstyle ':completion:*:messages' format ''\n"
                "zstyle ':completion:*:warnings' format ''\n"
                "zstyle ':completion:*' verbose no\n"
                "zstyle ':completion:*' group-name ''\n"
                "zstyle ':completion:*' list-prompt ''\n"
            )

            # Inherit the parent PATH so zsh (and any tools it shells out to)
            # can be located when installed outside ``/usr/bin:/bin:/usr/local/bin``
            # — Homebrew on Apple Silicon, nix, asdf, pyenv shims, etc. We
            # deliberately *don't* inherit the rest of ``os.environ``: stray
            # ``ZSH_*``/``LC_*``/locale vars from the host can leak into the
            # listing widget output and break screen-scraping.
            env_vars = {
                "HOME": str(td),
                "ZDOTDIR": str(td),
                "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin"),
                "TERM": "dumb",
            }
            child = pexpect.spawn(
                # --no-globalrcs skips /etc/zsh/{zshenv,zprofile,zshrc,...}; Ubuntu's
                # /etc/zsh/zshrc calls bare `compinit`, which blocks on the
                # "insecure directories" prompt on GitHub-hosted runners before our
                # own `compinit -u` below has a chance to run.
                "zsh --no-globalrcs -i",
                encoding="utf-8",
                env=env_vars,  # pyright: ignore[reportArgumentType]
                timeout=5,
                dimensions=(40, 400),
            )
            try:
                child.expect("ZTEST> ", timeout=4)
                child.send(partial_command)
                child.send("\x1b\x04")  # list-choices widget (Esc Ctrl-D)
                try:
                    child.expect("ZTEST> ", timeout=1.5)
                except pexpect.TIMEOUT:
                    pass
                output = child.before or ""
            finally:
                child.close(force=True)

        cleaned = _ZSH_ANSI_RE.sub("", output)
        # First line is the user's typed partial echoed back; subsequent
        # lines are the listed matches. Columns are separated by 2+ spaces;
        # matches themselves may contain single-space-with-escape sequences
        # like ``hello\ world`` for a value that contains a literal space.
        lines = cleaned.split("\n")
        matches: list[str] = []
        for line in lines[1:]:
            line = line.rstrip()
            if not line:
                continue
            for token in _ZSH_COLUMN_GAP.split(line):
                token = token.strip()
                if token:
                    matches.append(_zsh_unescape_match(token))
        return matches


def _check_zsh_available() -> bool:
    try:
        result = subprocess.run(["zsh", "--version"], capture_output=True, text=True, timeout=2)
        return result.returncode == 0 and "zsh" in result.stdout.lower()
    except (subprocess.SubprocessError, FileNotFoundError):
        return False


@pytest.fixture(scope="session")
def zsh_available():
    return _check_zsh_available()


@pytest.fixture
def zsh_tester(zsh_available):
    if not zsh_available:
        pytest.skip("zsh not available")

    def _make_tester(app, prog_name="testapp"):
        script = app.generate_completion(prog_name=prog_name, shell="zsh")
        return ZshCompletionTester(script, prog_name)

    return _make_tester


# --- PowerShell --------------------------------------------------------------
#
# PowerShell's ``TabExpansion2`` runs the full completion pipeline (including
# registered native completers) for a given line and cursor, no TTY needed.
# Static completions stay in the script; the ``prog`` shim is on PATH for the
# completer-backed scenarios, which run the program.

_PWSH_DRIVER = r"""
param([string]$Script, [string]$Line, [int]$Cursor = -1)
$OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
. $Script
if ($Cursor -lt 0) { $Cursor = $Line.Length }
$result = TabExpansion2 -inputScript $Line -cursorColumn $Cursor
foreach ($match in $result.CompletionMatches) {
    [Console]::Out.Write(($match.CompletionText, $match.ListItemText, $match.ToolTip, $match.ResultType -join "`t") + "`n")
}
"""


class PowerShellCompletionTester(CompletionTesterBase):
    """PowerShell completion tester driving ``TabExpansion2``; ``executable`` is ``pwsh`` or ``powershell``."""

    def __init__(self, completion_script: str, prog_name: str, executable: str = "pwsh"):
        super().__init__(completion_script, prog_name)
        self.executable = executable

    def _run(self, driver: str, *args: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmpdir:
            driver_file = Path(tmpdir) / "driver.ps1"
            driver_file.write_text(driver, encoding="utf-8")
            script_file = Path(tmpdir) / f"{self.prog_name}.ps1"
            script_file.write_text(self.completion_script, encoding="utf-8")
            return subprocess.run(
                [self.executable, "-NoProfile", "-NonInteractive", "-File", str(driver_file), str(script_file), *args],
                capture_output=True,
                timeout=15,
            )

    def validate_script_syntax(self) -> bool:
        driver = (
            "param([string]$Script)\n"
            "$errors = $null\n"
            "[void][System.Management.Automation.Language.Parser]::ParseFile($Script, [ref]$null, [ref]$errors)\n"
            "if ($errors.Count) { $errors | ForEach-Object { [Console]::Error.WriteLine($_.Message) }; exit 1 }\n"
        )
        return self._run(driver).returncode == 0

    def get_results(self, partial_command: str, cursor: int | None = None) -> list[tuple[str, str, str, str]]:
        """``(completion_text, list_item_text, tooltip, result_type)`` for each match.

        ``completion_text`` is what TAB inserts in place of the word; ``list_item_text`` is the menu entry.
        """
        args = [partial_command] if cursor is None else [partial_command, str(cursor)]
        result = self._run(_PWSH_DRIVER, *args)
        stdout = result.stdout.decode("utf-8")
        if result.returncode != 0:
            raise RuntimeError(
                f"{self.executable} driver failed (exit {result.returncode}): "
                f"{result.stderr.decode('utf-8', 'replace').strip() or stdout.strip()}"
            )
        return [tuple(line.split("\t", 3)) for line in stdout.splitlines() if line]  # pyright: ignore[reportReturnType]

    def get_completions(self, partial_command: str) -> list[str]:
        """Menu entries, comparable to the other shells' listings (``prod`` for ``--env=p``)."""
        return [item for _, item, _, _ in self.get_results(partial_command)]


def _check_executable(executable: str) -> bool:
    try:
        result = subprocess.run(
            [executable, "-NoProfile", "-NonInteractive", "-Command", "$PSVersionTable.PSVersion.Major"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return result.returncode == 0
    except (subprocess.SubprocessError, FileNotFoundError):
        return False


def _check_pwsh_available() -> bool:
    return _check_executable("pwsh")


def _check_windows_powershell_available() -> bool:
    return sys.platform == "win32" and _check_executable("powershell")


@pytest.fixture(scope="session")
def pwsh_available():
    return _check_pwsh_available()


def write_shim(bindir: Path, prog_name: str, entry: Path) -> None:
    """Put an executable ``prog_name`` on ``bindir`` that runs ``entry`` with the current interpreter."""
    bindir.mkdir(exist_ok=True)
    if sys.platform == "win32":
        (bindir / f"{prog_name}.cmd").write_text(f'@"{sys.executable}" "{entry}" %*\r\n')
    else:
        shim = bindir / prog_name
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{entry}" "$@"\n')
        shim.chmod(0o755)


@pytest.fixture
def powershell_tester(pwsh_available, tmp_path, monkeypatch):
    """Tester factory for an app defined in ``tests/completion/apps.py`` (the shim re-imports it by name)."""
    if not pwsh_available:
        pytest.skip("pwsh not available")
    from . import apps

    def _make_tester(app, prog_name="testapp"):
        names = [name for name, value in vars(apps).items() if value is app]
        if not names:
            raise ValueError("powershell_tester needs an app defined in tests/completion/apps.py")
        entry = tmp_path / f"{prog_name}_entry.py"
        entry.write_text(
            "import importlib.util\n"
            f"spec = importlib.util.spec_from_file_location('_completion_apps', {apps.__file__!r})\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            f"module.{names[0]}()\n"
        )
        write_shim(tmp_path / "bin", prog_name, entry)
        monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
        script = app.generate_completion(prog_name=prog_name, shell="powershell")
        return PowerShellCompletionTester(script, prog_name)

    return _make_tester


# --- Dynamic completion (Parameter.completer end-to-end) ---------------------
#
# Static completion is self-contained (the generated script needs nothing but a
# shell), but ``Parameter.completer`` completion calls *back into the installed
# program* as ``<prog> __complete <words...>`` on every TAB. To exercise that
# path in a real shell we must actually put a runnable ``<prog>`` on ``$PATH``.
#
# The tester below does exactly that:
#   1. writes the app source (which must define ``app`` and end with a
#      ``if __name__ == "__main__": app()`` guard) to a temp module,
#   2. imports it once to generate the completion script,
#   3. drops a tiny executable shim named ``<prog>`` on a temp ``$PATH`` entry
#      that dispatches to that module via the *current* interpreter (fast --
#      ``uv run`` startup would blow the shells' completion timeouts), and
#   4. hands back the ordinary per-shell tester, which now finds the shim.
#
# ``monkeypatch.setenv`` on ``PATH`` reaches all three shells with no tester
# changes: bash/fish inherit the parent env, and the zsh driver reads
# ``os.environ["PATH"]`` when building its restricted pexpect env.

_TESTER_BY_SHELL = {
    "bash": BashCompletionTester,
    "fish": FishCompletionTester,
    "zsh": ZshCompletionTester,
    "powershell": PowerShellCompletionTester,
}

_AVAILABLE_CHECK_BY_SHELL = {
    "bash": _check_bash_available,
    "fish": _check_fish_available,
    "zsh": _check_zsh_available,
    "powershell": _check_pwsh_available,
}


@pytest.fixture
def dynamic_completion_tester(tmp_path, monkeypatch, request):
    """Build a real-shell tester for an app that uses ``Parameter.completer``.

    Usage::

        def test_it(dynamic_completion_tester):
            tester = dynamic_completion_tester(APP_SOURCE, prog_name="deployer", shell="fish")
            assert tester.get_completions("deployer deploy --user ") == ["alice", "bob", "carol"]

    ``app_source`` is the full text of a module that defines ``app`` and ends
    with ``if __name__ == "__main__": app()``. Skips when the requested shell
    (or, for zsh, ``pexpect``) is unavailable.
    """

    def _make(app_source: str, *, prog_name: str = "deployer", shell: str = "bash"):
        if shell not in _TESTER_BY_SHELL:
            raise ValueError(f"unknown shell {shell!r}")
        # bash goes through the fixture so ``CYCLOPTS_TEST_BASH_MAJOR`` is enforced.
        available = request.getfixturevalue("bash_available") if shell == "bash" else _AVAILABLE_CHECK_BY_SHELL[shell]()
        if not available:
            pytest.skip(f"{shell} not available")

        # 1. Write and import the app module (guarded ``app()`` won't run on import).
        # An ASCII name: cmd.exe decodes the .cmd shim in the current console code page, which the completer changes.
        module_path = tmp_path / "app_module.py"
        module_path.write_text(app_source, encoding="utf-8")
        spec = importlib.util.spec_from_file_location(f"_dyn_{prog_name}_app", module_path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        # 2. Generate the completion script from the imported app.
        script = module.app.generate_completion(prog_name=prog_name, shell=shell)

        # 3. Fast executable shim on a temp PATH entry.
        bindir = tmp_path / "bin"
        write_shim(bindir, prog_name, module_path)
        monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")

        return _TESTER_BY_SHELL[shell](script, prog_name)

    return _make
