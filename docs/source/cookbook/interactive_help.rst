========================
Interactive Shell & Help
========================
Cyclopts has a `builtin interactive shell-like feature <../api.html#cyclopts.App.interactive_shell>`__:

.. code-block:: python

   from cyclopts import App

   app = App()

   @app.command
   def foo(p1):
       """Foo Docstring.

       Parameters
       ----------
       p1: str
           Foo's first parameter.
       """
       print(f"foo {p1}")

   @app.command
   def bar(p1):
       """Bar Docstring.

       Parameters
       ----------
       p1: str
           Bar's first parameter.
       """
       print(f"bar {p1}")

   # A blocking call, launching an interactive shell.
   app.interactive_shell(prompt="cyclopts> ")


To make the application still work as-expected from the CLI, it is more appropriate to set a command (or ``@app.default``) to launch the shell:

.. code-block:: python

   @app.command
   def shell():
       app.interactive_shell()

   if __name__ == "__main__":
       app()  # Don't call ``app.interactive_shell()`` here.

Special flags like ``--help`` and ``--version`` work in the shell. Because typing dashes is
awkward at a prompt, the bare words ``help`` and ``version`` are also accepted at the root (see
``remap_flags`` on :meth:`.App.interactive_shell`), and the root help screen lists them alongside
the other commands. Subcommands use the normal flags (``foo --help``). A user-defined ``help``
command takes precedence over the remap.

.. code-block:: console

   $ python interactive-shell-demo.py
   Interactive shell. Press Ctrl-D to exit.
   cyclopts> help
   Usage: interactive-shell-demo.py COMMAND

   ╭─ Commands ───────────────────────────────────────────────────╮
   │ bar                  Bar Docstring.                          │
   │ foo                  Foo Docstring.                          │
   │ help (--help, -h)    Display this message and exit.          │
   │ version (--version)  Display application version.            │
   ╰──────────────────────────────────────────────────────────────╯
   cyclopts> foo --help
   Usage: interactive-shell-demo.py foo P1

   Foo Docstring.

   ╭─ Parameters ─────────────────────────────────────────────────╮
   │ *  P1 --p1  Foo's first parameter. [required]                │
   ╰──────────────────────────────────────────────────────────────╯
   cyclopts> exit

Type ``q``, ``quit``, or ``exit`` (or press Ctrl-D) to leave the shell. Pass ``history=True`` (or a
path) to persist command history between sessions.

Tab completes command names, option names, static choices (``Literal``/``Enum``), paths, and any
:attr:`.Parameter.completer` values, wherever the stdlib ``readline`` module is available (not Windows).

Prevent a nested shell
----------------------

If a command launches the interactive shell, typing that command at the prompt starts
another shell. To keep a single prompt, pass a custom ``dispatcher`` that checks the
parsed command before calling it. Compare the callable so the same check covers
the command name and its aliases.

.. code-block:: python

   from cyclopts import App

   app = App()

   @app.command
   def greet(name: str):
       print(f"Hello, {name}!")

   def dispatch(command, bound, _ignored):
       if command is shell:
           print("A shell is already open.")
           return
       return command(*bound.args, **bound.kwargs)

   @app.command(alias="sh")
   def shell():
       app.interactive_shell(dispatcher=dispatch, prompt="cyclopts> ")

   if __name__ == "__main__":
       app()

Save the example as ``demo.py`` and run ``python demo.py shell``. At the prompt, try
``sh`` and then ``greet Ada``. The launcher still appears in help and completion.
The example runs synchronous commands. If your app uses async commands, your dispatcher
must run them on the appropriate backend. See :meth:`.App.interactive_shell`.
