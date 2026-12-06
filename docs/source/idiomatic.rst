.. _Idiomatic Cyclopts:

==================
Idiomatic Cyclopts
==================

Cyclopts builds the CLI from an ordinary Python function:

* The **signature** decides which parameters are positional and which are options.
* The **type hints** decide how each token is parsed and validated.
* The **docstring** becomes the help page.

Idiomatic Cyclopts code keeps the command a plain, readable function and adds Cyclopts-specific configuration only where a type hint or docstring can't express it.
This page is a short checklist of those idioms, written for both people and coding agents.

----------------------------
Start From A Plain Function
----------------------------

A single-command script needs nothing but :func:`cyclopts.run`:

.. code-block:: python

   from cyclopts import run

   def main(name: str, count: int = 1):
       """Greet someone.

       Parameters
       ----------
       name: str
           Who to greet.
       count: int
           Number of greetings.
       """
       for _ in range(count):
           print(f"Hello {name}!")

   if __name__ == "__main__":
       run(main)

For multiple commands, create an :class:`.App` and register functions with the bare decorators ``@app.command`` and ``@app.default``.
The command name comes from the function name (``remove_user`` becomes ``remove-user``), and every option name comes from its parameter name (``dry_run`` becomes ``--dry-run``).
Don't repeat those names in the decorator or in a :class:`.Parameter`.

.. code-block:: python

   from pathlib import Path
   from typing import Literal

   from cyclopts import App

   app = App(name="files")

   @app.command
   def copy(src: Path, dst: Path, *, force: bool = False, mode: Literal["fast", "safe"] = "safe"):
       """Copy a file.

       Parameters
       ----------
       src: Path
           File to copy.
       dst: Path
           Destination path.
       force: bool
           Overwrite ``dst`` if it exists.
       mode: Literal["fast", "safe"]
           Copy strategy.
       """
       print(f"copy {src} -> {dst} force={force} mode={mode}")

   @app.command
   def tag(*names: str, limit: int | None = None):
       """Tag one or more files.

       Parameters
       ----------
       names: str
           Tags to apply.
       limit: int | None
           Maximum number of files to tag.
       """
       print(names, limit)

   if __name__ == "__main__":
       app()

Everything on the help page below came from the function; there is no CLI-specific code:

.. code-block:: console

   $ files copy --help
   Usage: files copy [OPTIONS] SRC DST

   Copy a file.

   ╭─ Parameters ─────────────────────────────────────────────────────────────────╮
   │ *  SRC --src           File to copy. [required]                              │
   │ *  DST --dst           Destination path. [required]                          │
   │    --force --no-force  Overwrite dst if it exists. [default: False]          │
   │    --mode CHOICE       Copy strategy. [choices: fast, safe] [default: safe]  │
   ╰──────────────────────────────────────────────────────────────────────────────╯

   $ files copy a.txt b.txt --mode slow
   ╭─ Error ──────────────────────────────────────────────────────────────────────╮
   │ Invalid value "slow" for --mode. Choose from: "fast", "safe".                │
   ╰──────────────────────────────────────────────────────────────────────────────╯

------------------------------------------------
Let The Signature Pick Positionals And Options
------------------------------------------------

Cyclopts follows Python's own parameter kinds:

* A normal parameter (``src``) accepts a positional value *or* its keyword (``--src``).
* A keyword-only parameter (after ``*``) is an option only.
* A positional-only parameter (before ``/``) is positional only.
* ``*args`` collects any number of positional values (``tag a b c``).

To make something an option, put it after ``*``.
There is no separate "argument" vs "option" declaration.

---------------------------------
Let Type Hints Drive The Parsing
---------------------------------

* ``bool`` is a flag, with an automatic ``--no-`` negative.
* :obj:`~typing.Literal` and :class:`~enum.Enum` restrict the value to a set of choices.
* ``int | None = None`` is an optional option.
* ``list[Path]`` accepts multiple values.
* Dataclasses, attrs classes, Pydantic models and :class:`~typing.TypedDict` expand into a group of options.
* :mod:`cyclopts.types` provides validated types for common cases, like :obj:`~cyclopts.types.PositiveInt` and :obj:`~cyclopts.types.ExistingFile`.

Prefer one of these over parsing or validating a ``str`` by hand inside the command.
See :ref:`Coercion Rules` for the full list.

----------------------------------
Write The Help In The Docstring
----------------------------------

The docstring's first line is the command's short description, and each parameter's description becomes its help text.
NumPy, Google, Sphinx and Epydoc styles all work.
Dataclass and attrs fields take their help from a string placed directly below the field (see the ``Server`` example below).
Avoid ``help=`` arguments; they duplicate what the docstring already says and drift out of sync.

----------------------------------------------------
Use ``Annotated`` Only For What Hints Can't Express
----------------------------------------------------

Reach for ``Annotated[..., Parameter(...)]`` when a parameter needs something its type and name can't say, such as an extra short flag, an environment variable, or a custom validator:

.. code-block:: python

   from typing import Annotated

   from cyclopts import App, Parameter
   from cyclopts.types import ExistingFile, PositiveInt

   app = App(name="serve")

   @app.default
   def main(
       config: ExistingFile,
       *,
       port: PositiveInt = 8080,
       verbose: Annotated[bool, Parameter(alias="-v")] = False,
       token: Annotated[str | None, Parameter(env_var="SERVE_TOKEN")] = None,
   ):
       """Start the server.

       Parameters
       ----------
       config: ExistingFile
           Server configuration file.
       port: PositiveInt
           Port to listen on.
       verbose: bool
           Print each request.
       token: str | None
           API token.
       """
       print(config, port, verbose, token is not None)

   if __name__ == "__main__":
       app()

Keep the rest of the parameters bare.
For settings that apply to many parameters, set them once with :attr:`.App.default_parameter` (see :ref:`Default Parameter`), and load environment variables or config files for the whole app with :attr:`.App.config` (see :ref:`Config Files`).

----------------------------------------------
Share Options With A Dataclass, Nest With Apps
----------------------------------------------

Options that several commands share belong in a dataclass.
``@Parameter(name="*")`` flattens its fields into top-level options (``--url`` instead of ``--server.url``).
A group of subcommands is another :class:`.App`, registered with :meth:`app.command <.App.command>`.

.. code-block:: python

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
   users = App(name="users", help="Manage users.")
   app.command(users)

   @users.command
   def add(name: str, *, server: Server | None = None):
       """Add a user.

       Parameters
       ----------
       name: str
           Name of the user.
       """
       server = server or Server()
       print(f"POST {server.url}/users name={name} timeout={server.timeout}")

   @users.command
   def remove(name: str, *, server: Server | None = None) -> int:
       """Remove a user.

       Parameters
       ----------
       name: str
           Name of the user.
       """
       server = server or Server()
       if name == "admin":
           print("Refusing to remove admin.")
           return 1
       print(f"DELETE {server.url}/users/{name}")
       return 0

   if __name__ == "__main__":
       app()

.. code-block:: console

   $ client users add alice --url http://example.com --timeout 3
   POST http://example.com/users name=alice timeout=3.0

See :doc:`cookbook/sharing_parameters` for setup logic shared across commands.

------------------------------
Return Values And Exit Codes
------------------------------

A command's return value becomes the exit code: an ``int`` is used as-is, :obj:`True` and :obj:`None` exit ``0``, :obj:`False` exits ``1``, and any other value is printed before exiting ``0``.
Return a code instead of calling :func:`sys.exit` inside the command, so the function stays callable from Python and from tests.
See :doc:`app_calling` for the other :attr:`.App.result_action` choices.

In tests, call the app with a list of tokens and ``result_action="return_value"``:

.. code-block:: python

   from cyclopts import App

   app = App()

   @app.command
   def add(a: int, b: int) -> int:
       return a + b

   assert app(["add", "1", "2"], result_action="return_value") == 3

See :doc:`cookbook/unit_testing` for more.

------------------------------
Habits To Leave Behind
------------------------------

Code written in the style of Typer, Click or argparse usually carries configuration that Cyclopts derives on its own:

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Instead of
     - Write
   * - ``name: str = typer.Option(..., help="...")``
     - ``*, name: str``, with the help in the docstring.
   * - ``typer.Argument`` vs ``typer.Option``
     - Parameter position in the signature: before or after ``*``.
   * - ``is_flag=True``, ``--force/--no-force`` declarations
     - ``force: bool = False``.
   * - ``click.Choice([...])``
     - ``Literal[...]`` or an :class:`~enum.Enum`.
   * - ``Parameter(name="--dry-run")`` on ``dry_run``
     - Nothing; the name is derived.
   * - ``show_default=True``
     - Nothing; defaults are shown automatically.
   * - Validating a ``str`` inside the command
     - A precise type (``Path``, ``int``, :mod:`cyclopts.types`) or a :ref:`validator <Parameter Validators>`.
   * - ``ctx.obj`` / a callback for shared options
     - A shared dataclass parameter, or a :ref:`meta app <Meta App>` for app-wide setup.
   * - ``raise typer.Exit(code=1)``
     - ``return 1``.

------------------------
For Coding Agents
------------------------

To steer a coding agent toward these idioms, add something like this to your project's ``AGENTS.md`` or ``CLAUDE.md``:

.. code-block:: markdown

   This project's CLI uses Cyclopts (https://cyclopts.readthedocs.io).
   Follow https://cyclopts.readthedocs.io/en/latest/idiomatic.html:
   - Commands are plain functions registered with bare `@app.command` / `@app.default`.
   - Help text goes in the docstring, never in `help=`.
   - Parameters after `*` are options; the rest are positional-or-keyword.
   - Use precise type hints (`bool`, `Literal`, `Path`, `cyclopts.types`) instead of manual parsing.
   - Use `Annotated[..., Parameter(...)]` only for aliases, env vars, or validators.
   - Share options with a `@Parameter(name="*")` dataclass.

The full documentation is also available as `llms.txt <https://cyclopts.readthedocs.io/en/latest/llms.txt>`_ and `llms-full.txt <https://cyclopts.readthedocs.io/en/latest/llms-full.txt>`_.
