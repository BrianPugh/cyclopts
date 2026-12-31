.. _API:

===
API
===

.. autoclass:: cyclopts.App
   :members: default, command, version_print, help_print, interactive_shell, parse_commands, parse_known_args, parse_args, run_async, assemble_argument_collection, update, generate_docs, command_tree, generate_completion, install_completion, register_install_completion_command
   :special-members: __call__, __getitem__, __iter__

   .. attribute:: name
      :type: Optional[Union[str, Iterable[str]]]
      :value: None

      Name of application, or subcommand if registering to another application. Name resolution order:

      1. User specified :attr:`~.App.name` parameter.
      2. If a :attr:`~.App.default` function has been registered, the name of that function.
      3. If the program was started with ``python -m <module>``, ``python -m <module>``
         (like :mod:`argparse`; the interpreter's own name is used, e.g. ``python3``).
      4. If the module name is ``__main__.py``, the name of the encompassing package.
      5. The value of :data:`sys.argv[0] <sys.argv>`; i.e. the name of the python script.

      Multiple names can be provided in the case of a subcommand, but this is relatively unusual.

      Special value ``"*"`` can be used when registering sub-apps with :meth:`~.App.command` to flatten all commands from the sub-app into the parent app. See :ref:`Flattening SubCommands` for details.

      Example:

      .. code-block:: python

         from cyclopts import App

         app = App()
         app.command(App(name="foo"))

         @app["foo"].command
         def bar():
             print("Running bar.")

         app()

      .. code-block:: console

         $ my-script foo bar
         Running bar.

   .. attribute:: alias
      :type: Optional[Union[str, Iterable[str]]]
      :value: None

      Extends :attr:`.name` with additional names.
      Unlike :attr:`.name`, this does not override Cyclopts-derived names.

      .. code-block:: python

         from cyclopts import App

         app = App()

         @app.command(alias="bar")
         def foo():
             print("Running foo.")

         app()

      .. code-block:: console

         $ my-script foo
         Running bar.

         $ my-script bar
         Running bar.

   .. attribute:: synonym
      :type: Optional[Union[str, Iterable[str]]]
      :value: None

      Alternate names that trigger a "Did you mean..." suggestion when typed, but do **not**
      register the command under those names.

      Unlike :attr:`.alias`, synonyms are not runnable and are hidden from ``--help``.
      They exist to guide users who type a semantically equivalent but orthographically
      dissimilar token that Cyclopts' fuzzy matcher would otherwise miss (e.g., ``remove``
      when the command is ``uninstall``).

      .. code-block:: python

         from cyclopts import App

         app = App()

         @app.command(synonym=["remove", "rm"])
         def uninstall(name: str):
             print(f"uninstalling {name}")

         app()

      .. code-block:: console

         $ my-script uninstall mypackage
         uninstalling mypackage

         $ my-script remove mypackage
         Unknown command "remove". Did you mean "uninstall"? Available commands: uninstall.

      See :ref:`Synonyms` for details.

   .. attribute:: help
      :type: Optional[str]
      :value: None

      Text to display on help screen.
      If not supplied, fallbacks to parsing the docstring of function registered with :meth:`.App.default`.

      .. code-block:: python

         from cyclopts import App

         app = App(help="This is my help string.")
         app()

      .. code-block:: console

         $ my-script --help
         Usage: scratch.py COMMAND

         This is my help string.

         ╭─ Commands ────────────────────────────────────────────────────────────╮
         │ --help -h  Display this message and exit.                             │
         │ --version  Display application version.                               │
         ╰───────────────────────────────────────────────────────────────────────╯

   .. attribute:: help_flags
      :type: Union[str, Iterable[str]]
      :value: ("--help", "-h")

      CLI flags that trigger :meth:`help_print`.
      Set to an empty list to disable this feature.
      Defaults to ``["--help", "-h"]``.

   .. attribute:: help_format
      :type: Optional[Literal["plaintext", "markdown", "md", "restructuredtext", "rst"]]
      :value: None

      The markup language used in function docstring.
      If :obj:`None`, fallback to parenting :attr:`~.App.help_format`.
      If no :attr:`~.App.help_format` is defined, falls back to ``"markdown"``.

   .. attribute:: help_formatter
      :type: Union[None, Literal["default", "plain"], HelpFormatter]
      :value: None

      Help formatter to use for rendering help panels.

      * If :obj:`None` (default), inherits from parent :class:`.App`, eventually defaulting to :class:`~cyclopts.help.DefaultFormatter`.

      * If ``"default"``, uses :class:`~cyclopts.help.DefaultFormatter`.

      * If ``"plain"``, uses :class:`~cyclopts.help.PlainFormatter` for no-frills plain text output.

      * If a callable (see :class:`~cyclopts.help.protocols.HelpFormatter` protocol), uses the provided formatter.

      Example:

      .. code-block:: python

         from cyclopts import App
         from cyclopts.help import DefaultFormatter, PlainFormatter, PanelSpec

         # Use plain text formatter
         app = App(help_formatter="plain")

         # Use default formatter with customization
         app = App(help_formatter=DefaultFormatter(
             panel_spec=PanelSpec(border_style="blue")
         ))

      See :ref:`Help Customization` for detailed examples and advanced usage.

   .. attribute:: help_prologue
      :type: Optional[str]
      :value: None

      Text to display at the beginning of the help screen, before the usage section.
      If :obj:`None`, no prologue is displayed.
      If not set, attempts to inherit from parenting :class:`.App`.

      The prologue supports the same formatting as :attr:`help` based on :attr:`help_format` (markdown, plaintext, restructuredtext, or rich).

      Example:

      .. code-block:: python

         from cyclopts import App

         app = App(
             name="myapp",
             help="My application help.",
             help_prologue=f"myapp, v1.0.0 (http://example.myapp.com)"
         )
         app()

      .. code-block:: console

         $ my-script --help
         myapp, v1.0.0 (http://example.myapp.com)

         Usage: myapp COMMAND

         My application help.

         ╭─ Commands ────────────────────────────────────────────────────────────╮
         │ --help -h  Display this message and exit.                             │
         │ --version  Display application version.                               │
         ╰───────────────────────────────────────────────────────────────────────╯

   .. attribute:: help_epilogue
      :type: Optional[str]
      :value: None

      Text to display at the end of the help screen, after all help panels.
      Commonly used for version information, contact details, or additional notes.
      If :obj:`None`, no epilogue is displayed.
      If not set, attempts to inherit from parenting :class:`.App`.

      The epilogue supports the same formatting as :attr:`help` based on :attr:`help_format` (markdown, plaintext, restructuredtext, or rich).

      Example:

      .. code-block:: python

         from cyclopts import App

         app = App(
             name="myapp",
             help="My application help.",
             help_epilogue="Support: support@example.com"
         )
         app()

      .. code-block:: console

         $ my-script --help
         Usage: myapp COMMAND

         My application help.

         ╭─ Commands ────────────────────────────────────────────────────────────╮
         │ --help -h  Display this message and exit.                             │
         │ --version  Display application version.                               │
         ╰───────────────────────────────────────────────────────────────────────╯

         Support: support@example.com

   .. attribute:: help_on_error
      :type: Optional[bool]
      :value: None

      Prints the help-page before printing an error.
      If not set, attempts to inherit from parenting :class:`.App`, eventually defaulting to :obj:`False`.

   .. attribute:: print_error
      :type: Optional[bool]
      :value: None

      Print a rich-formatted error on error.
      If not set, attempts to inherit from parenting :class:`.App`, eventually defaulting to :obj:`True`.

   .. attribute:: exit_on_error
      :type: Optional[bool]
      :value: None

      If there is an error parsing the CLI tokens, invoke :func:`sys.exit(2) <sys.exit>`.
      Otherwise, continue to raise the exception.
      Only applies to Cyclopts parsing/validation errors; exceptions raised by the command function itself always propagate.
      If not set, attempts to inherit from parenting :class:`.App`, eventually defaulting to :obj:`True`.

   .. attribute:: verbose
      :type: Optional[bool]
      :value: None

      Populate exception strings with more information intended for developers.
      If not set, attempts to inherit from parenting :class:`.App`, eventually defaulting to :obj:`False`.

   .. attribute:: error_formatter
      :type: Optional[Callable[[CycloptsError], Any]]
      :value: None

      A callable that formats :exc:`.CycloptsError` exceptions for display.
      The callable receives the exception and should return any Rich-printable object (string, :class:`~rich.text.Text`, :class:`~rich.panel.Panel`, etc.).
      If not set, attempts to inherit from parenting :class:`.App`, eventually defaulting to :func:`.CycloptsPanel`.

      See :ref:`Custom Error Formatting` for examples.

   .. attribute:: version_format
      :type: Optional[Literal["plaintext", "markdown", "md", "restructuredtext", "rst"]]
      :value: None

      The markup language used in the version string.
      If :obj:`None`, fallback to parenting :attr:`~.App.version_format`.
      If no :attr:`~.App.version_format` is defined, falls back to resolved :attr:`~.App.help_format`.

   .. attribute:: usage
      :type: Optional[str]
      :value: None

      Text to be displayed in lieue of the default ``Usage: app COMMAND ...`` at the beginning of the help-page.
      Set to an empty-string ``""`` to disable showing the default usage.

   .. attribute:: show
      :type: bool
      :value: True

      Show this **command** on the help screen.
      Hidden commands (``show=False``) are still executable.

      .. code-block:: python

         from cyclopts import App
         app = App()

         @app.command
         def foo():
            print("Running foo.")

         @app.command(show=False)
         def bar():
            print("Running bar.")

         app()

      .. code-block:: console

         $ my-script foo
         Running foo.

         $ my-script bar
         Running bar.

         $ my-script --help
         Usage: scratch.py COMMAND

         ╭─ Commands ─────────────────────────────────────────────────╮
         │ foo                                                        │
         │ --help -h  Display this message and exit.                  │
         │ --version  Display application version.                    │
         ╰────────────────────────────────────────────────────────────╯

   .. attribute:: sort_key
      :type: Any
      :value: None

      Modifies command display order on the help-page.

      1. If :attr:`sort_key` is a generator, it will be consumed immediately with :func:`next` to get the actual value.

      2. If :attr:`sort_key`, or any of it's contents, are ``Callable``, then invoke it ``sort_key(app)`` and apply the returned value to (3) if :obj:`None`, (4) otherwise.

      3. For all commands with ``sort_key==None`` (default value), sort them alphabetically.
         These sorted commands will be displayed **after** ``sort_key != None`` list (see 4).

      4. For all commands with ``sort_key!=None``, sort them by ``(sort_key, app.name)``.
         It is the user's responsibility that ``sort_key`` s are comparable.

      Example usage:

      .. code-block:: python

         from cyclopts import App

         app = App()

         @app.command  # sort_key not specified; will be sorted AFTER bob/charlie.
         def alice():
             """Alice help description."""

         @app.command(sort_key=2)
         def bob():
             """Bob help description."""

         @app.command(sort_key=1)
         def charlie():
             """Charlie help description."""

         app()

      Resulting help-page:

      .. code-block:: text

         Usage: demo.py COMMAND

         ╭─ Commands ──────────────────────────────────────────────────╮
         │ charlie    Charlie help description.                        │
         │ bob        Bob help description.                            │
         │ alice      Alice help description.                          │
         │ --help -h  Display this message and exit.                   │
         │ --version  Display application version.                     │
         ╰─────────────────────────────────────────────────────────────╯

      Using generators (e.g., :func:`itertools.count`):

      .. code-block:: python

         import itertools
         from cyclopts import App

         app = App()
         counter = itertools.count()

         @app.command(sort_key=counter)
         def beta():
             """Beta help description."""

         @app.command(sort_key=counter)
         def alpha():
             """Alpha help description."""

         app()

      .. code-block:: text

         Usage: demo.py COMMAND

         ╭─ Commands ──────────────────────────────────────────────────╮
         │ beta       Beta help description.                           │
         │ alpha      Alpha help description.                          │
         │ --help -h  Display this message and exit.                   │
         │ --version  Display application version.                     │
         ╰─────────────────────────────────────────────────────────────╯

   .. attribute:: version
      :type: Union[None, str, Callable]
      :value: None

      Version to be displayed when a :attr:`version_flags` is parsed.
      Defaults to the version of the package instantiating :class:`.App`.
      If a :obj:`~typing.Callable`, it will be invoked with no arguments when version is queried.

   .. attribute:: version_flags
      :type: Union[str, Iterable[str]]
      :value: ("--version",)

      Token(s) that trigger :meth:`version_print`.
      Set to an empty list to disable version feature.
      Defaults to ``["--version"]``.

   .. attribute:: console
      :type: ~rich.console.Console
      :value: None

      Default :class:`~rich.console.Console` to use when displaying runtime messages.
      Cyclopts console resolution is as follows:

      #. Any explicitly passed in console to methods like :meth:`.App.__call__`, :meth:`.App.parse_args`, etc.
      #. The relevant subcommand's :attr:`.App.console` attribute, if not :obj:`None`.
      #. The parenting :attr:`.App.console` (and so on), if not :obj:`None`.
      #. If all values are :obj:`None`, then the default :class:`~rich.console.Console` is used.

   .. attribute:: error_console
      :type: ~rich.console.Console
      :value: None

      Default :class:`~rich.console.Console` to use when displaying error messages.
      Cyclopts error_console resolution is as follows:

      #. Any explicitly passed in error_console to methods like :meth:`.App.__call__`, :meth:`.App.parse_args`, etc.
      #. The relevant subcommand's :attr:`.App.error_console` attribute, if not :obj:`None`.
      #. The parenting :attr:`.App.error_console` (and so on), if not :obj:`None`.
      #. If all values are :obj:`None`, then a default :class:`~rich.console.Console` with ``stderr=True`` is used.

      This separation of error output from normal output follows Unix conventions, allowing
      users to redirect error messages independently from normal output (e.g., ``program > output.txt 2> errors.txt``).

   .. attribute:: default_parameter
      :type: Parameter
      :value: None

      Default :class:`.Parameter` configuration. Unspecified values of command-annotated :class:`.Parameter` will inherit these values.
      See :ref:`Default Parameter` for more details.

   .. attribute:: group
      :type: Union[None, str, Group, Iterable[Union[str, Group]]]
      :value: None

      The group(s) that :attr:`default_command` belongs to.

      * If :obj:`None`, defaults to the ``"Commands"`` group.

      * If :obj:`str`, use an existing :class:`.Group` (from neighboring sub-commands) with name,
        **or** create a :class:`.Group` with provided name if it does not exist.

      * If :class:`.Group`, directly use it.

   .. attribute:: group_commands
      :type: Group
      :value: Group("Commands")

      The default :class:`.Group` that sub-commands are assigned to.

   .. attribute:: group_arguments
      :type: Group
      :value: Group("Arguments")

      The default :class:`.Group` that positional-only parameters are assigned to.

   .. attribute:: group_parameters
      :type: Group
      :value: Group("Parameters")

      The default :class:`.Group` that non-positional-only parameters are assigned to.

   .. attribute:: validator
      :type: Union[None, Callable, list[Callable]]
      :value: []

      A function (or list of functions) where all the converted CLI-provided variables will be **keyword-unpacked**,
      regardless of their positional/keyword-type in the command function signature.
      The python variable names will be used, which may differ from their CLI names.

      Example usage:

      .. code-block:: python

         def validator(**kwargs):
             "Raise an exception if something is invalid."

      This validator runs **after** :class:`.Parameter` and :class:`.Group` validators.

   .. attribute:: name_transform
      :type: Optional[Callable[[str], str]]
      :value: None

      A function that converts function names to their CLI command counterparts.

      The function must have signature:

      .. code-block:: python

         def name_transform(s: str) -> str:
             ...

      The returned string should be **without** a leading ``--``.
      If :obj:`None` (default value), uses :func:`~.default_name_transform`.
      Subapps inherit from the first non-:obj:`None` parent :attr:`name_transform`.

   .. attribute:: config
      :type: Union[None, Callable, Iterable[Callable]]
      :value: None

      A function or list of functions that are consecutively executed after parsing CLI tokens and environment variables.
      These function(s) are called **before** any conversion and validation.
      Each config function must have signature:

      .. code-block:: python

         def config(app: "App", commands: Tuple[str, ...], arguments: ArgumentCollection):
             """Modifies given mapping inplace with some injected values.

             Parameters
             ----------
             app: App
                The current command app being executed.
             commands: Tuple[str, ...]
                The CLI strings that led to the current command function.
             arguments: ArgumentCollection
                Complete ArgumentCollection for the app.
                Modify this collection inplace to influence values provided to the function.
             """

      The intended use-case of this feature is to allow users to specify functions that can load defaults from some external configuration.
      See :ref:`cyclopts.config <API Config>` for useful builtins and :ref:`Config Files` for examples.

   .. attribute:: end_of_options_delimiter
      :type: Optional[str]
      :value: None

      All tokens after this delimiter will be force-interpreted as positional arguments.
      If not set, attempts to inherit from parenting :class:`.App`, eventually defaulting to POSIX-standard ``"--"``.
      Set to an empty string to disable.

   .. attribute:: argfile_prefix
      :type: Optional[str]
      :value: None

      Read CLI arguments from a file when a token starts with this prefix.
      Similar to :mod:`argparse`'s ``fromfile_prefix_chars``.
      Defaults to :obj:`None` (disabled).
      Set it on the root :class:`.App`: files are expanded before commands are resolved,
      so a value set on a sub-command has no effect.

      Each line of the file is one argument, used as-is.
      The token is replaced in-place by the file's arguments before any other parsing,
      so a file can contain commands, options and values.
      Paths are relative to the current working directory.
      An argument file may reference other argument files.
      Tokens after :attr:`end_of_options_delimiter` are not expanded.

      .. code-block:: python

         from cyclopts import App

         app = App(argfile_prefix="@")

         @app.command
         def run(*, host: str, port: int = 8080):
             print(f"{host}:{port}")

         app()

      .. code-block:: text

         # run.args
         run
         --host
         db.example.internal
         --port
         5432

      .. code-block:: console

         $ my-app @run.args
         db.example.internal:5432

   .. attribute:: parse_mode
      :type: Optional[Literal["fallthrough", "strict"]]
      :value: None

      Controls how parameters are scoped across command levels in :ref:`Meta App` patterns.
      If not set, attempts to inherit from parenting :class:`.App`, eventually defaulting to ``"fallthrough"``.

      - ``"fallthrough"``: Unmatched parameters fall through to parent levels. When both a parent and child define the same flag, the child wins.
      - ``"strict"``: Parameters only bind to the command level where they appear. A parent-level parameter placed after a subcommand is rejected with a helpful error message.

      See :ref:`Parse Mode` for detailed documentation and examples.

      .. code-block:: python

         from cyclopts import App

         app = App(parse_mode="strict")

   .. attribute:: suppress_keyboard_interrupt
      :type: bool
      :value: True

      If the application receives a keyboard interrupt (Ctrl-C), suppress the error message and exit gracefully.
      Set to :obj:`False` to let :class:`KeyboardInterrupt` propagate normally.

   .. attribute:: backend
      :type: Optional[Literal["asyncio", "trio"] | Callable[[Coroutine[Any, Any, Any]], Any]]
      :value: None

      The async backend to use when executing async commands.
      If not set, attempts to inherit from parenting :class:`.App`, eventually defaulting to ``"asyncio"``.
      In addition to the built-in ``"asyncio"`` and ``"trio"`` backends, a callable may be supplied.
      It receives the coroutine created for the async command and must return the command's result,
      letting you use alternative event loops or configure the built-in one.

      Example:

      .. code-block:: python

         from cyclopts import App

         app = App(backend="asyncio")

         @app.default
         async def main():
             await some_async_operation()

         app()

      The backend can also be overridden on a per-call basis:

      .. code-block:: python

         app(backend="trio")  # Override the app's backend for this call

      For example, use :func:`functools.partial` to enable asyncio debug mode, or use the
      bound :meth:`asyncio.Runner.run` method while you control the runner's lifetime:

      .. code-block:: python

         import asyncio
         from functools import partial

         from cyclopts import App

         app = App(backend=partial(asyncio.run, debug=True))

         with asyncio.Runner() as runner:
             app([], backend=runner.run)

      A callable backend is only called for async commands; synchronous commands are executed
      directly. Callable backends are not used by :meth:`.App.run_async`, which always awaits the
      command in the caller's existing event loop.

      ``trio.run`` and ``anyio.run`` cannot be passed directly because they take an async function
      rather than a coroutine. Use ``backend="trio"`` to run commands with trio, and a small wrapper
      for anyio:

      .. code-block:: python

         import anyio

         from cyclopts import App

         async def await_coroutine(coro):
             return await coro

         app = App(backend=lambda coro: anyio.run(await_coroutine, coro))

      Use ``cyclopts.AsyncBackend`` to annotate your own variables and parameters that hold a backend.

   .. attribute:: result_action
      :type: Literal["return_value", "call_if_callable", "print_non_int_return_int_as_exit_code", "print_str_return_int_as_exit_code", "print_str_return_zero", "print_non_none_return_int_as_exit_code", "print_non_none_return_zero", "return_int_as_exit_code_else_zero", "print_non_int_sys_exit", "sys_exit", "sys_exit_if_non_zero_else_return", "return_none", "return_zero", "print_return_zero", "sys_exit_zero", "print_sys_exit_zero"] | Callable[[Any], Any] | Iterable[Literal[...] | Callable[[Any], Any]] | None
      :value: None

      Controls how :meth:`.App.__call__` and :meth:`.App.run_async` handle command return values. By default (``"print_non_int_sys_exit"``), the app will call :func:`sys.exit` with an appropriate exit code. This default was chosen for consistent functionality between standalone scripts, and console entrypoints.

      Can be a predefined literal string, a custom callable that takes the result and returns a processed value, or a **sequence of actions** to be applied left-to-right in a pipeline.

      Every predefined mode is listed below with its exact behavior. See :ref:`Result Action` for a higher-level overview and common gotchas.

      .. list-table::
         :header-rows: 1
         :widths: 28 32 40
         :class: result-action-modes

         * - ``result_action``
           - Effect
           - Equivalent code
         * - ``"return_value"``
           - ``app()`` returns the command's value unchanged. Best for embedding or testing.
           - .. code-block:: python

                return result
         * - ``"call_if_callable"``
           - Calls the result if it's callable, otherwise returns it unchanged. Compose with another action; see :ref:`Dataclass Commands`.
           - .. code-block:: python

                return (
                    result()
                    if callable(result)
                    else result
                )
         * - ``"print_non_int_sys_exit"`` (**default**)
           - Prints non-int results, then :func:`sys.exit` with the exit code.
           - .. code-block:: python

                if isinstance(result, bool):
                    sys.exit(0 if result else 1)
                elif isinstance(result, int):
                    sys.exit(result)
                elif result is not None:
                    print(result)
                    sys.exit(resolve_returncode(result))
                else:
                    sys.exit(resolve_returncode(result))
         * - ``"sys_exit"``
           - Never prints; :func:`sys.exit` with the exit code.
           - .. code-block:: python

                if isinstance(result, bool):
                    sys.exit(0 if result else 1)
                elif isinstance(result, int):
                    sys.exit(result)
                else:
                    sys.exit(resolve_returncode(result))
         * - ``"sys_exit_if_non_zero_else_return"``
           - Returns the exit code on success (``0``); only calls :func:`sys.exit` when the exit code is non-zero.
           - .. code-block:: python

                if isinstance(result, bool):
                    returncode = 0 if result else 1
                elif isinstance(result, int):
                    returncode = result
                else:
                    returncode = resolve_returncode(result)
                if returncode == 0:
                    return returncode
                sys.exit(returncode)
         * - ``"return_int_as_exit_code_else_zero"``
           - Never prints; returns int/bool as the exit code, else ``0``.
           - .. code-block:: python

                if isinstance(result, bool):
                    return 0 if result else 1
                elif isinstance(result, int):
                    return result
                else:
                    return resolve_returncode(result)
         * - ``"print_non_int_return_int_as_exit_code"``
           - Prints non-int results; returns int/bool as the exit code, else ``0``.
           - .. code-block:: python

                if isinstance(result, bool):
                    return 0 if result else 1
                elif isinstance(result, int):
                    return result
                elif result is not None:
                    print(result)
                    return resolve_returncode(result)
                else:
                    return resolve_returncode(result)
         * - ``"print_str_return_int_as_exit_code"``
           - Prints only ``str`` results; returns int/bool as the exit code, else ``0``.
           - .. code-block:: python

                if isinstance(result, str):
                    print(result)
                    return resolve_returncode(result)
                elif isinstance(result, bool):
                    return 0 if result else 1
                elif isinstance(result, int):
                    return result
                else:
                    return resolve_returncode(result)
         * - ``"print_non_none_return_int_as_exit_code"``
           - Prints all non-``None`` results; returns int/bool as the exit code, else ``0``.
           - .. code-block:: python

                if result is not None:
                    print(result)
                if isinstance(result, bool):
                    return 0 if result else 1
                elif isinstance(result, int):
                    return result
                return resolve_returncode(result)
         * - ``"print_str_return_zero"``
           - Prints only ``str`` results; always returns ``0``.
           - .. code-block:: python

                if isinstance(result, str):
                    print(result)
                return resolve_returncode(result)
         * - ``"print_non_none_return_zero"``
           - Prints all non-``None`` results; always returns ``0``.
           - .. code-block:: python

                if result is not None:
                    print(result)
                return resolve_returncode(result)
         * - ``"print_return_zero"``
           - Prints the result (even ``None``); always returns ``0``.
           - .. code-block:: python

                print(result)
                return resolve_returncode(result)
         * - ``"return_zero"``
           - Never prints; always returns ``0``.
           - .. code-block:: python

                return resolve_returncode(result)
         * - ``"return_none"``
           - Never prints; always returns ``None``.
           - .. code-block:: python

                return None
         * - ``"sys_exit_zero"``
           - Never prints; always :func:`sys.exit(0) <sys.exit>`.
           - .. code-block:: python

                sys.exit(resolve_returncode(result))
         * - ``"print_sys_exit_zero"``
           - Prints the result (even ``None``); always :func:`sys.exit(0) <sys.exit>`.
           - .. code-block:: python

                print(result)
                sys.exit(resolve_returncode(result))

      .. note::

         ``bool`` results are treated as exit codes: :obj:`True` → ``0`` (success), :obj:`False` → ``1``. Where the table above says "``0``", the value is actually :func:`~cyclopts.resolve_returncode` of the result, which is ``0`` unless the result defines a :ref:`__cyclopts_returncode__ <custom-return-code-protocol>` method.

      **Custom Callable**

         Provide a function for fully custom result handling. Receives the command's return value and returns a processed value.

         .. code-block:: python

            def custom_handler(result):
                if result is None:
                    return 0
                elif isinstance(result, str):
                    print(f"[OUTPUT] {result}")
                    return 0
                return result

            app = App(result_action=custom_handler)

      **Sequence of Actions**

         Provide a sequence (list or tuple) of actions to create a result-processing pipeline. Actions are applied left-to-right, with each action receiving the result of the previous action.

         .. code-block:: python

            def uppercase(result):
                return result.upper() if isinstance(result, str) else result

            def add_prefix(result):
                return f"[OUTPUT] {result}" if isinstance(result, str) else result

            # Pipeline: result → uppercase → add_prefix → return
            app = App(result_action=[uppercase, add_prefix, "return_value"])

            @app.command
            def greet(name: str) -> str:
                return f"hello {name}"

            result = app(["greet", "world"])
            # result == "[OUTPUT] HELLO WORLD"

         Actions in a sequence can be any combination of predefined literal strings and custom callables. Empty sequences raise a ``ValueError`` at app initialization.

      Example:

      .. code-block:: python

         from cyclopts import App

         # For CLI applications with console_scripts entry points
         app = App(result_action="print_non_int_return_int_as_exit_code")

         @app.command
         def greet(name: str) -> str:
             return f"Hello {name}!"

         app()

      See :ref:`Result Action` for detailed examples and usage patterns.

.. autoclass:: cyclopts.Parameter
   :special-members: __call__

   .. attribute:: name
      :type: Union[None, str, Iterable[str]]
      :value: None

      Name(s) to expose to the CLI, **replacing** the Cyclopts-derived name.
      If not specified, cyclopts will apply :attr:`name_transform` to the python parameter name.
      To add a short flag or an extra spelling while keeping the derived name, use :attr:`.alias` instead.

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.default
         def main(foo: Annotated[int, Parameter(name=("bar", "-b"))]):
            print(f"{foo=}")

         app()

      .. code-block:: console

         $ my-script --help
         Usage: main COMMAND [ARGS] [OPTIONS]

         ╭─ Commands ─────────────────────────────────────────────────────╮
         │ --help -h  Display this message and exit.                      │
         │ --version  Display application version.                        │
         ╰────────────────────────────────────────────────────────────────╯
         ╭─ Parameters ───────────────────────────────────────────────────╮
         │ *  BAR --bar  -b  [required]                                   │
         ╰────────────────────────────────────────────────────────────────╯

         $ my-script --bar 100
         foo=100

         $ my-script -b 100
         foo=100

      If specifying name in a nested data structure (e.g. a dataclass), beginning the name with a hyphen ``-`` will override any hierarchical dot-notation.

      .. code-block:: python

         from cyclopts import App, Parameter
         from dataclasses import dataclass
         from typing import Annotated

         app = App()

         @dataclass
         class User:
            id: int  # default behavior
            email: Annotated[str, Parameter(name="--email")]  # overrides
            pwd: Annotated[str, Parameter(name="password")]  # dot-notation with parent

         @app.command
         def create(user: User):
            print(f"Creating {user=}")

         app()

      .. code-block:: console

         $ my-script create --help
         Usage: scratch.py create [ARGS] [OPTIONS]

         ╭─ Parameters ───────────────────────────────────────────────────╮
         │ *  USER.ID --user.id  [required]                               │
         │ *  EMAIL --email      [required]                               │
         │ *  USER.PASSWORD      [required]                               │
         │      --user.password                                           │
         ╰────────────────────────────────────────────────────────────────╯

   .. attribute:: alias
      :type: Union[None, str, Iterable[str]]
      :value: None

      Additional name(s) to expose to the CLI.
      Unlike :attr:`.name`, this does not override Cyclopts-derived names, so it is the preferred way to add a short flag.

      .. code-block:: python

         @app.default
         def main(foo: Annotated[int, Parameter(alias="-f")]):
             pass

      This is equivalent to, but terser than, ``Parameter(name=["--foo", "-f"])``.

   .. attribute:: short_alias
      :type: Union[bool, Callable[[FieldInfo, frozenset[str]], Union[str, Iterable[str], None]]]
      :value: None

      When ``True``, automatically generates a single-letter short flag (e.g. ``--verbose`` also gets ``-v``).
      The short flag is **appended** as an additional name; it does not override the long name.
      This pairs with :attr:`.alias`: use ``alias`` to specify a name yourself, or ``short_alias`` to have Cyclopts derive one.

      The letter is the first character of the parameter's CLI name (after :attr:`.name_transform`), lowercased.
      If that letter is already claimed, the uppercase variant is tried; if both are taken, no short flag is generated.
      Reserved short flags (``-h``, and ``-v`` when a short version flag is configured) are never claimed.
      Explicitly setting :attr:`.alias` or :attr:`.name` on a parameter suppresses auto-generation for it and reserves those letters.

      Only **root-namespace** parameters that bind input directly receive a short flag.
      A container parameter (e.g. a dataclass whose fields become ``--user.name`` options) gets no short flag, and neither do its promoted child fields; ``short_alias`` is inert on a field that stays namespaced.
      To give a nested field a short flag, flatten it to the root namespace with ``Parameter(name="*")``.
      :obj:`~enum.Flag` parameters are the exception: because they consume tokens directly (e.g. ``--perm read write``), the flag itself does receive a short, even though it also exposes per-member options.
      A boolean parameter that defaults to :obj:`True` also gets no short, since the positive short would be a no-op and the off-switch ``--no-flag`` is long-only; the letter is left free for another parameter.

      For full control, supply a callable ``(field_info, used_short_aliases) -> Union[str, Iterable[str], None]`` that returns the short name(s) to use (or :obj:`None` to skip).
      Consult ``used_short_aliases`` to pick a free letter; any returned name already claimed by an earlier parameter is dropped (first-wins).

      .. code-block:: python

         app = App(default_parameter=Parameter(short_alias=True))

         @app.command
         def deploy(env: str = "staging", replicas: int = 10):
             pass

      .. code-block:: console

         $ my-script deploy -e prod -r 5

   .. attribute:: converter
      :type: Optional[Callable]
      :value: None

      A function that converts tokens into an object. The converter should have signature:

      .. code-block:: python

          def converter(type_, tokens) -> Any:
              pass

      Where ``type_`` is the parameter's type hint, and ``tokens`` is either:

      * A ``list[cyclopts.Token]`` of CLI tokens (most commonly).

        .. code-block:: python

           from cyclopts import App, Parameter
           from typing import Annotated

           app = App()

           def converter(type_, tokens):
              assert type_ == tuple[int, int]
              return tuple(2 * int(x.value) for x in tokens)

           @app.default
           def main(coordinates: Annotated[tuple[int, int], Parameter(converter=converter)]):
              print(f"{coordinates=}")

           app()

        .. code-block:: console

           $ python my-script.py 7 12
           coordinates=(14, 24)

      * A ``dict`` of :class:`.Token` if keys are specified in the CLI. E.g.

        .. code-block:: console

           $ python my-script.py --foo.key1=val1

        would be parsed into:

        .. code-block:: python

           tokens = {
              "key1": ["val1"],
           }

      If not provided, defaults to Cyclopts's internal coercion engine.
      If a pydantic type-hint is provided, Cyclopts will disable its internal coercion
      engine (including this `converter` argument) and leave the coercion to pydantic.

      The number of tokens passed to the converter is inferred from the type hint by default,
      but can be explicitly controlled with :attr:`~.Parameter.n_tokens`. This is useful when
      the type signature doesn't match the desired CLI token consumption. When loading complex
      objects with multiple fields, it may also be useful to combine with :attr:`~.Parameter.accepts_keys`.

      **Decorating Converters:** Converter functions can be decorated with :class:`.Parameter` to define
      reusable conversion behavior:

      .. code-block:: python

         @Parameter(n_tokens=1, accepts_keys=False)
         def load_from_id(type_, tokens):
             """Load object from database by ID."""
             return fetch_from_db(tokens[0].value)

         @app.default
         def main(obj: Annotated[MyType, Parameter(converter=load_from_id)]):
             # Automatically inherits n_tokens=1 and accepts_keys=False
             pass

      **Classmethod Support:** Converters can be classmethods. Use string references for class decoration
      or direct references in annotations. Classmethod signature should be ``(cls, tokens)`` instead of
      ``(type_, tokens)``:

      .. code-block:: python

         @Parameter(converter="from_env")
         class Config:
             @Parameter(n_tokens=1, accepts_keys=False)
             @classmethod
             def from_env(cls, tokens):
                 env = tokens[0].value
                 configs = {"dev": ("localhost", 8080), "prod": ("api.example.com", 443)}
                 return cls(*configs[env])


   .. attribute:: validator
      :type: Union[None, Callable, str, Iterable[Union[Callable, str]]]
      :value: None

      A function (or list of functions) that validates data returned by the :attr:`converter`.

      .. code-block:: python

          def validator(type_, value: Any) -> None:
              pass  # Raise a TypeError, ValueError, or AssertionError here if data is invalid.

      **Classmethod Support:** Validators can be classmethods. Use string references for class decoration
      or direct references in annotations.

      .. code-block:: python

         @Parameter(name="*", validator="validate")
         @dataclass
         class TextStyle:
             color: str
             bold: bool = False
             italic: bool = False

             @classmethod
             def validate(cls, value):
                 if value.bold and value.italic:
                     raise ValueError("Cannot use both --bold and --italic together.")

   .. attribute:: completer
      :type: Optional[Callable]
      :value: None

      A callback invoked at shell-completion time to produce dynamic candidate values
      for this parameter. Use it when the valid values cannot be baked into a static
      completion script (e.g. usernames from a database, or resources fetched from a
      remote service).

      The callback is always invoked as ``completer(context)``, where ``context`` is a
      :class:`~cyclopts.completion.CompletionContext`. It may return a single ``str``,
      an iterable of ``str`` values and/or ``(value, description)`` tuples, or a
      ``{value: description}`` mapping. Return the
      full candidate set; the shell prefix-matches candidates against the word being
      completed, so there is no need to filter by prefix in the callback (and substring
      or fuzzy matching is not possible). Use ``ctx.incomplete`` to narrow expensive
      lookups rather than to filter the result.

      .. code-block:: python

          def complete_user(ctx) -> list[str]:
              return fetch_users()


          @app.command
          def grant(user: Annotated[str, Parameter(completer=complete_user)]): ...

      The context also lets a completer base its candidates on the *other* arguments
      already typed on the command line. It exposes:

      * ``ctx.incomplete`` - the partial word being completed.
      * ``ctx[name]`` - an argument looked up by option name (``"--region"`` or
        ``"region"``) or field name, returning an
        :class:`~cyclopts.completion.ArgumentValue` with ``.raw`` (the typed string, or
        :obj:`None`), ``.value`` (best-effort coerced value, :obj:`~cyclopts.UNSET` if
        unavailable), and ``.provided`` (whether it was supplied).
        ``ctx.get(name, default)`` returns ``default`` for an unknown name instead of
        raising.
      * ``ctx.argument`` / ``ctx.parameter`` - the argument (and its
        :class:`Parameter`) currently being completed.

      .. code-block:: python

          def complete_cluster(ctx) -> list[str]:
              return clusters_in(ctx["--region"].value)  # depends on --region


          @app.command
          def deploy(
              *,
              region: str = "us-west",
              cluster: Annotated[str, Parameter(completer=complete_cluster)] = "",
          ): ...

      From a generated shell script, completing a completer-backed value launches
      your Python program in a fresh process to run the completer, paying interpreter startup
      plus every module-load import before the callback runs (other completions stay
      in-shell; :meth:`App.interactive_shell` runs completers in-process). Keep the callback and your
      top-level imports fast, importing heavy dependencies lazily, and see
      :ref:`Lazy Loading` for commands with heavy dependencies.

   .. attribute:: group
      :type: Union[None, str, Group, Iterable[Union[str, Group]]]
      :value: None

      The group(s) that this parameter belongs to.
      This can be used to better organize the help-page, and/or to add additional conversion/validation logic (such as ensuring mutually-exclusive arguments).

      If :obj:`None`, defaults to one of the following groups:

      1. Parenting :attr:`.App.group_arguments` if the parameter is ``POSITIONAL_ONLY``.
         By default, this is ``Group("Arguments")``.

      2. Parenting :attr:`.App.group_parameters` otherwise.
         By default, this is ``Group("Parameters")``.

      See :ref:`Groups` for examples.

   .. attribute:: negative
      :type: Union[None, str, Iterable[str]]
      :value: None

      Name(s) for empty iterables or false boolean flags.

      * For booleans, defaults to ``no-{name}`` (see :attr:`negative_bool`).

      * For iterables, defaults to ``empty-{name}`` (see :attr:`negative_iterable`).

      Set to an empty list or string to disable the creation of negative flags.

      Example usage:

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.default
         def main(*, verbose: Annotated[bool, Parameter(negative="--quiet")] = False):
            print(f"{verbose=}")

         app()

      .. code-block:: console

         $ my-script --help
         Usage: main COMMAND [ARGS] [OPTIONS]

         ╭─ Commands ─────────────────────────────────────────────────────╮
         │ --help -h  Display this message and exit.                      │
         │ --version  Display application version.                        │
         ╰────────────────────────────────────────────────────────────────╯
         ╭─ Parameters ───────────────────────────────────────────────────╮
         │ --verbose --quiet  [default: False]                            │
         ╰────────────────────────────────────────────────────────────────╯

   .. attribute:: negative_alias
      :type: Union[None, str, Iterable[str]]
      :value: None

      *Additional* name(s) for the negative form of the flag, appended to the
      generated (or :attr:`negative`-supplied) negative names. The
      :attr:`negative`/:attr:`negative_alias` pair mirrors :attr:`name`/:attr:`alias`:
      ``negative`` replaces, ``negative_alias`` appends.

      The primary use-case is a short flag that *disables* a default-on boolean:

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.default
         def main(*, description: Annotated[bool, Parameter(negative_alias="-d")] = True):
            print(f"{description=}")

         app()

      .. code-block:: console

         $ my-script -d
         description=False

         $ my-script --no-description
         description=False

   .. attribute:: negative_bool
      :type: Optional[str]
      :value: None

      Prefix for negative boolean flags. Defaults to ``"no-"``.

      Also applies to the keys of ``**kwargs: bool`` and ``dict[str, bool]`` parameters (e.g. ``--no-key`` and ``--mapping.no-key``).
      :attr:`negative_alias` does not apply to these keys, and setting :attr:`negative` disables their prefix.

   .. attribute:: negative_iterable
      :type: Optional[str]
      :value: None

      Prefix for empty iterables (like lists and sets) flags. Defaults to ``"empty-"``.

   .. attribute:: negative_none
      :type: Optional[str]
      :value: None

      Prefix for setting optional parameters to :obj:`None`.
      Not enabled by default (no prefixes set).

      Example:

      .. code-block:: python

         from pathlib import Path
         from typing import Annotated

         from cyclopts import App, Parameter

         app = App(
            default_parameter=Parameter(negative_none="none-")
         )

         @app.default
         def default(path: Path | None = Path("data.bin")):
             print(f"{path=}")

         app()

      .. code-block:: console

         $ my-script
         path=PosixPath('data.bin')

         $ my-script --path=cat.jpeg
         path=PosixPath('cat.jpeg')

         $ my-script --none-path
         path=None

   .. attribute:: allow_leading_hyphen
      :type: bool
      :value: False

      Allow parsing non-numeric values that begin with a hyphen ``-``.
      This is disabled (:obj:`False`) by default, allowing for more helpful error messages for unknown CLI options.

   .. attribute:: requires_equals
      :type: bool
      :value: False

      Require long options to use ``=`` to separate the option name from its value (e.g., ``--option=value``).
      When enabled, the space-separated form ``--option value`` is rejected with a :class:`RequiresEqualsError`.

      * Only applies to long-form options (those starting with ``--``).
      * Short options (e.g., ``-o value``) are **not** affected.
      * Boolean flags (e.g., ``--verbose``) work regardless of this setting.
      * Can be set app-wide via :attr:`.App.default_parameter`.
      * Cannot be combined with :attr:`consume_multiple` (raises :class:`ValueError`).
        To provide multiple values for a list parameter, repeat the option
        (e.g., ``--urls=a --urls=b``). To pass an empty iterable, use the
        negative flag (e.g., ``--empty-urls``).

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.default
         def main(*, name: Annotated[str, Parameter(requires_equals=True)]):
             print(f"Hello {name}")

         app()

      .. code-block:: console

         $ my-script --name=alice
         Hello alice

         $ my-script --name alice
         ╭─ Error ───────────────────────────────────────────────────────╮
         │ Parameter --name requires a value assigned with `=`. Use      │
         │ --name=VALUE.                                                 │
         ╰───────────────────────────────────────────────────────────────╯

   .. attribute:: parse
      :type: Union[None, bool, str, re.Pattern]
      :value: None

      Attempt to use this parameter while parsing.
      Annotated parameter **must** be keyword-only or have a default value.
      This is intended to be used with :ref:`meta apps <Meta App>` for injecting values.

      * :obj:`True` - Parse this parameter from CLI tokens.
      * :obj:`False` - Do not parse; parameter will appear in the ``ignored`` dict from :meth:`.App.parse_args`.
      * :obj:`None` - Default behavior (parse).
      * :obj:`str` - A regex pattern; parse **if the pattern matches the parameter name**, otherwise skip. String patterns are automatically compiled to :class:`re.Pattern` for performance.
      * :class:`re.Pattern` - A pre-compiled regex pattern; same behavior as string patterns.

      Regex patterns are primarily intended for use with :attr:`.App.default_parameter` to define app-wide skip patterns. For example, if we wanted to skip all fields that begin with an underscore ``_``:

      .. code-block:: python

         import re
         from cyclopts import App, Parameter

         # Skip parsing underscore-prefixed KEYWORD_ONLY parameters (i.e. private parameters)
         # Both string and pre-compiled patterns are supported:
         app = App(default_parameter=Parameter(parse="^(?!_)"))
         # or: app = App(default_parameter=Parameter(parse=re.compile("^(?!_)")))

         @app.default
         def main(visible: str, *, _injected: str = "default"):
             # _injected is NOT parsed from CLI; uses default value
             pass

   .. attribute:: required
      :type: Optional[bool]
      :value: None

      Indicates that the parameter must be supplied.
      Defaults to inferring from the function signature; i.e. :obj:`False` if the parameter has a default, :obj:`True` otherwise.

   .. attribute:: show
      :type: Optional[bool]
      :value: None

      Show this parameter on the help screen.
      Defaults to whether the parameter is :attr:`parsed <.Parameter.parse>` (usually :obj:`True`).

   .. attribute:: show_default
      :type: Union[None, bool, str, Callable[[Any], Any]]
      :value: None

      If a variable has a default, display the default on the help page.
      Defaults to :obj:`None`, similar to :obj:`True`, but will **not** display the default if it is :obj:`None`.

      If set to a string, that string is displayed verbatim as the default value, regardless of the actual default.
      This is useful when the real default cannot be known at help-time (e.g. a value resolved at runtime):

      .. code-block:: python

         input_file: Annotated[Path | None, Parameter(show_default="automatic")] = None

      Results in ``[default: automatic]`` on the help page.

      If set to a function with signature:

      .. code-block:: python

         def formatter(value: Any) -> Any:
             ...

      Then the function will be called with the default value, and the returned value will be used as the displayed default value.

      Example formatting function:

      .. code-block:: python

         def hex_formatter(value: int) -> str:
            """Will result in something like "[default: 0xFF]" instead of "[default: 255]"."""
            return f"0x{value:X}"

   .. attribute:: show_choices
      :type: Optional[bool]
      :value: True

      If a variable has a set of choices, display the choices on the help page.

   .. attribute:: choices
      :type: Union[None, str, Iterable[str], type]
      :value: None

      Explicit choices, decoupled from the type hint.

      By default the displayed/completed choices are derived from the parameter's
      type hint (``Literal``, ``Enum``, and unions thereof). Setting ``choices``
      overrides that derivation: the values are used verbatim for the help page
      and shell completion, and any CLI/env/config token that is not one of them
      is rejected with the standard "Choose from" error **before** any
      :attr:`converter` runs.

      ``choices`` accepts either an iterable of strings, or a type hint to derive
      them from (``Literal``, ``Enum``, unions thereof, and aliases) -- e.g.
      ``choices=Literal["a", "b", "c"]`` is equivalent to ``choices=("a", "b", "c")``.
      ``choices=SomeEnum`` uses the :attr:`name_transform`-ed member names.

      Matching is case-sensitive; a config value is compared via its ``str()``, so a
      non-string config value works when its string form is a listed choice (TOML
      ``n = 3`` matches ``"3"``), but a boolean ``mode = true`` stringifies to ``"True"``
      and will not match a lowercase ``"true"``. When an ``Enum`` is involved (in
      ``choices`` or in the type hint) matching instead follows the ``Enum`` converter:
      :attr:`name_transform` is applied to both sides (case-insensitive,
      hyphen/underscore-tolerant) and the token is rewritten to the listed spelling
      before the :attr:`converter` sees it.

      This is primarily useful when a parameter is annotated with its runtime
      type (e.g. a class) but should present a small set of user-facing keys.
      Pair it with a :attr:`converter` that maps those keys to the runtime type,
      and source ``choices`` from the same object so the two cannot drift:

      .. code-block:: python

          from dataclasses import dataclass
          from typing import Annotated

          from cyclopts import App, Parameter

          app = App()


          @dataclass
          class Color:
              rgb: str


          colors = {"red": Color("#f00"), "green": Color("#0f0"), "blue": Color("#00f")}


          def to_color(type_, tokens):
              return colors[tokens[0].value]


          @app.default
          def main(
              color: Annotated[
                  Color,
                  Parameter(accepts_keys=False, converter=to_color, choices=colors),
              ] = colors["red"],
          ):
              print(color)


          app()

      .. code-block:: console

          $ my-script --color green
          Color(rgb='#0f0')

      ``choices`` also works standalone (without a :attr:`converter`) to constrain
      a plain ``str`` parameter to a fixed set without introducing a ``Literal``.

   .. attribute:: help
      :type: Optional[str]
      :value: None

      Help string to be displayed on the help page.
      If not specified, defaults to the parameter's description in the function's docstring, which is the recommended way to document parameters.
      Reserve ``help`` for cases where a docstring is unavailable, such as a field of a third-party class.

      .. code-block:: python

         @app.default
         def main(count: int = 1):
             """Do the thing.

             Parameters
             ----------
             count: int
                 Number of iterations.
             """

   .. attribute:: metavar
      :type: Optional[str]
      :value: None

      Placeholder text representing this parameter's **value**, e.g. the ``DIR`` in ``--output DIR``.
      Purely cosmetic; it has no effect on parsing.

      If not specified, defaults to the parameter's **type** in uppercase (:class:`~pathlib.Path` becomes ``PATH``, :class:`str` becomes ``STR``).
      ``Literal`` and ``Enum`` types default to ``CHOICE``.
      Boolean flags, :attr:`count` parameters, and ``dict`` parameters (populated via ``--name.KEY VALUE``) have no metavar, since they consume no value.
      Setting an empty string suppresses it.

      This is *not* how a positional parameter is displayed — that identifier comes from :attr:`name`. ``metavar`` never changes it.

      .. code-block:: python

         from typing import Annotated
         from pathlib import Path
         from cyclopts import App, Parameter

         app = App()


         @app.default
         def main(
             source: Path,
             /,
             *,
             output: Annotated[Path, Parameter(metavar="DIR")],
         ):
             pass


         app()

      .. code-block:: console

         $ my-script --help
         Usage: my-script --output DIR SOURCE

         ╭─ Arguments ────────────────────────────────────────────────────╮
         │ *  SOURCE  [required]                                          │
         ╰────────────────────────────────────────────────────────────────╯
         ╭─ Parameters ───────────────────────────────────────────────────╮
         │ *  --output DIR  [required]                                    │
         ╰────────────────────────────────────────────────────────────────╯

      The positional ``source`` is identified by its name (``SOURCE``); the keyword-only ``--output`` shows its metavar (``DIR``) in both the usage line and its parameter row.
      The builtin formatters append the metavar to keyword-only parameters; positional-capable rows show their name-derived identifier instead. It is also available to custom formatters as :attr:`HelpEntry.metavar <cyclopts.help.HelpEntry.metavar>`. Disable metavars (rows and usage line) with :attr:`DefaultFormatter.show_metavar <cyclopts.help.DefaultFormatter.show_metavar>` set to ``False``.

   .. attribute:: show_env_var
      :type: Optional[bool]
      :value: True

      If a variable has :attr:`env_var` set, display the variable name on the help page.

   .. attribute:: env_var
      :type: Union[None, str, Iterable[str]]
      :value: None

      Fallback to environment variable(s) if CLI value not provided.
      If multiple environment variables are given, the left-most environment variable **with a set value** will be used.
      If no environment variable is set, Cyclopts will fallback to the function-signature default.

   .. attribute:: env_var_split
      :type: Callable
      :value: cyclopts.env_var_split

      Function that splits up the read-in :attr:`~cyclopts.Parameter.env_var` value.
      The function must have signature:

      .. code-block:: python

         def env_var_split(type_: type, val: str) -> list[str]:
             ...

      where ``type_`` is the associated parameter type-hint, and ``val`` is the environment value.

   .. attribute:: name_transform
      :type: Optional[Callable[[str], str]]
      :value: None

      A function that converts python parameter names to their CLI command counterparts.

      The function must have signature:

      .. code-block:: python

         def name_transform(s: str) -> str:
             ...

      If :obj:`None` (default value), uses :func:`cyclopts.default_name_transform`.

   .. attribute:: accepts_keys
      :type: Optional[bool]
      :value: None

      If :obj:`False`, treat the user-defined class annotation similar to a tuple.
      Individual class sub-parameters will not be addressable by CLI keywords.
      The class will consume enough tokens to populate all required positional parameters.

      Default behavior (``accepts_keys=True``):

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         class Image:
            def __init__(self, path, label):
               self.path = path
               self.label = label

            def __repr__(self):
               return f"Image(path={self.path!r}, label={self.label!r})"

         @app.default
         def main(image: Image):
            print(f"{image=}")

         app()

      .. code-block:: console

         $ my-program --help
         Usage: main COMMAND [ARGS] [OPTIONS]

         ╭─ Commands ──────────────────────────────────────────────────────────╮
         │ --help -h  Display this message and exit.                           │
         │ --version  Display application version.                             │
         ╰─────────────────────────────────────────────────────────────────────╯
         ╭─ Parameters ────────────────────────────────────────────────────────╮
         │ *  IMAGE.PATH --image.path    [required]                            │
         │ *  IMAGE.LABEL --image.label  [required]                            │
         ╰─────────────────────────────────────────────────────────────────────╯

         $ my-program foo.jpg nature
         image=Image(path='foo.jpg', label='nature')

         $ my-program --image.path foo.jpg --image.label nature
         image=Image(path='foo.jpg', label='nature')

      Behavior when ``accepts_keys=False``:

      .. code-block:: python

         # Modify the default command function's signature.
         @app.default
         def main(image: Annotated[Image, Parameter(accepts_keys=False)]):
            print(f"{image=}")

      .. code-block:: console

         $ my-program --help
         Usage: main COMMAND [ARGS] [OPTIONS]

         ╭─ Commands ──────────────────────────────────────────────────────────╮
         │ --help -h  Display this message and exit.                           │
         │ --version  Display application version.                             │
         ╰─────────────────────────────────────────────────────────────────────╯
         ╭─ Parameters ────────────────────────────────────────────────────────╮
         │ *  IMAGE --image  [required]                                        │
         ╰─────────────────────────────────────────────────────────────────────╯

         $ my-program foo.jpg nature
         image=Image(path='foo.jpg', label='nature')

         $ my-program --image foo.jpg nature
         image=Image(path='foo.jpg', label='nature')

      The ``accepts_keys=False`` option is commonly used with :attr:`~.Parameter.converter` and
      :attr:`~.Parameter.n_tokens`.

   .. attribute:: consume_multiple
      :type: None | bool | int | Sequence[int]
      :value: None

      Controls how many CLI tokens a list/iterable parameter consumes when specified **by keyword**.
      If the parameter is specified **positionally**, :attr:`.Parameter.consume_multiple` is ignored.

      The following value types are supported:

      * :obj:`False` (default) — only a single *element* worth of CLI tokens will be consumed per keyword occurrence.
      * :obj:`True` — all remaining CLI tokens will be consumed until the stream is exhausted or an option-like token is reached. Providing the keyword with no values creates an empty container.
      * :class:`int` — like :obj:`True`, but the integer specifies the **minimum** number of *elements* required. For example, ``consume_multiple=1`` requires at least one value (preventing empty lists), and ``consume_multiple=0`` is equivalent to :obj:`True`.
      * :class:`~collections.abc.Sequence`\[:class:`int`\] — a ``(min, max)`` pair (e.g. a tuple or list of two ints). All remaining CLI tokens are consumed greedily, and a :class:`ConsumeMultipleError` is raised if the number of elements is outside the ``(min, max)`` bounds.

      **Example: consume_multiple=True**

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.command
         def name_ext(
             name: str,
             ext: Annotated[list[str], Parameter(consume_multiple=True)],
         ):
             for extension in ext:
                 print(f"{name}.{extension}")

         app()

      .. code-block:: console

         $ my-program --name "my_file" --ext "txt" "pdf"  # stream is exhausted
         my_file.txt
         my_file.pdf

         $ my-program --ext "txt" "pdf" --name "my_file"  # a keyword is reached
         my_file.txt
         my_file.pdf

      When ``consume_multiple=True``, providing the keyword flag without any values will create an empty container, equivalent to using the :attr:`negative_iterable` prefix (e.g., ``--empty-ext``):

      .. code-block:: console

         $ my-program --name "my_file" --ext
         # No output - ext is an empty list []

         $ my-program --name "my_file" --empty-ext
         # No output - ext is an empty list []

      **Example: consume_multiple=1 (require at least one value)**

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.default
         def main(
             urls: Annotated[list[str] | None, Parameter(consume_multiple=1)] = None,
         ):
             print(urls)

         app()

      .. code-block:: console

         $ my-program --urls http://a.com http://b.com
         ['http://a.com', 'http://b.com']

         $ my-program --urls
         ╭─ Error ────────────────────────────────────────────╮
         │ Parameter --urls requires an argument.              │
         ╰────────────────────────────────────────────────────╯

      **Example: consume_multiple=(1, 3) (min/max bounds)**

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.default
         def main(
             files: Annotated[list[str], Parameter(consume_multiple=(1, 3))],
         ):
             print(f"Files: {files}")

         app()

      .. code-block:: console

         $ my-program --files a.txt b.txt
         Files: ['a.txt', 'b.txt']

         $ my-program --files a.txt b.txt c.txt d.txt
         ╭─ Error ─────────────────────────────────────────╮
         │ Parameter --files accepts at most 3 elements.   │
         │ Got 4.                                          │
         ╰─────────────────────────────────────────────────╯

      In this example, ``--files`` raises a :class:`ConsumeMultipleError` if fewer than 1 or more than 3 values are provided.

      **Example: consume_multiple=False (default)**

      .. code-block:: python

         from cyclopts import App
         from pathlib import Path

         app = App()

         @app.default
         def name_ext(name: str, ext: list[str]): # same as `ext: Annotated[list[str], Parameter(consume_multiple=False)]``
             for extension in ext:
                 print(f"{name}.{extension}")

         app()

      .. code-block:: console

         $ my-program --name "my_file" --ext "txt" "pdf"
         ╭─ Error ────────────────────────────────────────────╮
         │ Unused Tokens: ['pdf'].                            │
         ╰────────────────────────────────────────────────────╯

   .. attribute:: json_dict
      :type: Optional[bool]
      :value: None

      Allow for the parsing of json-dict-strings as data.
      If :obj:`None` (default behavior), acts like :obj:`True`, **unless** the annotated type is union'd with :obj:`str`.
      When :obj:`True`, data will be parsed as json if the following conditions are met:

      1. The parameter is specified as a keyword option; e.g. ``--movie``.

      2. The referenced parameter is dataclass-like, a ``dict`` (e.g. ``dict[str, int]``), or a list of either (e.g. ``list[dict[str, int]]``).

      3. The first character of the token is a ``{``.

   .. attribute:: json_list
      :type: Optional[bool]
      :value: None

      Allow for the parsing of json-list-strings as data.
      If :obj:`None` (default behavior), acts like :obj:`True`, **unless** the annotated type has each element type :obj:`str`.
      For other elements that contain text (e.g. :class:`~pathlib.Path` or :class:`re.Pattern`), a token that is not a valid JSON list is used as is (e.g. a file named ``[id].tsx``).
      When :obj:`True`, data will be parsed as json if the following conditions are met:

      1. The referenced parameter is iterable (not including :obj:`str`).

      2. The first character of the token is a ``[``.

   .. attribute:: count
      :type: bool
      :value: False

      If :obj:`True`, count the number of times the flag appears instead of parsing a value.
      Each occurrence increments the count by 1 (e.g., ``-vvv`` results in ``3``).

      Requirements and behavior:

      * The parameter **must** have an :obj:`int` type hint (or ``Optional[int]``).
      * Short flags can be concatenated: ``-vvv`` is equivalent to ``-v -v -v``.
      * Long flags can be repeated: ``--verbose --verbose`` results in ``2``.
      * An attached value sets the count directly: ``--verbose=3`` results in ``3``.
        Values from a config source or environment variable are read the same way.
        Values must be non-negative integers.
      * If the flag is absent (and no config/env value is set), the function's default is used.
      * Negative flag variants (e.g., ``--no-verbose``) are **not** generated.

      Common use case: verbosity levels.

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.default
         def main(verbose: Annotated[int, Parameter(name="-v", count=True)] = 0):
            print(f"Verbosity level: {verbose}")

         app()

      .. code-block:: console

         $ my-script -vvv
         Verbosity level: 3

      See :ref:`Coercion Rules` for more details.

   .. attribute:: allow_repeating
      :type: Optional[bool]
      :value: None

      Controls whether a keyword option can be specified multiple times on the CLI (e.g., ``--foo a --foo b``).

      * :obj:`None` (default): iterable types accumulate values, scalar types raise :exc:`RepeatArgumentError`.
      * :obj:`False`: always raise :exc:`RepeatArgumentError` on repeated options. Useful with :attr:`consume_multiple` to allow
        ``--foo a b c`` but disallow ``--foo a --foo b``.
      * :obj:`True`: always allow repeated options. Iterable types accumulate as usual. Scalar types
        use "last wins" semantics (the last value specified is used).

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         app = App()

         @app.default
         def main(
             values: Annotated[list[str], Parameter(consume_multiple=True, allow_repeating=False)],
         ):
             print(values)

         app()

      .. code-block:: console

         $ my-script --values a b c
         ['a', 'b', 'c']

         $ my-script --values a --values b
         ╭─ Error ──────────────────────────────────────────────────╮
         │ Parameter --values specified multiple times.             │
         ╰─────────────────────────────────────────────────────────╯

   .. attribute:: allow_config
      :type: Optional[bool]
      :value: True

      Allow this parameter to be set from :attr:`.App.config` sources.
      Set to :obj:`False` for parameters that only make sense on the CLI; a matching config key then raises a :exc:`.CycloptsError` (or is ignored if the config has ``allow_unknown=True``).

      Fields of a dataclass-like parameter inherit this setting.
      Fields of dataclasses within a collection (e.g. ``list[MyDataclass]``) are not checked individually; set it on the collection instead.

      .. code-block:: python

         from cyclopts import App, Parameter
         from cyclopts.config import Dict
         from typing import Annotated

         app = App(config=Dict({"tag": "v1.0.0"}))

         @app.default
         def main(*, tag: Annotated[str | None, Parameter(allow_config=False)] = None):
             print(tag)

         app()

      .. code-block:: console

         $ my-script
         ╭─ Error ──────────────────────────────────────────────────────────────╮
         │ Parameter --tag cannot be set from a config; got key [tag] from      │
         │ "dict".                                                              │
         ╰──────────────────────────────────────────────────────────────────────╯

      See :ref:`CLI-Only Parameters` for more details.

   .. attribute:: n_tokens
      :type: Optional[int]
      :value: None

      Explicitly override the number of CLI tokens this parameter consumes.

      By default, Cyclopts infers the token count from the parameter's type hint
      (e.g., :obj:`int` consumes 1 token, ``tuple[int, int]`` consumes 2, :obj:`list` consumes all remaining).
      This attribute allows you to override that inference, which is particularly useful when:

      * Using custom converters that need a different token count than the type suggests.
      * Loading complex types from a single token (e.g., loading from a file path).
      * Implementing selection/lookup patterns where one token identifies an object.

      Values:

      * ``None`` (default): Infer token count from the type hint.
      * non-negative integer: Consume exactly that many tokens.
      * ``-1``: Consume all remaining tokens (similar to iterables).

      For ``*args`` parameters, ``n_tokens`` specifies tokens **per element**.
      For example, ``n_tokens=2`` with 6 tokens creates 3 elements.

      .. code-block:: python

         from cyclopts import App, Parameter
         from typing import Annotated

         class Config:
             def __init__(self, host: str, port: int):
                 self.host = host
                 self.port = port

         def load_config(type_, tokens):
             # Load config from a file path (single token)
             filepath = tokens[0].value
             # ... load from file ...
             return Config("example.com", 8080)

         app = App()

         @app.default
         def main(
             config: Annotated[
                 Config,
                 Parameter(n_tokens=1, converter=load_config, accepts_keys=False)
             ]
         ):
             print(f"Connecting to {config.host}:{config.port}")

         app()

      .. code-block:: console

         $ my-script --config prod.conf
         Connecting to example.com:8080

   .. automethod:: combine

   .. automethod:: default

.. autoclass:: cyclopts.Group
   :members: create_ordered

   A group of parameters and/or commands in a CLI application.

   .. attribute:: name
      :type: str
      :value: ""

      Group name used for the help-page and for group-referenced-by-string.
      This is a title, so the first character should be capitalized.
      If a name is not specified, it will not be shown on the help-page.

   .. attribute:: help
      :type: str
      :value: ""

      Additional documentation shown on the help-page.
      This will be displayed inside the group's panel, above the parameters/commands.

   .. attribute:: show
      :type: Optional[bool]
      :value: None

      Show this group on the help-page.
      Defaults to :obj:`None`, which will only show the group if a ``name`` is provided.

   .. attribute:: help_formatter
      :type: Union[None, Literal["default", "plain"], HelpFormatter]
      :value: None

      Help formatter to use for rendering this group's help panel.

      * If :obj:`None` (default), inherits from the :class:`.App`'s :attr:`~.App.help_formatter`.

      * If ``"default"``, uses :class:`~cyclopts.help.DefaultFormatter`.

      * If ``"plain"``, uses :class:`~cyclopts.help.PlainFormatter` for no-frills plain text output.

      * If a callable (see :class:`~cyclopts.help.protocols.HelpFormatter` protocol), uses the provided formatter.

      This allows per-group customization of help appearance:

      .. code-block:: python

         from cyclopts import App, Group, Parameter
         from cyclopts.help import DefaultFormatter, PanelSpec
         from typing import Annotated

         app = App()

         # Using string literal
         simple_group = Group(
             "Simple Options",
             help_formatter="plain"
         )

         # Using custom formatter instance
         custom_group = Group(
             "Custom Options",
             help_formatter=DefaultFormatter(
                 panel_spec=PanelSpec(border_style="red")
             )
         )

         @app.default
         def main(
             opt1: Annotated[str, Parameter(group=simple_group)],
             opt2: Annotated[str, Parameter(group=custom_group)]
         ):
             pass

      See :ref:`Help Customization` for detailed examples.

   .. attribute:: theme
      :type: Union[dict[str, str], rich.theme.Theme, None]
      :value: None

      Per-group theme overriding ``cyclopts.*`` styles for this group's help panel.

      Accepts a ``{style_name: definition}`` mapping or a :class:`~rich.theme.Theme`, keyed by the
      same ``cyclopts.*`` names as the app-wide help styles (e.g. ``{"cyclopts.border": "red"}``).
      These layer on top of the app's styles for just this group's panel; keys the theme doesn't
      define fall through to the app's styles. See :ref:`Help Customization` for detailed examples.

   .. attribute:: sort_key
      :type: Any
      :value: None

      Modifies group-panel display order on the help-page.

      1. If :attr:`sort_key` is a generator, it will be consumed immediately with :func:`next` to get the actual value.

      2. If :attr:`sort_key`, or any of it's contents, are ``Callable``, then invoke it ``sort_key(group)`` and apply the rules below.

      3. The :class:`.App` default groups (:attr:`.App.group_command`, :attr:`.App.group_arguments`, :attr:`.App.group_parameters`) will be displayed first.
         If you want to further customize the ordering of these default groups, you can define custom values and they will be treated like any other group:

         .. code-block:: python

            from cyclopts import App, Group

            app = App(
                group_parameters=Group("Parameters", sort_key=1),
                group_arguments=Group("Arguments", sort_key=2),
                group_commands=Group("Commands", sort_key=3),
            )


            @app.default
            def main(foo, /, bar):
                pass


            if __name__ == "__main__":
                app()

        .. code-block:: console

            $ python main.py --help
            Usage: main [ARGS] [OPTIONS]

            ╭─ Parameters ──────────────────────────────────────────────────────────╮
            │ *  BAR --bar  [required]                                              │
            ╰───────────────────────────────────────────────────────────────────────╯
            ╭─ Arguments ───────────────────────────────────────────────────────────╮
            │ *  FOO  [required]                                                    │
            ╰───────────────────────────────────────────────────────────────────────╯
            ╭─ Commands ────────────────────────────────────────────────────────────╮
            │ --help -h  Display this message and exit.                             │
            │ --version  Display application version.                               │
            ╰───────────────────────────────────────────────────────────────────────╯

      4. For all groups with ``sort_key!=None``, sort them by ``(sort_key, group.name)``.
         That is, sort them by their ``sort_key``, and then break ties alphabetically.
         It is the user's responsibility that ``sort_key`` are comparable.

      5. For all groups with ``sort_key==None`` (default value), sort them alphabetically after (4), :attr:`.App.group_commands`, :attr:`.App.group_arguments`, and :attr:`.App.group_parameters`.

      Example usage:

      .. code-block:: python

         from cyclopts import App, Group

         app = App()

         @app.command(group=Group("4", sort_key=5))
         def cmd1():
             pass


         @app.command(group=Group("3", sort_key=lambda x: 10))
         def cmd2():
             pass


         @app.command(group=Group("2", sort_key=lambda x: None))
         def cmd3():
             pass


         @app.command(group=Group("1"))
         def cmd4():
             pass

         app()

      Resulting help-page:

      .. code-block:: text

        Usage: app COMMAND

        ╭─ 4 ────────────────────────────────────────────────────────────────╮
        │ cmd1                                                               │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ 3 ────────────────────────────────────────────────────────────────╮
        │ cmd2                                                               │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ 1 ────────────────────────────────────────────────────────────────╮
        │ cmd4                                                               │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ 2 ────────────────────────────────────────────────────────────────╮
        │ cmd3                                                               │
        ╰────────────────────────────────────────────────────────────────────╯
        ╭─ Commands ─────────────────────────────────────────────────────────╮
        │ --help,-h  Display this message and exit.                          │
        │ --version  Display application version.                            │
        ╰────────────────────────────────────────────────────────────────────╯

   .. attribute:: default_parameter
      :type: Optional[Parameter]
      :value: None

      Default :class:`.Parameter` in the parameter-resolution-stack that goes between :attr:`.App.default_parameter` and the function signature's :obj:`Annotated` :class:`.Parameter`.
      The provided :class:`.Parameter` is not allowed to have a :attr:`~.Parameter.group` value.

   .. attribute:: validator
      :type: Optional[Callable]
      :value: None

      A function (or list of functions) that validates an :class:`.ArgumentCollection`.

      Example usage:

      .. code-block:: python

         def validator(argument_collection: ArgumentCollection):
             "Raise an exception if something is invalid."

      The :class:`.ArgumentCollection` will contain all arguments that belong to that group.
      The validator(s) will **always be invoked**, regardless if any argument within the collection has token(s).

      Validators are **not** invoked for command groups.

.. autoclass:: cyclopts.Token

   .. attribute:: keyword
      :type: Optional[str]
      :value: None

      **Unadulterated** user-supplied keyword like ``--foo`` or ``--foo.bar.baz``; ``None`` when token was pared positionally.
      Could also be something like ``tool.project.foo`` if from non-cli sources.

   .. attribute:: value
      :type: str
      :value: ""

      The parsed token value (unadulterated).

   .. attribute:: source
      :type: str
      :value: ""

      Where the token came from; used for error message purposes.
      Cyclopts uses the string ``cli`` for cli-parsed tokens.

   .. attribute:: index
      :type: int
      :value: 0

      The relative positional index in which the value was provided.

   .. attribute:: keys
      :type: tuple[str, ...]
      :value: ()

      The additional parsed **python** variable keys from :attr:`keyword`.

      Only used for Arguments that take arbitrary keys.

   .. attribute:: implicit_value
      :type: Any
      :value: cyclopts.UNSET

      Final value that should be used instead of converting from :attr:`value`.

      Commonly used for boolean flags.

      Ignored if :obj:`~.UNSET`.

.. autoclass:: cyclopts.field_info.FieldInfo

.. autoclass:: cyclopts.Argument
   :members:

.. autoclass:: cyclopts.ArgumentCollection
   :members:

.. autoclass:: cyclopts.UNSET

.. autofunction:: cyclopts.default_name_transform

.. autofunction:: cyclopts.env_var_split

.. autofunction:: cyclopts.edit

.. autofunction:: cyclopts.run

.. autofunction:: cyclopts.resolve_returncode

.. autoclass:: cyclopts.CycloptsPanel

.. _API Completion:

----------
Completion
----------
Types for dynamic shell completion, used with :attr:`.Parameter.completer`.
See the :attr:`.Parameter.completer` documentation for usage.

.. autoclass:: cyclopts.completion.CompletionContext
   :members:

.. autoclass:: cyclopts.completion.ArgumentValue
   :members:

.. _API Validators:

----------
Validators
----------
Cyclopts has several builtin validators for common CLI inputs.

.. autoclass:: cyclopts.validators.LimitedChoice
   :members:

.. autoclass:: cyclopts.validators.MutuallyExclusive
   :members:

.. autodata:: cyclopts.validators.mutually_exclusive

   Instantiated version of :class:`~.validators.MutuallyExclusive`.
   Can be used directly in group validators:

   .. code-block:: python

       import cyclopts
       from cyclopts import Group

       mutually_exclusive_group = Group(validator=cyclopts.validators.mutually_exclusive)

.. autodata:: cyclopts.validators.all_or_none

   Group validator that enforces that either all parameters in the group must be supplied an argument, or none of them.

.. autoclass:: cyclopts.validators.Number
   :members:

.. autoclass:: cyclopts.validators.Path
   :members:

.. autoclass:: cyclopts.validators.Slice
   :members:


.. _Annotated Types:

-----
Types
-----
Cyclopts has builtin pre-defined annotated-types for common conversion and validation configurations.
Most definitions in this section are simply predefined annotations for convenience:

.. code-block:: python

   Annotated[..., Parameter(...)]

Custom classes that provide additional functionality beyond simple annotations will be noted.

Due to Cyclopts's advanced :class:`.Parameter` resolution engine, these annotations can themselves be annotated to further configure behavior. E.g:

.. code-block:: python

   Annotated[PositiveInt, Parameter(...)]

.. _Annotated Path Types:

^^^^
Path
^^^^
:class:`~pathlib.Path` annotated types for checking existence, type, and performing path-resolution.
All of these types will also work on sequence of paths (e.g. ``tuple[Path, Path]`` or ``list[Path]``).

.. class:: cyclopts.types.StdioPath

   .. note::
      This is a custom class, not a simple :obj:`~typing.Annotated` type alias.

      Requires **Python 3.12+** due to :class:`~pathlib.Path` subclassing support.

   A :class:`~pathlib.Path` subclass that treats ``-`` as stdin (for reading) or stdout (for writing).
   This follows `common Unix convention <https://clig.dev/#arguments-and-flags>`_.

   :class:`StdioPath` is pre-configured with ``allow_leading_hyphen=True``, so ``-`` can be passed as an argument without being interpreted as an option.

   .. attribute:: STDIO_STRING
      :type: str
      :value: "-"

      Class attribute defining the string that triggers stdio behavior.
      Override in subclasses to use a different string.

   .. attribute:: is_stdio
      :type: bool

      Returns :obj:`True` if this path represents stdin/stdout (i.e., ``str(self) == STDIO_STRING``).
      Override this property in subclasses for custom matching logic (e.g., matching multiple strings).

   Basic usage:

   .. code-block:: python

      from cyclopts import App
      from cyclopts.types import StdioPath

      app = App()

      @app.default
      def main(input_file: StdioPath):
          data = input_file.read_text()
          print(data.upper())

      app()

   .. code-block:: console

      $ echo "hello" | python my_script.py -
      HELLO

      $ python my_script.py data.txt
      <contents of data.txt uppercased>

   To default to stdin/stdout when no argument is provided:

   .. code-block:: python

      @app.default
      def main(input_file: StdioPath = StdioPath("-")):
          data = input_file.read_text()
          print(data.upper())

   See :ref:`Reading/Writing From File or Stdin/Stdout` for more examples.

   **Subclassing**

   To use a different trigger string or custom matching logic, subclass :class:`StdioPath`:

   .. code-block:: python

      from cyclopts.types import StdioPath

      # Simple: different trigger string
      class StdinPath(StdioPath):
          STDIO_STRING = "STDIN"

      class StdoutPath(StdioPath):
          STDIO_STRING = "STDOUT"

      # Advanced: match multiple strings
      class MultiStdioPath(StdioPath):
          @property
          def is_stdio(self) -> bool:
              return str(self) in ("-", "STDIN", "STDOUT")

.. autodata:: cyclopts.types.ExistingPath

.. autodata:: cyclopts.types.NonExistentPath

.. autodata:: cyclopts.types.ResolvedPath

.. autodata:: cyclopts.types.ResolvedExistingPath

.. autodata:: cyclopts.types.Directory

.. autodata:: cyclopts.types.ExistingDirectory

.. autodata:: cyclopts.types.NonExistentDirectory

.. autodata:: cyclopts.types.ResolvedDirectory

.. autodata:: cyclopts.types.ResolvedExistingDirectory

.. autodata:: cyclopts.types.File

.. autodata:: cyclopts.types.ExistingFile

.. autodata:: cyclopts.types.NonExistentFile

.. autodata:: cyclopts.types.ResolvedFile

.. autodata:: cyclopts.types.ResolvedExistingFile

.. autodata:: cyclopts.types.BinPath

.. autodata:: cyclopts.types.ExistingBinPath

.. autodata:: cyclopts.types.NonExistentBinPath

.. autodata:: cyclopts.types.CsvPath

.. autodata:: cyclopts.types.ExistingCsvPath

.. autodata:: cyclopts.types.NonExistentCsvPath

.. autodata:: cyclopts.types.TxtPath

.. autodata:: cyclopts.types.ExistingTxtPath

.. autodata:: cyclopts.types.NonExistentTxtPath

.. autodata:: cyclopts.types.ImagePath

.. autodata:: cyclopts.types.ExistingImagePath

.. autodata:: cyclopts.types.NonExistentImagePath

.. autodata:: cyclopts.types.Mp4Path

.. autodata:: cyclopts.types.ExistingMp4Path

.. autodata:: cyclopts.types.NonExistentMp4Path

.. autodata:: cyclopts.types.JsonPath

.. autodata:: cyclopts.types.ExistingJsonPath

.. autodata:: cyclopts.types.NonExistentJsonPath

.. autodata:: cyclopts.types.TomlPath

.. autodata:: cyclopts.types.ExistingTomlPath

.. autodata:: cyclopts.types.NonExistentTomlPath

.. autodata:: cyclopts.types.YamlPath

.. autodata:: cyclopts.types.ExistingYamlPath

.. autodata:: cyclopts.types.NonExistentYamlPath

.. _Annotated Number Types:

^^^^^^
Number
^^^^^^
Annotated types for checking common int/float value constraints.
All of these types will also work on sequence of numbers (e.g. ``tuple[int, int]`` or ``list[float]``).

.. autodata:: cyclopts.types.PositiveFloat

.. autodata:: cyclopts.types.NonNegativeFloat

.. autodata:: cyclopts.types.NegativeFloat

.. autodata:: cyclopts.types.NonPositiveFloat

.. autodata:: cyclopts.types.NormFloat

.. autodata:: cyclopts.types.SignedNormFloat

.. autodata:: cyclopts.types.PositiveInt

.. autodata:: cyclopts.types.NonNegativeInt

.. autodata:: cyclopts.types.NegativeInt

.. autodata:: cyclopts.types.NonPositiveInt

.. autodata:: cyclopts.types.PercentInt

.. autodata:: cyclopts.types.UInt8

.. autodata:: cyclopts.types.HexUInt8

.. autodata:: cyclopts.types.Int8

.. autodata:: cyclopts.types.UInt16

.. autodata:: cyclopts.types.HexUInt16

.. autodata:: cyclopts.types.Int16

.. autodata:: cyclopts.types.UInt32

.. autodata:: cyclopts.types.HexUInt32

.. autodata:: cyclopts.types.Int32

.. autodata:: cyclopts.types.UInt64

.. autodata:: cyclopts.types.HexUInt64

.. autodata:: cyclopts.types.Int64

^^^^^
Slice
^^^^^
Annotated types for parsing :class:`slice` objects from the CLI.

.. autodata:: cyclopts.types.NonEmptySlice

^^^^
Json
^^^^
Annotated types for parsing a json-string from the CLI.

.. autodata:: cyclopts.types.Json

.. _API Config:


^^^
Web
^^^
Annotated types for common web-related values.

.. autodata:: cyclopts.types.Email

.. autodata:: cyclopts.types.Port

.. autodata:: cyclopts.types.URL

---------------
Help Formatting
---------------
Cyclopts provides a flexible help formatting system for customizing the help-page's appearance.

.. autoclass:: cyclopts.help.protocols.HelpFormatter
   :members:


.. autoclass:: cyclopts.help.DefaultFormatter
   :members:


.. autoclass:: cyclopts.help.PlainFormatter
   :members:


.. autoclass:: cyclopts.help.protocols.ColumnSpecBuilder
   :members:


.. autoclass:: cyclopts.help.PanelSpec
   :members:


.. autoclass:: cyclopts.help.TableSpec
   :members:


.. autoclass:: cyclopts.help.ColumnSpec
   :members:


.. autoclass:: cyclopts.help.NameRenderer
   :members:


.. autoclass:: cyclopts.help.DescriptionRenderer
   :members:


.. autoclass:: cyclopts.help.AsteriskRenderer
   :members:


.. autoclass:: cyclopts.help.HelpPanel
   :members:


.. autoclass:: cyclopts.help.HelpEntry
   :members:


------
Config
------
Cyclopts has builtin configuration classes to be used with :attr:`App.config <cyclopts.App.config>` for loading user-defined defaults in many common scenarios.
All Cyclopts builtins index into the configuration file with the following rules:

1. Apply ``root_keys`` (if provided) to enter the project's configuration namespace.

2. Apply the command name(s) to enter the current command's configuration namespace.

3. Apply each key/value pair if CLI arguments have **not** been provided for that parameter.

.. autoclass:: cyclopts.config.Toml

   Automatically read configuration from Toml file.

   .. attribute:: path
      :type: str | pathlib.Path

      Path to TOML configuration file.

   .. attribute:: source
      :type: str | None
      :value: None

      Identifier for the configuration source, used in error messages.
      If not provided, defaults to the absolute path of the configuration file.

   .. attribute:: root_keys
      :type: Iterable[str]
      :value: None

      The key or sequence of keys that lead to the root configuration structure for this app.
      For example, if referencing a ``pyproject.toml``, it is common to store all of your projects configuration under:

      .. code-block:: toml

         [tool.myproject]

      So, your Cyclopts :class:`~cyclopts.App` should be configured as:

      .. code-block:: python

         app = cyclopts.App(config=cyclopts.config.Toml("pyproject.toml", root_keys=("tool", "myproject")))

   .. attribute:: must_exist
      :type: bool
      :value: False

      The configuration file MUST exist. Raises :class:`FileNotFoundError` if it does not exist.

   .. attribute:: search_parents
      :type: bool
      :value: False

      If ``path`` doesn't exist, iteratively search parenting directories for a same-named configuration file.
      Raises :class:`FileNotFoundError` if no configuration file is found.

   .. attribute:: allow_unknown
      :type: bool
      :value: False

      Allow for unknown keys. Otherwise, if an unknown key is provided, raises :class:`UnknownOptionError`.
   .. attribute:: use_commands_as_keys
      :type: bool
      :value: True

      Use the sequence of commands as keys into the configuration.

      For example, the following CLI invocation:

      .. code-block:: console

          $ python my-script.py my-command

      Would search into ``["my-command"]`` for values.

.. autoclass:: cyclopts.config.Yaml

   Automatically read configuration from YAML file.

   .. attribute:: path
      :type: str | pathlib.Path

      Path to YAML configuration file.

   .. attribute:: encoding
      :type: str | None
      :value: None

      Text encoding used to read the file. ``None`` uses Python's default
      (locale encoding on Python <3.15, UTF-8 on Python >=3.15 per :pep:`686`).
      Set explicitly (e.g. ``"utf-8"``) for deterministic behavior across
      Python versions.

   .. attribute:: source
      :type: str | None
      :value: None

      Identifier for the configuration source, used in error messages.
      If not provided, defaults to the absolute path of the configuration file.

   .. attribute:: root_keys
      :type: Iterable[str]
      :value: None

      The key or sequence of keys that lead to the root configuration structure for this app.
      For example, if referencing a common ``config.yaml`` that is shared with other applications, it is common to store your projects configuration under a key like ``myproject:``.

      Your Cyclopts :class:`~cyclopts.App` would be configured as:

      .. code-block:: python

         app = cyclopts.App(config=cyclopts.config.Yaml("config.yaml", root_keys="myproject"))

   .. attribute:: must_exist
      :type: bool
      :value: False

      The configuration file MUST exist. Raises :class:`FileNotFoundError` if it does not exist.

   .. attribute:: search_parents
      :type: bool
      :value: False

      If ``path`` doesn't exist, iteratively search parenting directories for a same-named configuration file.
      Raises :class:`FileNotFoundError` if no configuration file is found.

   .. attribute:: allow_unknown
      :type: bool
      :value: False

      Allow for unknown keys. Otherwise, if an unknown key is provided, raises :class:`UnknownOptionError`.
   .. attribute:: use_commands_as_keys
      :type: bool
      :value: True

      Use the sequence of commands as keys into the configuration.

      For example, the following CLI invocation:

      .. code-block:: console

          $ python my-script.py my-command

      Would search into ``["my-command"]`` for values.


.. autoclass:: cyclopts.config.Json

   Automatically read configuration from Json file.

   .. attribute:: path
      :type: str | pathlib.Path

      Path to JSON configuration file.

   .. attribute:: encoding
      :type: str | None
      :value: None

      Text encoding used to read the file. ``None`` uses Python's default
      (locale encoding on Python <3.15, UTF-8 on Python >=3.15 per :pep:`686`).
      Set explicitly (e.g. ``"utf-8"``) for deterministic behavior across
      Python versions.

   .. attribute:: source
      :type: str | None
      :value: None

      Identifier for the configuration source, used in error messages.
      If not provided, defaults to the absolute path of the configuration file.
      Can be customized to provide more descriptive error context.

      Example:

      .. code-block:: python

         app = cyclopts.App(config=cyclopts.config.Json("config.json", source="production-config"))

   .. attribute:: root_keys
      :type: Iterable[str]
      :value: None

      The key or sequence of keys that lead to the root configuration structure for this app.
      For example, if referencing a common ``config.json`` that is shared with other applications, it is common to store your projects configuration under a key like ``"myproject":``.

      Your Cyclopts :class:`~cyclopts.App` would be configured as:

      .. code-block:: python

         app = cyclopts.App(config=cyclopts.config.Json("config.json", root_keys="myproject"))

   .. attribute:: must_exist
      :type: bool
      :value: False

      The configuration file MUST exist. Raises :class:`FileNotFoundError` if it does not exist.

   .. attribute:: search_parents
      :type: bool
      :value: False

      If ``path`` doesn't exist, iteratively search parenting directories for a same-named configuration file.
      Raises :class:`FileNotFoundError` if no configuration file is found.

   .. attribute:: allow_unknown
      :type: bool
      :value: False

      Allow for unknown keys. Otherwise, if an unknown key is provided, raises :class:`UnknownOptionError`.
   .. attribute:: use_commands_as_keys
      :type: bool
      :value: True

      Use the sequence of commands as keys into the configuration.

      For example, the following CLI invocation:

      .. code-block:: console

          $ python my-script.py my-command

      Would search into ``["my-command"]`` for values.


.. autoclass:: cyclopts.config.Dict

   Use an in-memory Python dictionary as configuration source.

   .. attribute:: data
      :type: dict[str, Any]

      The configuration dictionary.

   .. attribute:: source
      :type: str
      :value: "dict"

      Identifier for the configuration source, used in error messages.

   .. attribute:: root_keys
      :type: Iterable[str]
      :value: ()

      The key or sequence of keys that lead to the root configuration structure for this app.

   .. attribute:: allow_unknown
      :type: bool
      :value: False

      Allow for unknown keys. Otherwise, if an unknown key is provided, raises :class:`UnknownOptionError`.

   .. attribute:: use_commands_as_keys
      :type: bool
      :value: True

      Use the sequence of commands as keys into the configuration.


.. autoclass:: cyclopts.config.Env

   Automatically derive environment variable names to read configurations from.

   For example, consider the following app:

   .. code-block:: python

      import cyclopts

      app = cyclopts.App(config=cyclopts.config.Env("MY_SCRIPT_"))

      @app.command
      def my_command(foo, bar):
          print(f"{foo=} {bar=}")

      app()

   If values for ``foo`` and ``bar`` are not supplied by the command line, the app will check
   the environment variables ``MY_SCRIPT_MY_COMMAND_FOO`` and ``MY_SCRIPT_MY_COMMAND_BAR``, respectively:

   .. code-block:: console

      $ python my_script.py my-command 1 2
      foo=1 bar=2

      $ export MY_SCRIPT_MY_COMMAND_FOO=100
      $ python my_script.py my-command --bar=2
      foo=100 bar=2
      $ python my_script.py my-command 1 2
      foo=1 bar=2


   .. attribute:: prefix
      :type: str
      :value: ""

      String to prepend to all autogenerated environment variable names.
      Typically ends in ``_``, and is something like ``MY_APP_``.

   .. attribute:: source
      :type: str
      :value: "env"

      Identifier for the configuration source, used in error messages and token tracking.
      Defaults to ``"env"``.

   .. attribute:: command
      :type: bool
      :value: True

      If :obj:`True`, add the command's name (uppercase) after :attr:`prefix`.

   .. attribute:: show
      :type: bool
      :value: True

      If :obj:`True`, then show the environment variables on the help-page.


----------
Exceptions
----------

.. autoexception:: cyclopts.CycloptsError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.ValidationError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.UnknownOptionError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.CoercionError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.UnknownCommandError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.UnusedCliTokensError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.TokenizationError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.MissingArgumentError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.ConsumeMultipleError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.RequiresEqualsError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.RepeatArgumentError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.MixedArgumentError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.CommandCollisionError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.CombinedShortOptionError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.EditorError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.EditorNotFoundError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.EditorDidNotSaveError
   :show-inheritance:
   :members:

.. autoexception:: cyclopts.EditorDidNotChangeError
   :show-inheritance:
   :members:

^^^^^^^^^^^^^^^
Style Constants
^^^^^^^^^^^^^^^

Palette used by the built-in error messages. See
:attr:`CycloptsError.msg <cyclopts.CycloptsError.msg>` for example usage.

.. autodata:: cyclopts.exceptions.STYLE_OFFENDING_VALUE
.. autodata:: cyclopts.exceptions.STYLE_NAME
.. autodata:: cyclopts.exceptions.STYLE_VALID_CHOICE
.. autodata:: cyclopts.exceptions.STYLE_SUGGESTION
.. autodata:: cyclopts.exceptions.STYLE_SOURCE
