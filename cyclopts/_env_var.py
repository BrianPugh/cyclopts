import os
from pathlib import PurePath
from typing import Any, get_args, get_origin

from cyclopts._convert import resolve, token_count


def _is_path(type_) -> bool:
    if isinstance(type_, type) and issubclass(type_, PurePath):
        return True
    if type_ is os.PathLike or get_origin(type_) is os.PathLike:
        return True

    for inner_type in get_args(type_):
        inner_type = resolve(inner_type)
        if _is_path(inner_type):
            return True

    return False


def env_var_split(
    type_: Any,
    val: str,
    *,
    delimiter: str | None = None,
) -> list[str]:
    """Type-dependent environment variable value splitting.

    Converts a single string into a list of strings. Splits when:

    * The ``type_`` is some variant of ``Iterable[pathlib.Path]`` objects.
      By default, split on ``;`` on Windows and ``:`` otherwise.

    * Otherwise, if the ``type_`` is an ``Iterable``, split on whitespace by default.

    Leading/trailing whitespace of each output element is stripped, and empty elements are dropped.

    This function is the default value for :attr:`cyclopts.App.env_var_split`.

    Parameters
    ----------
    type_: type
        Type hint that we will eventually coerce into.
    val: str
        String to split.
    delimiter: str | None
        Delimiter to split ``val`` on.
        If None, defaults to ``os.pathsep`` for paths and whitespace otherwise.

    Returns
    -------
    list[str]
        List of individual string tokens.
    """
    type_ = resolve(type_)
    count, consume_all = token_count(type_)

    if count > 1 or consume_all:
        if delimiter is None and _is_path(type_):
            delimiter = os.pathsep
        return [x for x in (element.strip() for element in val.split(delimiter)) if x]
    else:
        return [val]
