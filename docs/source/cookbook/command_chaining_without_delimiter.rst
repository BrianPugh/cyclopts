.. _Command Chaining Without a Delimiter:

====================================
Command Chaining Without a Delimiter
====================================

The :ref:`Command Chaining` pattern puts a delimiter token (e.g. ``"AND"``) between
commands. When a delimiter is not acceptable — the CLI should read like
``app foo 123 bar --flag`` instead — split the incoming tokens on the registered
command names.

The ``chainer`` factory below wraps a meta app that finds every token naming a
registered command, then runs each slice as its own invocation.

.. code-block:: python

    import itertools
    import sys
    from typing import Annotated

    from cyclopts import App, Parameter

    app = App()


    @app.command
    def foo(val: int):
        """Print a value."""
        print(f"FOO {val=}")


    @app.command
    def bar(flag: bool):
        """Print a flag."""
        print(f"BAR {flag=}")


    def chainer(app: App):
        """Split ``tokens`` at every known command name and run each slice."""

        def meta(*tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)]):
            splits = [n for (n, token) in enumerate(tokens) if token in app] or [0]
            for start, end in itertools.pairwise(splits + [len(tokens)]):
                app(tokens[start:end])

        return meta


    app.meta.default(chainer(app))

    if __name__ == "__main__":
        app.meta(sys.argv[1:])


.. code-block:: console

    $ python my-app.py foo 123 bar --flag
    FOO val=123
    BAR flag=True

    $ python my-app.py foo 123
    FOO val=123

    $ python my-app.py --help
    Usage: my-app.py COMMAND
    ...

    $ python my-app.py --version
    0.0.0


Limitations
-----------

* **A token equal to a command name always starts the next command.**
  With ``foo`` and ``bar`` registered, ``app foo bar`` cannot pass ``"bar"`` to
  ``foo --val``; it starts ``bar``, and ``foo`` fails with
  ``Command "foo" parameter --val requires an argument``.
  Use the delimiter pattern in :ref:`Command Chaining` when a parameter has to
  accept command names.
* **Every slice is parsed on its own.** Nothing is carried from one command to
  the next, so an argument needed by two commands has to be given twice. A slice
  that fails to parse aborts the chain at that point, after the earlier slices
  have already run.
