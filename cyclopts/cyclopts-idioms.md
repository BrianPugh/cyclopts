# Idiomatic Cyclopts

Cyclopts builds a CLI from a plain Python function: the signature picks positionals and options, type hints drive parsing and validation, and the docstring is the help page.
Keep commands ordinary functions, and add Cyclopts configuration only where a hint or docstring can't express it.

## Commands are plain functions

```python
from pathlib import Path
from typing import Literal

from cyclopts import App

app = App(name="files")


@app.command
def copy(src: Path, dst: Path, *, force: bool = False, mode: Literal["fast", "safe"] = "safe"):
    """Copy a file.

    Parameters
    ----------
    src
        File to copy.
    dst
        Destination path.
    force
        Overwrite dst if it exists.
    mode
        Copy strategy.
    """
    print(f"copy {src} -> {dst} force={force} mode={mode}")


if __name__ == "__main__":
    app()
```

Everything in the help page came from the function:

```console
$ files copy --help
Usage: files copy [OPTIONS] SRC DST

Copy a file.

╭─ Parameters ─────────────────────────────────────────────────────────────────╮
│ *  SRC --src           File to copy. [required]                              │
│ *  DST --dst           Destination path. [required]                          │
│    --force --no-force  Overwrite dst if it exists. [default: False]          │
│    --mode CHOICE       Copy strategy. [choices: fast, safe] [default: safe]  │
╰──────────────────────────────────────────────────────────────────────────────╯
```

- One command: `cyclopts.run(main)`, no `App` needed.
- Several commands: `App()` with the bare decorators `@app.command` and `@app.default`.
- Names come from Python names: `remove_user` becomes the command `remove-user`, `dry_run` becomes `--dry-run`. Don't restate them.
- Subcommand groups are apps: `users = App(name="users", help="Manage users.")`, then `app.command(users)`.
- `async def` commands run as-is; don't wrap them in `asyncio.run`.
- In large CLIs, `app.command("pkg.module:func", help="...")` imports the command only when it runs (the name `func` is still derived).

## The signature picks positionals and options

- A normal parameter accepts a positional value or its keyword (`files copy a b` or `files copy --src a --dst b`).
- A parameter after `*` is an option only; one before `/` is positional only.
- `*args` collects any number of positional values.

## Type hints drive parsing

- `bool` is a flag with an automatic `--no-` form.
- `Literal[...]` and `Enum` restrict values to choices. An `Enum` matches member *names* (`JSON_LINES` is typed `json-lines`), the reverse of Typer; use `Literal` for plain strings.
- `int | None = None` is an optional value; `list[Path]` takes several: `a b` as a positional, but `--path a --path b` as an option.
- Dataclasses, attrs classes, Pydantic models and `TypedDict` expand into groups of options.
- `cyclopts.types` has validated types such as `PositiveInt`, `ExistingFile` and `UInt16`.

Use one of these instead of parsing or validating a `str` inside the command.

## Help lives in the docstring

- The first line is the short description; each parameter's description is its help text.
- The type after a parameter's name (`src: Path`) is optional; the type hint already provides it.
- NumPy, Google, Sphinx and Epydoc styles all work.
- Dataclass and attrs fields take help from a string literal directly below the field.
- Don't pass `help=` to a command function or a `Parameter`; it duplicates the docstring. Sub-apps and lazy commands have no docstring to read, so give them `help=`.

## `Annotated` only for what hints can't express

```python
from typing import Annotated

from cyclopts import App, Parameter
from cyclopts.types import ExistingFile, PositiveInt

app = App(name="serve")


@app.default
def main(
    config: ExistingFile,
    *,
    port: PositiveInt = 8080,
    verbose: Annotated[int, Parameter(alias="-v", count=True)] = 0,
    token: Annotated[str | None, Parameter(env_var="SERVE_TOKEN")] = None,
):
    """Start the server.

    Parameters
    ----------
    config
        Server configuration file.
    port
        Port to listen on.
    verbose
        Verbosity; repeat for more (-vvv).
    token
        API token.
    """
    print(config, port, verbose, token is not None)


if __name__ == "__main__":
    app()
```

Keep every other parameter bare. For settings that apply app-wide, configure the `App` once:

- Short flags for everything: `App(default_parameter=Parameter(short_alias=True))` gives `--port` a `-p`.
- Env vars and config files: `App(config=[cyclopts.config.Env("MYAPP_"), cyclopts.config.Toml("myapp.toml")])`.

## Shared options are a flattened dataclass

```python
from dataclasses import dataclass

from cyclopts import App, Parameter


@Parameter(name="*")
@dataclass
class Server:
    url: str = "http://localhost"
    "Base URL of the server."

    timeout: float = 10.0
    "Request timeout in seconds."


app = App(name="client")


@app.command
def add(name: str, *, server: Server | None = None):
    """Add a user.

    Parameters
    ----------
    name
        Name of the user.
    """
    server = server or Server()
    print(f"POST {server.url}/users name={name} timeout={server.timeout}")


if __name__ == "__main__":
    app()
```

`name="*"` makes the fields `--url` and `--timeout` instead of `--server.url` and `--server.timeout`.
For app-wide setup that runs before every command (logging, a session), use a meta app.
Its launcher forwards the remaining tokens to `app`, and the program starts from `app.meta()`:

```python
from typing import Annotated

from cyclopts import App, Parameter

app = App(name="tool")


@app.command
def run(count: int):
    print(f"run {count}")


@app.meta.default
def launcher(*tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)], verbose: bool = False):
    if verbose:
        print("verbose on")
    return app(tokens)


if __name__ == "__main__":
    app.meta()
```

## Exit codes, version, packaging, tests

- The return value is the exit code: an `int` as-is, `True`/`None` exit 0, `False` exits 1, anything else is printed and exits 0. Return a code instead of calling `sys.exit`.
- `--version` is automatic, read from the package metadata; override with `App(version="1.2.3")`.
- Point the entry point straight at the app, with no wrapper function: `[project.scripts] my-cli = "my_pkg.cli:app"` (`my_pkg.cli:app.meta` when there's a meta app).
- Test by calling the app with a token list:

```python
from cyclopts import App

app = App()


@app.command
def add(a: int, b: int) -> int:
    return a + b


assert app(["add", "1", "2"], result_action="return_value") == 3
```

## Habits to leave behind

| Instead of | Write |
|---|---|
| `name: str = typer.Option(..., help="...")` | `*, name: str`, help in the docstring |
| `typer.Argument` vs `typer.Option` | position relative to `*` in the signature |
| `is_flag=True`, declared `--x/--no-x` | `x: bool = False` |
| `click.Choice([...])` | `Literal[...]` or an `Enum` |
| `Parameter(name="--dry-run")` on `dry_run` | nothing; the name is derived |
| `show_default=True` | nothing; defaults are shown |
| validating a `str` inside the command | a precise type or `cyclopts.types` |
| `@app.callback` for "no command given" | `@app.default` |
| `ctx.obj`, `@app.callback` for shared setup | a shared dataclass, or a meta app |
| `raise typer.Exit(code=1)` | `return 1` |
| a hand-written `--version` flag | nothing; it's automatic |
| `asyncio.run(...)` around an async command | register the `async def` directly |
| `def main(): app()` as the entry point | `my-cli = "my_pkg.cli:app"` (or `app.meta`) |
