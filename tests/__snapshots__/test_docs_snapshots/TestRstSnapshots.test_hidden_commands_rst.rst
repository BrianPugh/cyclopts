.. _cyclopts-complex-cli:

complex-cli
-----------

::

    complex-cli COMMAND [OPTIONS]

Complex CLI application for comprehensive documentation testing.

.. contents:: Table of Contents
   :local:
   :depth: 6

**Global Options:**

``--verbose, -v``
    Verbosity level (-v, -vv, -vvv). [Default: ``0``]

``--quiet, -q, --no-quiet``
    Suppress non-essential output. [Default: ``False``]

``--log-level CHOICE``
    Logging level. [Choices: ``debug``, ``info``, ``warning``, ``error``, ``critical``, Default: ``info``]

``--no-color, --no-no-color``
    Disable colored output [Default: ``False``]

**Subcommands:**

``admin``
    Administrative commands for system management.

``data``
    Data processing commands.

``server``
    Server management commands.

**Utilities:**

``cache``
    Cache management commands.

``complex-types``
    Demonstrate complex type annotations.

``google-style``
    Command with Google-style docstring.

``info (i)``
    Show application information.

``numpy-style``
    Command with NumPy-style docstring.

``sphinx-style``
    Command with Sphinx-style docstring.

``version (ver, v)``
    Show version information.
