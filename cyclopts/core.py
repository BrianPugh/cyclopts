import importlib
import inspect
import os
import shlex
import sys
from collections.abc import Callable, Coroutine, Iterable, Iterator, Sequence
from contextlib import nullcontext, suppress
from copy import copy
from enum import StrEnum
from functools import lru_cache, partial
from itertools import chain
from pathlib import Path
from types import ModuleType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Literal,
    NoReturn,
    Optional,
    TypeVar,
    Union,
    cast,
    overload,
)

from attrs import Factory, define, field
from attrs import validators as attrs_validators

from cyclopts.annotations import resolve_annotated
from cyclopts.app_stack import AppStack
from cyclopts.argument import ArgumentCollection
from cyclopts.argument.utils import is_short_flag
from cyclopts.bind import (
    _parse_kw_and_flags,
    _scope_tokens_for_meta,
    create_bound_arguments,
    expand_argfiles,
    is_option_like,
    normalize_tokens,
)
from cyclopts.command_spec import CommandSpec
from cyclopts.exceptions import (
    CommandCollisionError,
    CycloptsError,
    UnknownCommandError,
    UnknownOptionError,
    UnusedCliTokensError,
    ValidationError,
)
from cyclopts.group import Group, sort_groups
from cyclopts.group_extractors import groups_from_app
from cyclopts.panel import CycloptsPanel
from cyclopts.parameter import Parameter, validate_command
from cyclopts.protocols import Dispatcher
from cyclopts.token import Token
from cyclopts.utils import (
    UNSET,
    caller_module_name,
    create_error_console_from_console,
    default_name_transform,
    help_formatter_converter,
    optional_to_tuple_converter,
    sort_key_converter,
    to_list_converter,
    to_tuple_converter,
)

if TYPE_CHECKING:
    from rich.console import Console
    from rich.tree import Tree

    from cyclopts.docs.types import DocFormat
    from cyclopts.help import HelpPanel
    from cyclopts.help.protocols import HelpFormatter

from cyclopts._result_action import ResultAction, ResultActionSingle, validate_result_action
from cyclopts._run import _run_maybe_async_command

T = TypeVar("T", bound=Callable[..., Any])
V = TypeVar("V")

DEFAULT_FORMAT = "markdown"
DEFAULT_SHELL_INTRO = (
    "Interactive shell. Press Ctrl-D to exit."
    if os.name == "posix"
    else "Interactive shell. Press Ctrl-Z followed by Enter to exit."
)

#: Reserved first token the generated shell-completion script uses to request
#: dynamic completions (see :meth:`App._run_complete`). Shared by the sync and
#: async entrypoints so their interception guards can't drift apart.
_COMPLETE_COMMAND = "__complete"


def _result_action_converter(
    value: "ResultAction | ResultActionSingle | None",
) -> tuple["ResultActionSingle", ...] | None:
    """Convert result_action value, ensuring non-empty sequences.

    Intended to be used in an ``attrs.Field`` for result_action.
    Raises ValueError if an empty iterable is provided.
    """
    if value is None:
        return None

    result = to_tuple_converter(value)

    if not result:
        raise ValueError("result_action cannot be an empty sequence")

    for action in result:
        validate_result_action(action)

    return result


class _CannotDeriveCallingModuleNameError(Exception):
    pass


def _get_root_module_name():
    """Get the calling package name from the call-stack."""
    for elem in inspect.stack():
        module = inspect.getmodule(elem.frame)
        if module is None:
            continue
        root_module_name = module.__name__.split(".")[0]
        if root_module_name == "cyclopts":
            continue
        return root_module_name

    raise _CannotDeriveCallingModuleNameError  # pragma: no cover


def _default_app_name() -> str:
    """Name of the running program, for an :class:`App` without an explicit ``name``.

    Like :mod:`argparse`'s default ``prog``: ``python -m <module>`` when the program
    was started with ``python -m``, otherwise the script's file name.
    """
    try:
        spec = sys.modules["__main__"].__spec__
    except (KeyError, AttributeError):
        spec = None
    # Wrappers like ``python -m cProfile script.py`` point ``sys.argv[0]`` at the script.
    if spec is not None and spec.name != "__main__" and sys.argv[0] == spec.origin:
        # Started with ``python -m``; a package's ``__main__`` is run as the package.
        module_name = spec.name.removesuffix(".__main__")
        return f"{Path(sys.executable).name} -m {module_name}"

    name = Path(sys.argv[0]).name
    if name == "__main__.py":
        name = _get_root_module_name()
    return name


def _validate_default_command(x: Callable[..., Any] | None) -> Callable[..., Any] | None:
    if isinstance(x, App):
        raise TypeError("Cannot register a sub-App to default.")
    return x


def _get_version_command(app):
    if callable(app.version) and inspect.iscoroutinefunction(app.version):
        return app._version_print_async
    else:
        return app.version_print


def _apply_parent_defaults_to_app(app: "App", parent_app: "App") -> None:
    """Apply parent app's group defaults to app if not already set.

    Parameters
    ----------
    app : App
        The app to apply defaults to.
    parent_app : App
        The parent app to inherit defaults from.
    """
    if app._group_commands is None:
        app._group_commands = copy(parent_app._group_commands)
    if app._group_parameters is None:
        app._group_parameters = copy(parent_app._group_parameters)
    if app._group_arguments is None:
        app._group_arguments = copy(parent_app._group_arguments)
    if app.version is None and parent_app.version is not None:
        app.version = parent_app.version
    if app.parse_mode is None and parent_app.parse_mode is not None:
        app.parse_mode = parent_app.parse_mode


def _apply_parent_groups_to_kwargs(kwargs: dict[str, Any], parent_app: "App") -> None:
    """Apply parent app's groups to kwargs dict if not already specified.

    Parameters
    ----------
    kwargs : dict
        Keyword arguments dict to modify.
    parent_app : App
        The parent app to inherit groups from.
    """
    if "group_commands" not in kwargs:
        kwargs["group_commands"] = copy(parent_app._group_commands)
    if "group_parameters" not in kwargs:
        kwargs["group_parameters"] = copy(parent_app._group_parameters)
    if "group_arguments" not in kwargs:
        kwargs["group_arguments"] = copy(parent_app._group_arguments)


def _combined_meta_command_mapping(
    app: Optional["App"], recurse_meta=True, recurse_parent_meta=True
) -> dict[str, "App | CommandSpec"]:
    """Return a mapping of command names to Apps or CommandSpecs.

    CommandSpec instances are NOT resolved here - they are resolved lazily
    only when the command is actually executed, enabling true lazy loading.

    Parameters
    ----------
    app : App | None
        The app to get commands from.
    recurse_meta : bool
        If True, include commands from the app's meta.
    recurse_parent_meta : bool
        If True, include commands from parent meta apps.

    Returns
    -------
    dict[str, App | CommandSpec]
        Mapping of command names to :class:`App` or :class:`CommandSpec` instances.
    """
    if app is None:
        return {}
    command_mapping = dict(app._commands)

    # Add flattened subapp commands (parent commands take precedence)
    for subapp in app._flattened_subapps:
        for cmd_name in subapp:
            if cmd_name not in command_mapping:
                command_mapping[cmd_name] = subapp[cmd_name]

    if recurse_meta and app._meta:
        command_mapping.update(_combined_meta_command_mapping(app._meta, recurse_parent_meta=False))
    if recurse_parent_meta and app._meta_parent:
        meta_parent_commands = _combined_meta_command_mapping(app._meta_parent, recurse_meta=False)
        command_mapping.update(meta_parent_commands)
    return command_mapping


def _canonical_command_chain(app: "App", command_chain: Sequence[str], recurse_parent_meta=True) -> tuple[str, ...]:
    """Replace each command alias in ``command_chain`` with the command's primary name.

    Config sources key their values by command name, so ``app d`` must read the same
    keys and environment variables as ``app deploy`` when ``d`` is an alias of ``deploy``.
    """
    canonical = []
    for token in command_chain:
        command_mapping = _combined_meta_command_mapping(app, recurse_parent_meta=recurse_parent_meta)
        target = command_mapping[token]
        # The primary name is registered before any alias, so it is the first key for ``target``.
        canonical.append(next(name for name, value in command_mapping.items() if value is target))
        app = target.resolve(app) if isinstance(target, CommandSpec) else target
    return tuple(canonical)


def _walk_metas(app: "App"):
    """Typically the result looks like [app] or [meta_app, app].

    Iterates from deepest to shallowest meta-app (and app).
    """
    meta_list = [app]  # shallowest to deepest
    meta = app
    while (meta := meta._meta) and meta.default_command:
        meta_list.append(meta)
    yield from reversed(meta_list)


def _count_chain_without_trailing_help_version(
    chain: Sequence[str],
    command_apps: Sequence["App"],
    root_app: "App",
) -> tuple[int, list[str]]:
    """Length of ``chain`` once trailing help/version pseudo-commands are stripped.

    When users provide help/version flags after a command (e.g. ``myapp cmd
    --help --help``), command parsing may treat them as commands in the chain;
    they must be stripped so downstream logic sees the real command target.

    Parameters
    ----------
    chain: Sequence[str]
        The parsed command chain.
    command_apps: Sequence[App]
        Resolved app per command token, parallel to ``chain`` (excluding the
        root). Entry ``i``'s parent is ``command_apps[i - 1]``, or
        ``root_app`` for the first entry.
    root_app: App
        Parent of the first chain entry.

    Returns
    -------
    keep: int
        Number of leading chain entries to keep.
    removed: list[str]
        The stripped tokens, last-first (LIFO).
    """
    keep = len(chain)
    removed: list[str] = []
    while keep:
        parent = command_apps[keep - 2] if keep >= 2 else root_app
        if chain[keep - 1] not in set(parent.help_flags + parent.version_flags):  # pyright: ignore[reportOperatorIssue]
            break
        removed.append(chain[keep - 1])
        keep -= 1
    return keep, removed


def _safe_assemble_argument_collection(app: "App") -> ArgumentCollection | None:
    """Assemble an :class:`ArgumentCollection` from ``app``'s default command, tolerating unresolvable signatures.

    Returns ``None`` if the signature cannot be resolved because of a forward
    reference that doesn't exist at runtime (``NameError``). This is the case
    for Cyclopts' own internal ``help_print``/``version_print`` handlers, whose
    signatures reference ``rich.console.Console`` — a ``TYPE_CHECKING``-only
    import. Callers in ``parse_mode``-handling paths need to inspect these
    collections without being able to fix the forward reference, so they
    gracefully fall back when ``None`` is returned.

    Any other exception (``TypeError``, ``ValueError``, etc.) indicates a
    genuine problem with the command's type hints and is allowed to propagate.
    """
    try:
        return app.assemble_argument_collection()
    except NameError:
        return None


def _build_strict_parent_info(app_stack: "AppStack") -> list[tuple[str, ArgumentCollection]] | None:
    """Build parent (app_name, argument_collection) pairs for scope-aware error hints.

    Returns ``None`` if ``parse_mode`` is not ``"strict"``.
    Walks the full meta chain for each app in the stack.
    """
    if app_stack.resolve("parse_mode") != "strict":
        return None
    parent_info: list[tuple[str, ArgumentCollection]] = []
    for stack_apps in app_stack.stack:
        for stack_app in stack_apps:
            metas = list(_walk_metas(stack_app))[:-1]  # Exclude the app itself; deepest-first.
            for meta in reversed(metas):  # Shallowest-first.
                parent = meta._meta_parent
                parent_name = parent.name[0] if parent else ""
                meta_argument_collection = _safe_assemble_argument_collection(meta)
                if meta_argument_collection is not None:
                    parent_info.append((parent_name, meta_argument_collection))
    return parent_info or None


def _iter_resolution_argument_collections(
    execution_path: Sequence["App"] | None,
    fallback_app: "App | None" = None,
    *,
    parse_docstring: bool,
) -> Iterator[tuple["App", ArgumentCollection]]:
    """Yield ``(subapp, argument_collection)`` for each app contributing parameters to a help page.

    Pairs ``App._get_resolution_context`` with ``App.assemble_argument_collection`` so that the
    usage-line, help-panel, and completion generators all see the same set of contributing apps.
    Callers must already be inside the relevant ``app_stack`` context if the assembled
    collection depends on resolved stack values.

    ``execution_path`` is used when available (help/completion paths). ``fallback_app`` is used
    for standalone calls (e.g. docs generation) that walk only the app's own meta chain.
    """
    if execution_path:
        resolution_apps = execution_path[-1]._get_resolution_context(execution_path)
    elif fallback_app is not None:
        resolution_apps = list(_walk_metas(fallback_app))
    else:
        return
    for subapp in resolution_apps:
        if subapp.default_command:
            yield subapp, subapp.assemble_argument_collection(parse_docstring=parse_docstring)


def _group_converter(input_value: None | str | Group) -> Group | None:
    if input_value is None:
        return None
    elif isinstance(input_value, str):
        return Group(input_value)
    elif isinstance(input_value, Group):
        return input_value
    else:
        raise TypeError


_ConfigCallable = Callable[["App", "tuple[str, ...]", "ArgumentCollection"], Any]


def _app_optional_name_converter(value: str | Iterable[str] | None) -> tuple[str, ...] | None:
    return optional_to_tuple_converter(value)  # type: ignore[return-value]


def _app_str_tuple_converter(value: str | Iterable[str] | None) -> tuple[str, ...]:
    return to_tuple_converter(value)  # type: ignore[return-value]


def _app_config_converter(
    value: "_ConfigCallable | Iterable[_ConfigCallable] | None",
) -> "tuple[_ConfigCallable, ...] | None":
    return optional_to_tuple_converter(value)  # type: ignore[return-value]


def _app_group_tuple_converter(value: Group | str | Iterable[Group | str] | None) -> tuple[Group | str, ...]:
    return cast(tuple[Group | str, ...], to_tuple_converter(value))


def _app_validator_converter(
    value: Callable[..., Any] | Iterable[Callable[..., Any]] | None,
) -> list[Callable[..., Any]]:
    return to_list_converter(value)  # type: ignore[return-value]


@define
class App:
    """Cyclopts Application.

    A short guide to idiomatic usage, ``cyclopts-idioms.md``, ships in the ``cyclopts`` package directory.
    """

    # This can ONLY ever be Tuple[str, ...] due to converter.
    # The other types is to make mypy happy for Cyclopts users.
    _name: None | str | tuple[str, ...] = field(default=None, alias="name", converter=_app_optional_name_converter)

    _help: str | None = field(default=None, alias="help")

    usage: str | None = field(default=None)

    # Everything below must be kw_only

    alias: None | str | tuple[str, ...] = field(
        default=None,
        converter=_app_str_tuple_converter,
        kw_only=True,
    )

    synonym: None | str | tuple[str, ...] = field(
        default=None,
        converter=_app_str_tuple_converter,
        kw_only=True,
    )
    """Alternate command names that are NOT runnable but trigger a "Did you mean..." suggestion.

    Unlike :attr:`alias`, synonyms do not register the command under additional names. They exist
    purely to guide users who type a semantically-equivalent but orthographically-dissimilar token
    (e.g., ``remove`` when the command is ``uninstall``).
    """

    default_command: Callable[..., Any] | None = field(default=None, converter=_validate_default_command, kw_only=True)
    default_parameter: Parameter | None = field(default=None, kw_only=True)

    # This can ONLY ever be None or Tuple[Callable, ...]
    _config: (
        None
        | Callable[["App", tuple[str, ...], ArgumentCollection], Any]
        | Iterable[Callable[["App", tuple[str, ...], ArgumentCollection], Any]]
    ) = field(
        default=None,
        alias="config",
        converter=_app_config_converter,
        kw_only=True,
    )

    version: None | str | Callable[..., str] | Callable[..., Coroutine[Any, Any, str]] = field(
        default=None, kw_only=True
    )
    # This can ONLY ever be a Tuple[str, ...]
    _version_flags: str | Iterable[str] = field(
        default=["--version"],
        converter=_app_str_tuple_converter,
        alias="version_flags",
        kw_only=True,
    )

    show: bool = field(default=True, kw_only=True)

    _console: Optional["Console"] = field(default=None, kw_only=True, alias="console")

    _error_console: Optional["Console"] = field(default=None, kw_only=True, alias="error_console")

    # This can ONLY ever be a Tuple[str, ...]
    _help_flags: str | Iterable[str] = field(
        default=["--help", "-h"],
        converter=_app_str_tuple_converter,
        alias="help_flags",
        kw_only=True,
    )
    help_format: Literal["markdown", "md", "plaintext", "restructuredtext", "rst", "rich"] | None = field(
        default=None, kw_only=True
    )
    help_on_error: bool | None = field(default=None, kw_only=True)
    help_prologue: str | None = field(default=None, kw_only=True)
    help_epilogue: str | None = field(default=None, kw_only=True)

    version_format: Literal["markdown", "md", "plaintext", "restructuredtext", "rst", "rich"] | None = field(
        default=None, kw_only=True
    )

    # This can ONLY ever be Tuple[Union[Group, str], ...] due to converter.
    # The other types is to make mypy happy for Cyclopts users.
    group: Group | str | tuple[Group | str, ...] = field(
        default=None, converter=_app_group_tuple_converter, kw_only=True
    )

    # This can ONLY ever be a Group or None
    _group_arguments: Group | str | None = field(
        alias="group_arguments",
        default=None,
        converter=_group_converter,
        kw_only=True,
    )
    # This can ONLY ever be a Group or None
    _group_parameters: Group | str | None = field(
        alias="group_parameters",
        default=None,
        converter=_group_converter,
        kw_only=True,
    )
    # This can ONLY ever be a Group or None
    _group_commands: Group | str | None = field(
        alias="group_commands",
        default=None,
        converter=_group_converter,
        kw_only=True,
    )

    validator: list[Callable[..., Any]] = field(default=None, converter=_app_validator_converter, kw_only=True)

    _name_transform: Callable[[str], str] | None = field(
        default=None,
        alias="name_transform",
        kw_only=True,
    )

    _sort_key: Any = field(
        default=None,
        alias="sort_key",
        converter=sort_key_converter,
        kw_only=True,
    )

    end_of_options_delimiter: str | None = field(default=None, kw_only=True)

    argfile_prefix: str | None = field(default=None, kw_only=True)

    parse_mode: Literal["fallthrough", "strict"] | None = field(
        default=None,
        kw_only=True,
        validator=attrs_validators.optional(attrs_validators.in_(("fallthrough", "strict"))),
    )

    print_error: bool | None = field(default=None, kw_only=True)

    exit_on_error: bool | None = field(default=None, kw_only=True)

    verbose: bool | None = field(default=None, kw_only=True)

    suppress_keyboard_interrupt: bool = field(default=True, kw_only=True)

    backend: Literal["asyncio", "trio"] | None = field(default=None, kw_only=True)

    help_formatter: Union[None, Literal["default", "plain"], "HelpFormatter"] = field(
        default=None, converter=help_formatter_converter, kw_only=True
    )

    error_formatter: Callable[["CycloptsError"], Any] | None = field(default=None, kw_only=True)

    # This can ONLY ever be None or Tuple[ResultActionSingle, ...] due to converter.
    # The other types is to make type checkers happy for Cyclopts users.
    result_action: ResultAction | ResultActionSingle | None = field(
        default=None,
        converter=_result_action_converter,
        kw_only=True,
    )

    ######################
    # Private Attributes #
    ######################
    # `init=False` tells attrs not to include it in the generated __init__

    # Maps CLI-name of a command to either an App or a CommandSpec (lazy).
    _commands: dict[str, "App | CommandSpec"] = field(init=False, factory=dict)

    # Subapps whose commands should be flattened into this app (registered via name="*")
    _flattened_subapps: list["App"] = field(init=False, factory=list)

    _meta: Optional["App"] = field(init=False, default=None)
    _meta_parent: Optional["App"] = field(init=False, default=None)

    _instantiating_module_name: str | None = field(init=False, default=None, repr=False)
    """Module name (e.g., '__main__' or 'mypackage.cli') captured during App initialization.

    Captured from the calling frame's __name__ for lazy module resolution and automatic
    version detection. Populated in __attrs_post_init__ via frame introspection.
    An App that Cyclopts itself creates copies its parent's value, or uses the caller of ``cyclopts.run``.
    Used by the _instantiating_module property to lazily resolve the actual module object.

    This optimization avoids the expensive inspect.getmodule() call at init time,
    deferring it until the module is actually needed (typically for --version).
    """

    _instantiating_module_cache: ModuleType | None | type[UNSET] = field(init=False, default=UNSET, repr=False)
    """Cached module object resolved from _instantiating_module_name.

    Starts as UNSET sentinel value. On first access via the _instantiating_module property,
    the module name is resolved to a module object from sys.modules and cached here.
    Subsequent accesses return this cached value without re-resolution.

    Set to None if module name was not captured or module is not in sys.modules.
    """

    _fallback_console: Optional["Console"] = field(init=False, default=None)

    _fallback_error_console: Optional["Console"] = field(init=False, default=None)

    app_stack: AppStack = field(init=False, default=Factory(AppStack, takes_self=True))

    def __attrs_post_init__(self):
        # Trigger the setters
        self.help_flags = self._help_flags
        self.version_flags = self._version_flags

        # Capture the module name from the instantiating frame.
        # This is cheap (just dict lookup) compared to inspect.getmodule().
        # A depth of 2 is needed in attrs class because the call stack is deeper:
        # [0]: __attrs_post_init__
        # [1]: the attrs-generated __init__
        # [2]: the caller who created the instance
        self._instantiating_module_name = caller_module_name(2)

    ###########
    # Methods #
    ###########
    def _delete_commands(self, commands: Iterable[str]):
        """Safely delete commands.

        Will **not** raise an exception if command(s) do not exist.

        Parameters
        ----------
        commands: Iterable[str, ...]
            Strings of commands to delete.
        """
        # Remove all the old version-flag commands.
        for command in commands:
            try:
                del self[command]
            except KeyError:
                pass

    @property
    def version_flags(self):
        return self._version_flags

    @version_flags.setter
    def version_flags(self, value):
        self._delete_commands(self._version_flags)
        self._version_flags = value
        if self._version_flags:
            self.command(
                self.version_print,
                name=self._version_flags,
                help_flags=[],
                version_flags=[],
                version=self.version,
                help="Display application version.",
            )

    @property
    def help_flags(self):
        return self._help_flags

    @help_flags.setter
    def help_flags(self, value):
        self._delete_commands(self._help_flags)
        self._help_flags = value
        if self._help_flags:
            self.command(
                self.help_print,
                name=self._help_flags,
                help_flags=[],
                version_flags=[],
                version=self.version,
                help="Display this message and exit.",
            )

    @property
    def name(self) -> tuple[str, ...]:
        """Application name(s). Dynamically derived if not previously set."""
        if self._name:
            return self._name + self.alias  # pyright: ignore
        elif self.default_command is None:
            return (_default_app_name(),) + self.alias  # pyright: ignore
        else:
            try:
                func_name = self.default_command.__name__
            except AttributeError:
                # This could happen if default_command is wrapped in a functools.partial
                func_name = self.default_command.func.__name__  # pyright: ignore[reportFunctionMemberAccess]
            return (self.name_transform(func_name),) + self.alias  # pyright: ignore

    @property
    def group_arguments(self):
        if self._group_arguments is None:
            return Group.create_default_arguments()
        return self._group_arguments

    @group_arguments.setter
    def group_arguments(self, value):
        self._group_arguments = value

    @property
    def group_parameters(self):
        if self._group_parameters is None:
            return Group.create_default_parameters()
        return self._group_parameters

    @group_parameters.setter
    def group_parameters(self, value):
        self._group_parameters = value

    @property
    def group_commands(self):
        if self._group_commands is None:
            return Group.create_default_commands()
        return self._group_commands

    @group_commands.setter
    def group_commands(self, value):
        self._group_commands = value

    @property
    def config(self):
        return self.app_stack.resolve("_config")

    @config.setter
    def config(self, value):
        self._config = value

    @property
    def help(self) -> str:
        if self._help is not None:
            return self._help
        elif self.default_command is None:
            # Try and fallback to a meta-app docstring.
            if self._meta is None:
                return ""
            else:
                return self.meta.help
        else:
            # Try to handle a potential partial function
            if "functools" in sys.modules:
                from functools import partial

                if isinstance(self.default_command, partial):
                    doc = self.default_command.func.__doc__
                else:
                    doc = self.default_command.__doc__
            else:
                doc = self.default_command.__doc__

            if doc is None:
                return ""
            else:
                return doc

    @help.setter
    def help(self, value):
        self._help = value

    @property
    def name_transform(self):
        return self._name_transform if self._name_transform else default_name_transform

    @name_transform.setter
    def name_transform(self, value):
        self._name_transform = value

    @property
    def sort_key(self):
        return None if self._sort_key is UNSET else self._sort_key

    @sort_key.setter
    def sort_key(self, value):
        self._sort_key = sort_key_converter(value)

    @property
    def _registered_commands(self) -> dict[str, "App"]:
        """Commands that are not help or version commands.

        This includes commands from flattened subapps.
        """
        out = {}
        for x in self:
            if x in self.help_flags or x in self.version_flags:
                continue
            out[x] = self[x]
        return out

    @property
    def console(self) -> "Console":
        result = self.app_stack.resolve("_console")
        if result is not None:
            return result

        # We always want to return back the same console object,
        # but if someone manually overrides `console`, then
        # we want to return that.
        if self._fallback_console is None:
            from rich.console import Console

            self._fallback_console = Console()

        return self._fallback_console

    @console.setter
    def console(self, console: Optional["Console"]):
        self._console = console

    @property
    def error_console(self) -> "Console":
        result = self.app_stack.resolve("_error_console")
        if result is not None:
            return result

        if self._fallback_error_console is None:
            self._fallback_error_console = create_error_console_from_console(self.console)

        return self._fallback_error_console

    @error_console.setter
    def error_console(self, console: Optional["Console"]):
        self._error_console = console

    @property
    def _instantiating_module(self) -> ModuleType | None:
        """Lazily resolve the module name to a module object."""
        if self._instantiating_module_cache is UNSET:
            if self._instantiating_module_name:
                self._instantiating_module_cache = sys.modules.get(self._instantiating_module_name)
            else:
                self._instantiating_module_cache = None
        return cast(ModuleType | None, self._instantiating_module_cache)

    def _get_fallback_version_string(self, default: str = "0.0.0") -> str:
        """Get the version string with multiple fallback strategies.

        First tries to derive from the instantiating module, then tries to get it
        from the calling code's module, and finally falls back to a default.

        Parameters
        ----------
        default : str
            Default version to use if no version can be determined.

        Returns
        -------
        str
            Version string.
        """
        from importlib.metadata import PackageNotFoundError
        from importlib.metadata import version as importlib_metadata_version

        if self._instantiating_module is not None:
            full_module_name = self._instantiating_module.__name__
            root_module_name = full_module_name.split(".")[0]
            try:
                return importlib_metadata_version(root_module_name)
            except PackageNotFoundError:
                pass

            try:
                return self._instantiating_module.__version__  # type: ignore[attr-defined]
            except AttributeError:
                pass

        try:
            root_module_name = _get_root_module_name()
        except _CannotDeriveCallingModuleNameError:  # pragma: no cover
            return default

        try:
            return importlib_metadata_version(root_module_name)
        except PackageNotFoundError:
            pass

        # Attempt packagename.__version__
        # Not sure if this is redundant with ``importlib.metadata``,
        # but there's no real harm in checking.
        try:
            module = importlib.import_module(root_module_name)
            return module.__version__  # type: ignore[attr-defined]
        except (ImportError, AttributeError):
            pass

        return default

    def _format_and_print_version(self, version_raw: str, console: Optional["Console"]) -> None:
        """Format and print the version string.

        Parameters
        ----------
        version_raw : str
            Raw version string to format and print.
        console : ~rich.console.Console
            Console to print to.
        """
        from cyclopts.help import InlineText

        version_format = self.app_stack.resolve("version_format")
        if version_format is None:
            version_format = self.app_stack.resolve("help_format", fallback=DEFAULT_FORMAT)
        version_formatted = InlineText.from_format(version_raw, format=version_format)
        (console or self.console).print(version_formatted)

    def version_print(
        self,
        console: Annotated[Optional["Console"], Parameter(parse=False)] = None,
    ) -> None:
        """Print the application version.

        Parameters
        ----------
        console: ~rich.console.Console
            Console to print version string to.
            If not provided, follows the resolution order defined in :attr:`App.console`.

        """
        if self.version is not None:
            if callable(self.version):
                # Note: async version callables are handled by _version_print_async
                if inspect.iscoroutinefunction(self.version):
                    raise ValueError("async version handler detected. Use App.run_async within an async context.")
                version_raw = cast(str, self.version())
            else:
                version_raw = self.version
        else:
            version_raw = self._get_fallback_version_string()

        self._format_and_print_version(version_raw, console)

    async def _version_print_async(
        self,
        console: Annotated[Optional["Console"], Parameter(parse=False)] = None,
    ) -> None:
        """Async version of version_print for handling async version callables.

        Parameters
        ----------
        console: ~rich.console.Console
            Console to print version string to.
            If not provided, follows the resolution order defined in :attr:`App.console`.

        """
        if self.version is not None:
            if callable(self.version):
                if inspect.iscoroutinefunction(self.version):
                    version_raw = await self.version()
                else:
                    # This should never happen, since if ``self.version`` is callable
                    # and not async, then we would be using ``App.version_print``.
                    # This is only here for completeness.
                    version_raw = cast(str, self.version())
            else:
                version_raw = self.version
        else:
            version_raw = self._get_fallback_version_string()

        self._format_and_print_version(version_raw, console)

    @property
    def subapps(self):
        for k in self:
            yield self[k]

    def resolved_commands(self) -> dict[str, "App"]:
        """Get all commands as resolved App instances.

        This function resolves any lazy-loaded commands (CommandSpec) into App instances.
        Note: This will import modules for all lazy-loaded commands, which may impact performance
        and memory usage. Consider accessing commands individually via ``app["command_name"]`` if
        you don't need all commands at once.

        Returns
        -------
        dict[str, App]
            Mapping of command names to resolved :class:`App` instances.

        Examples
        --------
        .. code-block:: python

            from cyclopts import App

            app = App()
            app.command("myapp.commands:create")
            app.command("myapp.commands:delete")

            # Resolve all lazy commands
            commands = app.resolved_commands()
            assert "create" in commands
            assert isinstance(commands["create"], App)
        """
        resolved = {
            name: cmd.resolve(self) if isinstance(cmd, CommandSpec) else cmd for name, cmd in self._commands.items()
        }

        # Add flattened subapp commands (parent commands take precedence)
        for subapp in self._flattened_subapps:
            for cmd_name in subapp:
                if cmd_name not in resolved:
                    resolved[cmd_name] = subapp[cmd_name]

        return resolved

    def __getitem__(self, key: str) -> "App":
        """Get the subapp from a command string.

        All commands get registered to Cyclopts as subapps.
        The actual function handler is at ``app[key].default_command``.

        If the command was registered via lazy loading (import path string),
        it will be imported and resolved on first access.

        Example usage:

        .. code-block:: python

            from cyclopts import App

            app = App()
            app.command(App(name="foo"))


            @app["foo"].command
            def bar():
                print("Running bar.")


            app()
        """
        cmd = self._get_item(key)
        # Resolve lazy commands on access
        if isinstance(cmd, CommandSpec):
            return cmd.resolve(self)
        return cmd

    def _get_item(self, key, recurse_meta=True) -> "App | CommandSpec":
        """Internal getter that returns App or unresolved CommandSpec."""
        if recurse_meta and self._meta:
            with suppress(KeyError):
                return self.meta._get_item(key, recurse_meta=True)
        if self._meta_parent:
            with suppress(KeyError):
                return self._meta_parent._get_item(key, recurse_meta=False)

        # Check local commands first
        if key in self._commands:
            return self._commands[key]

        # Check flattened subapps
        for subapp in self._flattened_subapps:
            with suppress(KeyError):
                return subapp._get_item(key, recurse_meta=False)

        raise KeyError(key)

    def __delitem__(self, key: str):
        del self._commands[key]

    def __contains__(self, k: str) -> bool:
        if k in self._commands:
            return True
        if self._meta_parent:
            if k in self._meta_parent:
                return True
        for subapp in self._flattened_subapps:
            if k in subapp:
                return True
        return False

    def _raise_if_registered(self, name: str) -> None:
        """Raise :exc:`CommandCollisionError` if ``name`` is taken here or by this app's meta.

        ``__contains__`` skips the meta's own commands, which would otherwise shadow a later registration.
        Help/version flags shared by this app and its meta are exempt, since the meta copies them.
        """
        meta = self._meta
        in_meta = (
            meta is not None
            and name in meta
            and name not in {*meta._help_flags, *meta._version_flags} & {*self._help_flags, *self._version_flags}
        )
        if name in self or in_meta:
            raise CommandCollisionError(f'Command "{name}" already registered.')

    def __iter__(self) -> Iterator[str]:
        """Iterate over command & meta command names.

        Example usage:

        .. code-block:: python

            from cyclopts import App

            app = App()


            @app.command
            def foo():
                pass


            @app.command
            def bar():
                pass


            # help and version flags are treated as commands.
            assert list(app) == ["--help", "-h", "--version", "foo", "bar"]
        """
        commands = list(self._commands)
        yield from commands
        commands = set(commands)

        if self._meta_parent:
            for command in self._meta_parent:
                if command not in commands:
                    yield command
                    commands.add(command)

        for subapp in self._flattened_subapps:
            for command in subapp:
                if command not in commands:
                    yield command
                    commands.add(command)

    @property
    def meta(self) -> "App":
        if self._meta is None:
            self._meta = type(self)(
                help_flags=self.help_flags,
                version_flags=self.version_flags,
                group_commands=copy(self._group_commands),
                group_arguments=copy(self._group_arguments),
                group_parameters=copy(self._group_parameters),
                result_action=self.result_action,
            )
            self._meta._meta_parent = self
            self._meta._instantiating_module_name = self._instantiating_module_name
        return self._meta

    def _parse_commands(
        self,
        tokens: list[str],
        *,
        include_parent_meta: bool = True,
    ) -> tuple[tuple[str, ...], tuple["App", ...], list[str], list[int], list["App"]]:
        """Internal command parsing with richer return data.

        Unlike the public :meth:`parse_commands`, this method:
        - Accepts already-normalized tokens (list[str]).
        - Returns command indices into the original token list.
        - Returns the resolved app for each command token.

        Parameters
        ----------
        tokens: list[str]
            Already-normalized token list.
        include_parent_meta: bool
            Controls whether parent meta apps are included in the execution path.

        Returns
        -------
        tuple[str, ...]
            Strings that are interpreted as a valid command chain.
        tuple[App, ...]
            The execution path - apps that will be invoked in order.
        list[str]
            The remaining non-command tokens.
        list[int]
            Index (into the original token list) of each command token found.
        list[App]
            The resolved app for each command token (parallel to the chain).
        """
        command_chain = []
        app = self
        apps: list[App] = []
        unused_tokens = tokens
        command_indices: list[int] = []
        command_apps: list[App] = []
        # Track the current offset into the original token list.
        # This is needed because _consume_leading_meta_options can
        # remove tokens, shifting the relationship between unused_tokens
        # and the original token indices.
        token_offset = 0

        def add_parent_metas(app):
            """If ``app`` is a meta-app, also add it's "normal" app.

            We assume that ``app._meta`` will always invoke the ``app``.
            """
            if not include_parent_meta:
                return
            meta_parents = []
            meta_parent = app
            while (meta_parent := meta_parent._meta_parent) is not None:
                meta_parents.append(meta_parent)
            # The "root" non-meta app gets highest priority (first)
            apps.extend(meta_parents[::-1])

        add_parent_metas(app)
        apps.append(app)
        command_mapping = _combined_meta_command_mapping(app, recurse_parent_meta=include_parent_meta)

        unused_tokens = tokens
        while unused_tokens:
            token = unused_tokens[0]
            app_or_spec = command_mapping.get(token)

            if app_or_spec is None:
                # Token is not a command. Try to consume it as a meta app parameter.
                # This is only relevant when ``include_parent_meta==True``, because
                # otherwise it will be handled by the natural parsing process.
                if include_parent_meta:
                    remaining = self._consume_leading_meta_options(apps, unused_tokens)
                    if len(remaining) < len(unused_tokens):
                        # Some meta parameters were consumed, continue looking for commands
                        token_offset += len(unused_tokens) - len(remaining)
                        unused_tokens = remaining
                        continue
                # Not a command or meta parameter, stop parsing commands
                break

            # Resolve CommandSpec if needed (lazy loading)
            # Note: CommandSpec.resolve() has built-in caching via its _resolved field
            # Pass the current app as parent to inherit its defaults
            if isinstance(app_or_spec, CommandSpec):
                parent_app = app  # Save parent before overwriting
                app = app_or_spec.resolve(parent_app)
            else:
                app = app_or_spec

            # Found a command - add it to the chain
            add_parent_metas(app)
            apps.append(app)
            command_mapping = _combined_meta_command_mapping(app, recurse_parent_meta=include_parent_meta)
            command_chain.append(token)
            command_indices.append(token_offset)
            command_apps.append(app)
            token_offset += 1
            unused_tokens = unused_tokens[1:]

        return tuple(command_chain), tuple(apps), unused_tokens, command_indices, command_apps

    def parse_commands(
        self,
        tokens: None | str | Iterable[str] = None,
        *,
        include_parent_meta=True,
    ) -> tuple[tuple[str, ...], tuple["App", ...], list[str]]:
        """Extract out the command tokens from a command.

        You are probably actually looking for :meth:`parse_args`.

        Parameters
        ----------
        tokens: None | str | Iterable[str]
            Either a string, or a list of strings to launch a command.
            Defaults to ``sys.argv[1:]``
        include_parent_meta: bool
            Controls whether parent meta apps are included in the execution path.

            When True (default):
            - Parent meta apps (i.e. the "normal" app ) are added to the apps list.
            - Meta app options are consumed while parsing commands.
            - Used for getting the inheritance hierarchy.

            When False:
            - Meta app options are treated as regular arguments.
            - Used for getting the execution hierarchy.

            This parameter is primarily for internal use.

        Returns
        -------
        tuple[str, ...]
            Strings that are interpreted as a valid command chain.
        tuple[App, ...]
            The execution path - apps that will be invoked in order.
        list[str]
            The remaining non-command tokens.
        """
        command_chain, apps, unused_tokens, _, _ = self._parse_commands(
            normalize_tokens(tokens),
            include_parent_meta=include_parent_meta,
        )
        return command_chain, apps, unused_tokens

    def _get_resolution_context(self, execution_path: Sequence["App"]) -> list["App"]:
        """Get all apps that contribute to parameter resolution for the given execution path.

        This includes parent meta apps and the meta app of the final command app.

        In ``"strict"`` parse mode, parent meta apps are excluded: their flags are
        rejected at this command's level, so they must not contribute parameters
        here either. Keeping the exclusion inside this method keeps parsing, help,
        completion, and docs generation consistent with each other.

        Parameters
        ----------
        execution_path : Sequence[App]
            The execution path returned from parse_commands.

        Returns
        -------
        list[App]
            All apps that contribute configuration and parameters, ordered by priority.
        """
        apps = []

        # For the last app in execution path, include it and its meta
        if execution_path:
            last_app = execution_path[-1]
            # Include all metas from walk_metas (includes the app itself)
            for app in _walk_metas(last_app):
                if app not in apps:
                    apps.append(app)

            # Include parent metas from the stack if they exist
            if last_app.app_stack.stack:
                stack_apps = last_app.app_stack.stack[-1]
                for app in stack_apps:
                    # Collect all meta levels on ``app`` (shallowest -> deepest).
                    metas: list[App] = []
                    meta = app
                    while (meta := meta._meta) is not None:
                        metas.append(meta)
                    # If any app in the invoked stack is a command registered on
                    # a meta level (e.g. ``app.meta.command`` or
                    # ``app.meta.meta.command``), that meta level and all
                    # shallower ones below it did not wrap execution — only
                    # deeper meta levels wrap it.
                    deepest_owner_idx = -1
                    for idx, meta_app in enumerate(metas):
                        if any(
                            (cmd._resolved if isinstance(cmd, CommandSpec) else cmd) in stack_apps
                            for cmd in meta_app._commands.values()
                        ):
                            deepest_owner_idx = idx
                    for meta_app in reversed(metas[deepest_owner_idx + 1 :]):
                        if meta_app not in apps:
                            apps.append(meta_app)

            if last_app.app_stack.resolve("parse_mode") == "strict":
                # Meta apps whose _meta_parent is the command itself are retained.
                apps = [a for a in apps if a._meta_parent is None or a._meta_parent is last_app]

        return apps

    def _consume_leading_meta_options(self, apps: list["App"], tokens: list[str]) -> list[str]:
        """Consume meta app options from the beginning of the token stream.

        This is used to skip over meta app parameters when looking for commands.

        Limitation: positional parameters for the meta app are NOT skipped.
        This is because we do not know which meta-parameters are for the
        meta-app itself vs which it will pass along to the normal app.

        Parameters
        ----------
        apps: list[App]
            Current app stack including parent meta apps.
        tokens: list[str]
            Tokens to try parsing, starting from current position.

        Returns
        -------
        list[str]
            The remaining unused tokens after consuming any leading meta options.
        """
        if not apps or not tokens:
            return tokens

        # Resolve end_of_options_delimiter from the partially-resolved app stack
        with self.app_stack(apps):
            end_of_options_delimiter = self.app_stack.resolve("end_of_options_delimiter", fallback="--")

        # Collect meta apps that could have parameters
        # We need both:
        # 1. Meta apps in the current stack (apps that ARE meta apps)
        # 2. The meta app of the current context (if it exists)
        meta_apps_to_try = [app for app in apps if app._meta_parent is not None and app.default_command]

        # Add the current app's meta if it exists
        if apps[-1]._meta and apps[-1]._meta.default_command:
            meta_apps_to_try.append(apps[-1]._meta)

        # Try to parse with each meta app's parameters
        unused_tokens = tokens
        for meta_app in meta_apps_to_try:
            argument_collection = _safe_assemble_argument_collection(meta_app)
            if argument_collection is None:
                # Unresolvable forward reference (e.g. cyclopts' own internal
                # help/version handlers); genuine annotation errors propagate.
                continue
            try:
                # Try to consume tokens with this meta app's parameters.
                # stop_at_first_unknown=True ensures we only consume contiguous leading options.
                unused_tokens, _, _, _ = _parse_kw_and_flags(
                    argument_collection,
                    unused_tokens,
                    end_of_options_delimiter=end_of_options_delimiter,
                    stop_at_first_unknown=True,
                )
            except CycloptsError:
                # The leading region is malformed for this meta (e.g. an option
                # missing its value); leave the tokens for the real parse (or the
                # next meta) to handle so the proper user-facing error surfaces.
                continue

        return unused_tokens

    # This overload is used in code like:
    #
    # @app.command
    # def my_command(foo: str):
    #   ...
    @overload
    def command(  # pragma: no cover
        self,
        obj: T,
        name: None | str | Iterable[str] = None,
        *,
        alias: None | str | Iterable[str] = None,
        **kwargs: object,
    ) -> T: ...

    # This overload is used in code like:
    #
    # @app.command(name="bar")
    # def my_command(foo: str):
    #   ...
    @overload
    def command(  # pragma: no cover
        self,
        obj: None = None,
        name: None | str | Iterable[str] = None,
        *,
        alias: None | str | Iterable[str] = None,
        **kwargs: object,
    ) -> Callable[[T], T]: ...

    # This overload is used for lazy loading:
    #
    # app.command("mymodule.commands:create_user", name="create")
    @overload
    def command(  # pragma: no cover
        self,
        obj: str,
        name: None | str | Iterable[str] = None,
        *,
        alias: None | str | Iterable[str] = None,
        **kwargs: object,
    ) -> None: ...

    def command(
        self,
        obj: T | None | str = None,
        name: None | str | Iterable[str] = None,
        *,
        alias: None | str | Iterable[str] = None,
        **kwargs: object,
    ) -> T | Callable[[T], T] | None:
        """Decorator to register a function as a CLI command.

        Example usage:

        .. code-block::

            from cyclopts import App

            app = App()

            @app.command
            def foo():
                print("foo!")

            @app.command(name="buzz")
            def bar():
                print("bar!")

            # Lazy loading via import path
            app.command("myapp.commands:create_user", name="create")

            app()

        .. code-block:: console

            $ my-script foo
            foo!

            $ my-script buzz
            bar!

            $ my-script create
            # Imports and runs myapp.commands:create_user

        Parameters
        ----------
        obj: Callable | App | str | None
            Function, :class:`App`, or import path string to be registered as a command.
            For lazy loading, provide a string in format "module.path:function_or_app_name".
        name: None | str | Iterable[str]
            Name(s) to register the command to.
            If not provided, defaults to:

            * If registering an :class:`App`, then the app's name.
            * If registering a **function**, then the function's name after applying :attr:`name_transform`.
            * If registering via **import path**, then the attribute name after applying :attr:`name_transform`.

            Special value ``"*"`` flattens all sub-App commands into this app (App instances only).
            See :ref:`Flattening SubCommands` for details.
        `**kwargs`
            Any argument that :class:`App` can take.
        """
        if obj is None:  # Called ``@app.command(...)``
            return partial(self.command, name=name, alias=alias, **kwargs)  # pyright: ignore[reportReturnType]

        # Handle flattening: app.command(subapp, name="*")
        if name == "*":
            if not isinstance(obj, App):
                raise TypeError(
                    'Flattening (name="*") is only supported for App instances, not functions or import paths.'
                )
            if kwargs:
                raise ValueError('Cannot supply additional configuration when flattening a sub-App (name="*").')

            _apply_parent_defaults_to_app(obj, self)
            self._flattened_subapps.append(obj)
            return obj  # pyright: ignore[reportReturnType]

        # Convert string path to a CommandSpec
        if isinstance(obj, str):
            # Determine command name(s)
            if name is None:
                # Extract from import path: "myapp.commands:create_user" -> "create-user"
                _, _, func_name = obj.rpartition(":")
                name = (self.name_transform(func_name),)
            else:
                name = to_tuple_converter(name)

            if alias is None:
                alias = ()
            else:
                alias = to_tuple_converter(alias)

            # Create CommandSpec with the resolved name (first name if multiple)
            # The name will be used when wrapping functions in an App
            # Pop CommandSpec-specific fields from kwargs before storing the rest as app_kwargs
            spec = CommandSpec(
                import_path=obj,
                name=name[0] if name else None,
                help=kwargs.pop("help", None),  # type: ignore[arg-type]
                sort_key=kwargs.pop("sort_key", None),
                group=kwargs.pop("group", None),  # type: ignore[arg-type]
                show=kwargs.pop("show", None),  # type: ignore[arg-type]
                app_kwargs=kwargs,
            )

            # Register the CommandSpec
            for n in name + alias:
                self._raise_if_registered(n)
                self._commands[n] = spec

            return None

        if isinstance(obj, App):
            app = obj

            if app._name is None and name is None:
                raise ValueError("Sub-app MUST have a name specified.")

            if kwargs:
                raise ValueError("Cannot supplied additional configuration when registering a sub-App.")

            _apply_parent_defaults_to_app(app, self)
        else:
            kwargs.setdefault("help_flags", self.help_flags)
            kwargs.setdefault("version_flags", self.version_flags)
            if "version" not in kwargs and self.version is not None:
                kwargs["version"] = self.version

            _apply_parent_groups_to_kwargs(kwargs, self)
            app = type(self)(**kwargs)  # pyright: ignore
            app._instantiating_module_name = self._instantiating_module_name
            # directly call the default decorator, in case we do additional processing there.
            app.default(obj)

        for flag in chain(app.help_flags, app.version_flags):
            app[flag].show = False

        if app._name_transform is None:
            app.name_transform = self.name_transform

        if name is None:
            name = app.name
        else:
            name = to_tuple_converter(name)

        if alias is None:
            alias = ()
        else:
            alias = to_tuple_converter(alias)

        for n in name + alias:  # pyright: ignore[reportOperatorIssue]
            self._raise_if_registered(n)
            self._commands[n] = app

        return obj  # pyright: ignore[reportReturnType]

    # This overload is used in code like:
    #
    # @app.default
    # def my_command(foo: str):
    #   ...
    @overload
    def default(  # pragma: no cover
        self,
        obj: T,
        *,
        validator: Callable[..., Any] | None = None,
    ) -> T: ...

    # This overload is used in code like:
    #
    # @app.default()
    # def my_command(foo: str):
    #   ...
    @overload
    def default(  # pragma: no cover
        self,
        obj: None = None,
        *,
        validator: Callable[..., Any] | None = None,
    ) -> Callable[[T], T]: ...

    def default(
        self,
        obj: T | None = None,
        *,
        validator: Callable[..., Any] | None = None,
    ) -> T | Callable[[T], T]:
        """Decorator to register a function as the default action handler.

        Example usage:

        .. code-block:: python

            from cyclopts import App

            app = App()


            @app.default
            def main():
                print("Hello world!")


            app()

        .. code-block:: console

            $ my-script
            Hello world!
        """
        if obj is None:  # Called ``@app.default_command(...)``
            return partial(self.default, validator=validator)  # pyright: ignore[reportReturnType]

        if isinstance(obj, App):  # Registering a sub-App
            raise TypeError("Cannot register a sub-App to default.")

        if self.default_command is not None:
            raise CommandCollisionError(f"Default command previously set to {self.default_command}.")

        validate_command(obj)

        self.default_command = obj
        if validator:
            self.validator = validator  # pyright: ignore[reportAttributeAccessIssue]
        return obj

    def assemble_argument_collection(
        self,
        *,
        default_parameter: Parameter | None = None,
        parse_docstring: bool = False,
    ) -> ArgumentCollection:
        """Assemble the argument collection for this app.

        Parameters
        ----------
        default_parameter: Parameter | None
            Default parameter with highest priority.
        parse_docstring: bool
            Parse the docstring of :attr:`default_command`.
            Set to :obj:`True` if we need help strings, otherwise set to :obj:`False` for performance reasons.

        Returns
        -------
        ArgumentCollection
            All arguments for this app.
        """
        if self.default_command is None:
            raise ValueError(
                "Cannot assemble argument collection: no default command is registered. "
                "Use @app.default to register a default command, or access a specific "
                "subcommand's argument collection via app['command_name'].assemble_argument_collection()."
            )
        return ArgumentCollection._from_callable(
            self.default_command,  # pyright: ignore
            Parameter.combine(self.app_stack.default_parameter, default_parameter),
            group_arguments=self._group_arguments,  # pyright: ignore
            group_parameters=self._group_parameters,  # pyright: ignore
            parse_docstring=parse_docstring,
            reserved=(f for f in (*self.help_flags, *self.version_flags) if is_short_flag(f)),
        )

    def parse_known_args(
        self,
        tokens: None | str | Iterable[str] = None,
        *,
        console: Optional["Console"] = None,
        error_console: Optional["Console"] = None,
        end_of_options_delimiter: str | None = None,
    ) -> tuple[Callable[..., Any], inspect.BoundArguments, list[str], dict[str, Any]]:
        """Interpret arguments into a registered function, :class:`~inspect.BoundArguments`, and any remaining unknown tokens.

        Parameters
        ----------
        tokens: None | str | Iterable[str]
            Either a string, or a list of strings to launch a command.
            Defaults to ``sys.argv[1:]``
        console: ~rich.console.Console
            Console to print help and runtime Cyclopts errors.
            If not provided, follows the resolution order defined in :attr:`App.console`.
        error_console: ~rich.console.Console
            Console to print error messages.
            If not provided, follows the resolution order defined in :attr:`App.error_console`.
        end_of_options_delimiter: str | None
            All tokens after this delimiter will be force-interpreted as positional arguments.
            If None, inherits from :attr:`App.end_of_options_delimiter`, eventually defaulting to POSIX-standard ``"--"``.
            Set to an empty string to disable.

        Returns
        -------
        command: Callable
            Bare function to execute.

        bound: inspect.BoundArguments
            Bound arguments for ``command``.

        unused_tokens: list[str]
            Any remaining CLI tokens that didn't get parsed for ``command``.

        ignored: dict[str, Any]
            A mapping of python-variable-name to annotated type of any
            parameter with annotation ``parse=False``.
            :obj:`~typing.Annotated` will be resolved.
            Intended to simplify :ref:`meta apps <Meta App>`.
        """
        overrides = {
            "_console": console,
            "_error_console": error_console,
            "end_of_options_delimiter": end_of_options_delimiter,
        }
        if tokens is None:
            _log_framework_warning(_detect_test_framework())

        with self.app_stack([], overrides=overrides):
            tokens = self._expand_argfiles(normalize_tokens(tokens))
            command, bound, unused_tokens, ignored, _ = self._parse_known_args(tokens)

        return command, bound, unused_tokens, ignored

    def _parse_known_args(
        self,
        tokens: None | str | Iterable[str] = None,
        *,
        raise_on_unused_tokens: bool = False,
    ) -> tuple[Callable[..., Any], inspect.BoundArguments, list[str], dict[str, Any], ArgumentCollection]:
        if tokens is None:
            _log_framework_warning(_detect_test_framework())

        tokens = normalize_tokens(tokens)

        # Reserved command: the generated shell-completion script calls back into
        # the application as ``<prog> __complete <words...>`` to obtain dynamic
        # completions from ``Parameter.completer`` callbacks. Intercepted here —
        # like the help/version pseudo-commands — so every entry point
        # (``__call__``, ``run_async``, ``parse_args``, ``parse_known_args``)
        # handles it and it never collides with user commands.
        if tokens and tokens[0] == _COMPLETE_COMMAND:
            command = self._run_complete
            bound = inspect.signature(command).bind(tokens[1:])
            return command, bound, [], {}, ArgumentCollection()

        meta_parent = self

        # We need both versions of the apps list:
        # 1. apps_for_context (with parent metas) - for setting up the app_stack context
        #    and, in meta dispatch, for hierarchical token scoping.
        # 2. execution_apps (without parent metas) - for determining the actual execution command
        # These can differ when parse_commands is called from a meta app, so we must
        # call parse_commands twice. This is not inefficient since the parsing is fast.
        full_chain, apps_for_context, _, full_command_indices, full_command_apps = self._parse_commands(
            tokens, include_parent_meta=True
        )
        command_chain, execution_apps, unused_tokens, _, _ = self._parse_commands(tokens, include_parent_meta=False)

        # We don't want the command_app to be the version/help handler; we handle those specially.
        # ``execution_apps`` is ``[self]`` followed by one resolved app per command token.
        keep, removed_help_version_tokens = _count_chain_without_trailing_help_version(
            command_chain, execution_apps[1:], execution_apps[0]
        )
        command_chain = command_chain[:keep]
        command_app = execution_apps[keep]
        del execution_apps  # Always use AppStack from here-on.

        # Analogously strip trailing help/version pseudo-commands from the
        # meta-aware parse so they don't masquerade as subcommands for
        # hierarchical token scoping (e.g. ``myapp --version`` where a user
        # parameter shadows ``--version``).
        keep, _ = _count_chain_without_trailing_help_version(full_chain, full_command_apps, self)
        hier_command_indices = list(full_command_indices[:keep])
        hier_command_apps = list(full_command_apps[:keep])

        ignored: dict[str, Any] = {}

        with self.app_stack(apps_for_context):
            config: tuple[Callable, ...] = command_app.app_stack.resolve("_config") or ()
            config_chain = _canonical_command_chain(self, command_chain, recurse_parent_meta=False)
            config = tuple(partial(x, command_app, config_chain) for x in config)
            end_of_options_delimiter = self.app_stack.resolve("end_of_options_delimiter", fallback="--")

            # Assemble the resolved command's argument collection once (inside the
            # app_stack context so stack-resolved defaults apply); it powers the
            # trailing-flag restoration below, the help/version shadowing checks,
            # and the main binding pass.
            command_argument_collection = (
                _safe_assemble_argument_collection(command_app) if command_app.default_command else None
            )

            # In meta dispatch (the flat parse resolved no commands, but the
            # meta-aware parse finds subcommands the meta will forward tokens to),
            # the deepest resolved command also participates: its parameters can
            # shadow help/version flags and claim post-command tokens.
            hier_child_app: App | None = None
            if not command_chain and hier_command_indices:
                hier_child_app = hier_command_apps[-1]
            child_argument_collection = (
                _safe_assemble_argument_collection(hier_child_app)
                if hier_child_app is not None and hier_child_app.default_command
                else None
            )

            def _flag_shadowed_by_user_param(flag: str) -> bool:
                # A flag that never appears in the input can neither be
                # intercepted nor restored, so its shadow status is irrelevant;
                # skip the collection match scans on the common no-flag path.
                # (Interception/restoration match flag tokens exactly, so exact
                # membership is the right gate.)
                if flag not in tokens:
                    return False
                # A ``**kwargs`` catch-all doesn't count (see _match_explicit).
                return any(
                    collection._match_explicit(flag) is not None
                    for collection in (command_argument_collection, child_argument_collection)
                    if collection is not None
                )

            # If a removed trailing help/version "command" is actually shadowed by a
            # parameter on the resolved command (e.g. ``def sub(version: bool = False)``),
            # restore it to ``unused_tokens`` so normal binding can claim it.
            #
            # Order invariant: ``_parse_commands`` consumes command tokens
            # left-to-right and stops at the first non-command, so any token that
            # ended up in the chain originally appeared *before* every token still
            # in ``unused_tokens``. Prepending the restored flags (in original
            # order; ``removed_help_version_tokens`` was filled LIFO so we reverse)
            # therefore reproduces the input order for the suffix.
            if removed_help_version_tokens:
                restored: list[str] = []
                for flag in reversed(removed_help_version_tokens):
                    if _flag_shadowed_by_user_param(flag):
                        restored.append(flag)
                if restored:
                    unused_tokens = restored + unused_tokens

            # Special flags (help/version) get intercepted by the root app.
            # Special flags are allows to be **anywhere** in the token stream.

            # If the resolved command defines its own parameter that shadows one of the
            # auto-registered help/version flags (e.g. ``def sub(version: bool = False)``),
            # let normal binding handle that flag instead of triggering the auto-handler.
            active_help_flags = tuple(f for f in command_app.help_flags if not _flag_shadowed_by_user_param(f))
            active_version_flags = tuple(f for f in command_app.version_flags if not _flag_shadowed_by_user_param(f))

            help_flag_index = _get_flag_index(tokens, active_help_flags, end_of_options_delimiter)

            try:
                if help_flag_index is not None:
                    # Remove ALL help and version flags from both token lists.
                    # Users can provide multiple flags (e.g., "myapp --help --help --version").
                    # When help is requested, it takes priority over version, so we remove all
                    # occurrences of both flag types to prevent downstream parsing errors.
                    # Shadowed flags are removed too: normal binding never runs on this path,
                    # and a leftover shadowed flag (e.g. ``--version``) would be re-parsed by
                    # ``help_print``'s command resolution as a help/version pseudo-command.
                    flags_to_remove = set(command_app.help_flags + command_app.version_flags)  # pyright: ignore[reportOperatorIssue]
                    tokens[:] = [t for t in tokens if t not in flags_to_remove]
                    unused_tokens[:] = [t for t in unused_tokens if t not in flags_to_remove]

                    # Help flags are parsed as commands; re-parse without them to catch a mistyped command.
                    stripped_chain, stripped_apps, stripped_unused, _, _ = self._parse_commands(tokens)
                    if (
                        stripped_apps[-1].default_command is None
                        and stripped_unused
                        and not is_option_like(stripped_unused[0])
                    ):
                        # Resolved first: the typo's app may not be on the app stack.
                        error_console = command_app.error_console
                        command_chain, command_app = stripped_chain, stripped_apps[-1]
                        raise UnknownCommandError(unused_tokens=stripped_unused, console=error_console)

                    command = self.help_print
                    while meta_parent := meta_parent._meta_parent:
                        command = meta_parent.help_print
                    bound = inspect.signature(command).bind(tokens, console=command_app.console)
                    unused_tokens = []
                    argument_collection = ArgumentCollection()
                elif _get_flag_index(tokens, active_version_flags, end_of_options_delimiter) is not None:
                    command = _get_version_command(command_app)
                    while meta_parent := meta_parent._meta_parent:
                        command = _get_version_command(meta_parent)

                    bound = inspect.signature(command).bind(console=command_app.console)
                    unused_tokens = []
                    argument_collection = ArgumentCollection()
                else:
                    if command_app.default_command:
                        command = command_app.default_command
                        validate_command(command)
                        # Reuse the collection assembled for the shadowing checks;
                        # re-assemble directly only if the safe assembly swallowed a
                        # NameError, so the genuine annotation error propagates here.
                        argument_collection = (
                            command_argument_collection
                            if command_argument_collection is not None
                            else command_app.assemble_argument_collection()
                        )
                        ignored: dict[str, Any] = {
                            argument.field_info.name: resolve_annotated(argument.field_info.annotation)
                            for argument in argument_collection.filter_by(parse=False)
                        }

                        # Hierarchical token scoping applies in meta dispatch: the
                        # flat parse resolved no commands (command_app is the meta
                        # level itself) but the meta-aware parse found subcommands
                        # that this level will forward tokens to.
                        parse_mode = self.app_stack.resolve("parse_mode", fallback="fallthrough")
                        scoped: tuple[list[str], list[str], tuple[int, ...]] | None = None
                        if hier_child_app is not None:
                            if hier_child_app.default_command and child_argument_collection is None:
                                # The child's signature couldn't be assembled
                                # (unresolvable forward reference). Fall back to flat
                                # parsing so the genuine error surfaces when the
                                # forwarded tokens reach the child's own parse.
                                pass
                            else:
                                intermediate_collections: list[ArgumentCollection] = []
                                intermediate = command_app._meta_parent
                                while intermediate is not None and intermediate._meta_parent is not None:
                                    if intermediate.default_command and (
                                        collection := _safe_assemble_argument_collection(intermediate)
                                    ):
                                        intermediate_collections.append(collection)
                                    intermediate = intermediate._meta_parent
                                scoped = _scope_tokens_for_meta(
                                    argument_collection,
                                    child_argument_collection,
                                    tokens,
                                    hier_command_indices,
                                    parse_mode=parse_mode,
                                    end_of_options_delimiter=end_of_options_delimiter,
                                    intermediate_collections=intermediate_collections,
                                )

                        # A meta level's captured tokens are forwarded to
                        # another parse (``app(tokens)``); keep the
                        # end-of-options delimiter in the captured values so
                        # the downstream parse still sees the trailing tokens
                        # as protected.
                        preserve_delimiter = command_app._meta_parent is not None
                        if scoped is not None:
                            meta_kw_tokens, positional_tokens, scoped_gaps = scoped
                            bound, unused_tokens = create_bound_arguments(
                                command_app.default_command,
                                argument_collection,
                                meta_kw_tokens,
                                config,
                                end_of_options_delimiter=end_of_options_delimiter,
                                positional_tokens=positional_tokens,
                                scoped_gaps=scoped_gaps,
                                preserve_delimiter=preserve_delimiter,
                            )
                        else:
                            bound, unused_tokens = create_bound_arguments(
                                command_app.default_command,
                                argument_collection,
                                unused_tokens,
                                config,
                                end_of_options_delimiter=end_of_options_delimiter,
                                preserve_delimiter=preserve_delimiter,
                            )
                        try:
                            for validator in command_app.validator:
                                validator(**bound.arguments)
                        except (AssertionError, ValueError, TypeError) as e:
                            raise ValidationError(exception_message=e.args[0] if e.args else "", app=command_app) from e

                        try:
                            for command_group in command_app.app_stack.command_groups:
                                for validator in command_group.validator:  # pyright: ignore
                                    validator(**bound.arguments)
                        except (AssertionError, ValueError, TypeError) as e:
                            raise ValidationError(
                                exception_message=e.args[0] if e.args else "",
                                group=command_group,  # pyright: ignore
                            ) from e

                    else:
                        if unused_tokens:
                            raise UnknownCommandError(unused_tokens=unused_tokens)
                        else:
                            # Running the application with no arguments and no registered
                            # ``default_command`` will default to ``help_print``.
                            command = self.help_print
                            bound = inspect.signature(command).bind(tokens=tokens, console=command_app.console)
                            unused_tokens = []
                            argument_collection = ArgumentCollection()
                if raise_on_unused_tokens and unused_tokens:
                    for token in unused_tokens:
                        if is_option_like(token):
                            token = token.split("=")[0]
                            raise UnknownOptionError(
                                token=Token(keyword=token, source="cli"),
                                argument_collection=argument_collection,
                                parent_apps_with_collections=_build_strict_parent_info(self.app_stack),
                            )
                    raise UnusedCliTokensError(target=command, unused_tokens=unused_tokens)
            except CycloptsError as e:
                e.target = command_app.default_command
                e.app = command_app
                if command_chain:
                    e.command_chain = command_chain
                if e.console is None:
                    e.console = command_app.error_console
                # Add parent scope info to UnknownOptionError for
                # helpful "did you mean to place it after ..." hints.
                if isinstance(e, UnknownOptionError) and e.parent_apps_with_collections is None:
                    e.parent_apps_with_collections = _build_strict_parent_info(self.app_stack)
                raise

        return command, bound, unused_tokens, ignored, argument_collection

    def parse_args(
        self,
        tokens: None | str | Iterable[str] = None,
        *,
        console: Optional["Console"] = None,
        error_console: Optional["Console"] = None,
        print_error: bool | None = None,
        exit_on_error: bool | None = None,
        help_on_error: bool | None = None,
        verbose: bool | None = None,
        end_of_options_delimiter: str | None = None,
        error_formatter: Callable[["CycloptsError"], Any] | None = None,
    ) -> tuple[Callable[..., Any], inspect.BoundArguments, dict[str, Any]]:
        """Interpret arguments into a function and :class:`~inspect.BoundArguments`.

        Raises
        ------
        UnusedCliTokensError
            If any tokens remain after parsing.

        Parameters
        ----------
        tokens: None | str | Iterable[str]
            Either a string, or a list of strings to launch a command.
            Defaults to ``sys.argv[1:]``.
        console: ~rich.console.Console
            Console to print help and runtime Cyclopts errors.
            If not provided, follows the resolution order defined in :attr:`App.console`.
        error_console: ~rich.console.Console
            Console to print error messages.
            If not provided, follows the resolution order defined in :attr:`App.error_console`.
        print_error: bool | None
            Print a rich-formatted error on error.
            If :obj:`None`, inherits from :attr:`App.print_error`, eventually defaulting to :obj:`True`.
        exit_on_error: bool | None
            If there is an error parsing the CLI tokens invoke ``sys.exit(2)``.
            Otherwise, continue to raise the exception.
            If :obj:`None`, inherits from :attr:`App.exit_on_error`, eventually defaulting to :obj:`True`.
        help_on_error: bool | None
            Prints the help-page before printing an error.
            If :obj:`None`, inherits from :attr:`App.help_on_error`, eventually defaulting to :obj:`False`.
        verbose: bool | None
            Populate exception strings with more information intended for developers.
            If :obj:`None`, inherits from :attr:`App.verbose`, eventually defaulting to :obj:`False`.
        end_of_options_delimiter: str | None
            All tokens after this delimiter will be force-interpreted as positional arguments.
            If :obj:`None`, inherits from :attr:`App.end_of_options_delimiter`, eventually defaulting to POSIX-standard ``"--"``.
            Set to an empty string to disable.

        Returns
        -------
        command: Callable
            Function associated with command action.

        bound: inspect.BoundArguments
            Parsed and converted ``args`` and ``kwargs`` to be used when calling ``command``.

        ignored: dict[str, Any]
            A mapping of python-variable-name to type-hint of any parameter with annotation ``parse=False``.
            :obj:`~typing.Annotated` will be resolved.
            Intended to simplify :ref:`meta apps <Meta App>`.
        """
        if tokens is None:
            _log_framework_warning(_detect_test_framework())

        # Store overrides for nested calls
        overrides = {
            k: v
            for k, v in {
                "_console": console,
                "_error_console": error_console,
                "print_error": print_error,
                "exit_on_error": exit_on_error,
                "help_on_error": help_on_error,
                "verbose": verbose,
                "end_of_options_delimiter": end_of_options_delimiter,
                "error_formatter": error_formatter,
            }.items()
            if v is not None
        }

        with self.app_stack([], overrides=overrides):
            tokens = self._normalize_tokens(tokens)
        # Keep the invoked-command chain live across parsing *and* error handling, so
        # ``_handle_parse_error`` resolves error-reporting settings from the invoked subcommand
        # rather than the entry app (#933). Normalization runs first, in the entry-app scope, so a
        # tokenization failure is reported before any command is resolved.
        with self.app_stack(tokens, overrides=overrides):
            try:
                command, bound, _, ignored, _ = self._parse_known_args(
                    tokens,
                    raise_on_unused_tokens=True,
                )
            except CycloptsError as e:
                self._handle_parse_error(e, tokens)

        return command, bound, ignored

    def _normalize_tokens(
        self,
        tokens: None | str | Iterable[str],
        split: Callable[[str], list[str]] = shlex.split,
    ) -> list[str]:
        """Tokenize ``tokens``, reporting a failure like any other parse error.

        Must be called inside an :attr:`app_stack` context so error settings resolve.
        """
        try:
            return self._expand_argfiles(normalize_tokens(tokens, split))
        except CycloptsError as e:
            self._handle_parse_error(e, [])

    def _expand_argfiles(self, tokens: list[str]) -> list[str]:
        """Expand :attr:`argfile_prefix` tokens. Must be called inside an :attr:`app_stack` context."""
        if tokens and tokens[0] == _COMPLETE_COMMAND:
            # The shell's words may hold a half-typed ``@path``; reading it would abort completion.
            return tokens
        # Files are expanded before any command is resolved, so resolve from the entry app alone,
        # even when an enclosing ``app_stack`` already holds the invoked command chain.
        with self.app_stack([self]):
            prefix = self.app_stack.resolve("argfile_prefix")
            delimiter = self.app_stack.resolve("end_of_options_delimiter", fallback="--")
        return expand_argfiles(tokens, prefix, delimiter)

    def _handle_parse_error(self, e: CycloptsError, tokens: list[str]) -> NoReturn:
        """Print ``e`` according to the resolved error settings, then exit or re-raise it."""
        print_error = self.app_stack.resolve("print_error")
        exit_on_error = self.app_stack.resolve("exit_on_error")
        help_on_error = self.app_stack.resolve("help_on_error")
        verbose = self.app_stack.resolve("verbose")

        e.verbose = verbose if verbose is not None else False
        e.root_input_tokens = tokens
        if e.console is None:
            e.console = self.error_console
        if help_on_error if help_on_error is not None else False:
            self.help_print(tokens, console=e.console)
        if print_error if print_error is not None else True:
            resolved_error_formatter = self.app_stack.resolve("error_formatter")
            if resolved_error_formatter is not None:
                e.console.print(resolved_error_formatter(e))
            else:
                e.console.print(CycloptsPanel(e))
        if exit_on_error if exit_on_error is not None else True:
            sys.exit(2)
        raise

    def _is_nested_call(self) -> bool:
        """Check if this is a nested call (meta app pattern or same-app recursion)."""
        return len(self.app_stack.overrides_stack) > 1 or (
            self._meta is not None and len(self._meta.app_stack.overrides_stack) > 1
        )

    def __call__(
        self,
        tokens: None | str | Iterable[str] = None,
        *,
        console: Optional["Console"] = None,
        error_console: Optional["Console"] = None,
        print_error: bool | None = None,
        exit_on_error: bool | None = None,
        help_on_error: bool | None = None,
        verbose: bool | None = None,
        end_of_options_delimiter: str | None = None,
        backend: Literal["asyncio", "trio"] | None = None,
        result_action: ResultAction | None = None,
        error_formatter: Callable[["CycloptsError"], Any] | None = None,
    ) -> Any:
        """Interprets and executes a command.

        Parameters
        ----------
        tokens : None | str | Iterable[str]
            Either a string, or a list of strings to launch a command.
            Defaults to ``sys.argv[1:]``.
        console: ~rich.console.Console
            Console to print help and runtime Cyclopts errors.
            If not provided, follows the resolution order defined in :attr:`App.console`.
        error_console: ~rich.console.Console
            Console to print error messages.
            If not provided, follows the resolution order defined in :attr:`App.error_console`.
        print_error: bool | None
            Print a rich-formatted error on error.
            If :obj:`None`, inherits from :attr:`App.print_error`, eventually defaulting to :obj:`True`.
        exit_on_error: bool | None
            If there is an error parsing the CLI tokens invoke ``sys.exit(2)``.
            Otherwise, continue to raise the exception.
            If :obj:`None`, inherits from :attr:`App.exit_on_error`, eventually defaulting to :obj:`True`.
        help_on_error: bool | None
            Prints the help-page before printing an error.
            If :obj:`None`, inherits from :attr:`App.help_on_error`, eventually defaulting to :obj:`False`.
        verbose: bool | None
            Populate exception strings with more information intended for developers.
            If :obj:`None`, inherits from :attr:`App.verbose`, eventually defaulting to :obj:`False`.
        end_of_options_delimiter: str | None
            All tokens after this delimiter will be force-interpreted as positional arguments.
            If :obj:`None`, inherits from :attr:`App.end_of_options_delimiter`, eventually defaulting to POSIX-standard ``"--"``.
            Set to an empty string to disable.
        backend: Literal["asyncio", "trio"] | None
            Override the async backend to use (if an async command is invoked).
            If :obj:`None`, inherits from :attr:`App.backend`, eventually defaulting to "asyncio".
            If passing backend="trio", ensure trio is installed via the extra: `cyclopts[trio]`.
        result_action: ResultAction | None
            Controls how command return values are handled. Can be a predefined literal string
            or a custom callable that takes the result and returns a processed value.
            If :obj:`None`, inherits from :attr:`App.result_action`, eventually defaulting to "print_non_int_sys_exit".
            See :attr:`App.result_action` for available modes.

        Returns
        -------
        return_value: Any
            The value the command function returns.
        """
        if tokens is None:
            _log_framework_warning(_detect_test_framework())

        overrides = {
            k: v
            for k, v in {
                "_console": console,
                "_error_console": error_console,
                "print_error": print_error,
                "exit_on_error": exit_on_error,
                "help_on_error": help_on_error,
                "verbose": verbose,
                "backend": backend,
                "result_action": _result_action_converter(result_action),
                "end_of_options_delimiter": end_of_options_delimiter,
                "error_formatter": error_formatter,
            }.items()
            if v is not None
        }

        if self._is_nested_call():
            overrides.setdefault("result_action", "return_value")

        with self.app_stack([], overrides):
            tokens = self._normalize_tokens(tokens)

        with self.app_stack(tokens, overrides):
            command, bound, _ = self.parse_args(
                tokens,
                console=console,
                end_of_options_delimiter=end_of_options_delimiter,
            )

            resolved_backend = cast(Literal["asyncio", "trio"], self.app_stack.resolve("backend", fallback="asyncio"))
            try:
                result = _run_maybe_async_command(command, bound, resolved_backend)
                return self._handle_result_action(result)
            except KeyboardInterrupt:
                if self.suppress_keyboard_interrupt:
                    sys.exit(130)  # Use the same exit code as Python's default KeyboardInterrupt handling.
                else:
                    raise

    async def run_async(
        self,
        tokens: None | str | Iterable[str] = None,
        *,
        console: Optional["Console"] = None,
        error_console: Optional["Console"] = None,
        print_error: bool | None = None,
        exit_on_error: bool | None = None,
        help_on_error: bool | None = None,
        verbose: bool | None = None,
        end_of_options_delimiter: str | None = None,
        backend: Literal["asyncio", "trio"] | None = None,
        result_action: ResultAction | None = None,
        error_formatter: Callable[["CycloptsError"], Any] | None = None,
    ) -> Any:
        """Async equivalent of :meth:`__call__` for use within existing event loops.

        This method should be used when you're already in an async context
        (e.g., Jupyter notebooks, existing async applications) and need to
        execute a Cyclopts command without creating a new event loop.

        Parameters
        ----------
        tokens : None | str | Iterable[str]
            Either a string, or a list of strings to launch a command.
            Defaults to ``sys.argv[1:]``.
        console: ~rich.console.Console
            Console to print help and runtime Cyclopts errors.
            If not provided, follows the resolution order defined in :attr:`App.console`.
        error_console: ~rich.console.Console
            Console to print error messages.
            If not provided, follows the resolution order defined in :attr:`App.error_console`.
        print_error: bool | None
            Print a rich-formatted error on error.
            If :obj:`None`, inherits from :attr:`App.print_error`, eventually defaulting to :obj:`True`.
        exit_on_error: bool | None
            If there is an error parsing the CLI tokens invoke ``sys.exit(2)``.
            Otherwise, continue to raise the exception.
            If :obj:`None`, inherits from :attr:`App.exit_on_error`, eventually defaulting to :obj:`True`.
        help_on_error: bool | None
            Prints the help-page before printing an error.
            If :obj:`None`, inherits from :attr:`App.help_on_error`, eventually defaulting to :obj:`False`.
        verbose: bool | None
            Populate exception strings with more information intended for developers.
            If :obj:`None`, inherits from :attr:`App.verbose`, eventually defaulting to :obj:`False`.
        end_of_options_delimiter: str | None
            All tokens after this delimiter will be force-interpreted as positional arguments.
            If :obj:`None`, inherits from :attr:`App.end_of_options_delimiter`, eventually defaulting to POSIX-standard ``"--"``.
            Set to an empty string to disable.
        backend: Literal["asyncio", "trio"] | None
            Override the async backend to use (if an async command is invoked).
            If :obj:`None`, inherits from :attr:`App.backend`, eventually defaulting to "asyncio".
            If passing backend="trio", ensure trio is installed via the extra: `cyclopts[trio]`.
        result_action: ResultAction | None
            Controls how command return values are handled. Can be a predefined literal string
            or a custom callable that takes the result and returns a processed value.
            If :obj:`None`, inherits from :attr:`App.result_action`, eventually defaulting to "print_non_int_sys_exit".
            See :attr:`App.result_action` for available modes.

        Returns
        -------
        return_value: Any
            The value the command function returns.

        Examples
        --------
        .. code-block:: python

            import asyncio
            from cyclopts import App

            app = App()


            @app.command
            async def my_async_command():
                await asyncio.sleep(1)
                return "Done!"


            # In an async context (e.g., Jupyter notebook or existing async app):
            async def main():
                result = await app.run_async(["my-async-command"])
                print(result)  # Prints: Done!


            asyncio.run(main())
        """
        if tokens is None:
            _log_framework_warning(_detect_test_framework())

        overrides = {
            k: v
            for k, v in {
                "_console": console,
                "_error_console": error_console,
                "print_error": print_error,
                "exit_on_error": exit_on_error,
                "help_on_error": help_on_error,
                "verbose": verbose,
                "backend": backend,
                "result_action": _result_action_converter(result_action),
                "end_of_options_delimiter": end_of_options_delimiter,
                "error_formatter": error_formatter,
            }.items()
            if v is not None
        }

        if self._is_nested_call():
            overrides.setdefault("result_action", "return_value")

        with self.app_stack([], overrides):
            tokens = self._normalize_tokens(tokens)

        with self.app_stack(tokens, overrides):
            command, bound, _ = self.parse_args(
                tokens,
                console=console,
                end_of_options_delimiter=end_of_options_delimiter,
            )

            try:
                if inspect.iscoroutinefunction(command):
                    result = await command(*bound.args, **bound.kwargs)
                else:
                    result = command(*bound.args, **bound.kwargs)

                return self._handle_result_action(result)
            except KeyboardInterrupt:
                if self.suppress_keyboard_interrupt:
                    sys.exit(130)  # Use the same exit code as Python's default KeyboardInterrupt handling.
                else:
                    raise

    def help_print(
        self,
        tokens: Annotated[None | str | Iterable[str], Parameter(show=False)] = None,
        *,
        console: Annotated[Optional["Console"], Parameter(parse=False)] = None,
    ) -> None:
        """Print the help page.

        Parameters
        ----------
        tokens: None | str | Iterable[str]
            Tokens to interpret for traversing the application command structure.
            If not provided, defaults to ``sys.argv``.
        console: ~rich.console.Console
            Console to print help and runtime Cyclopts errors.
            If not provided, follows the resolution order defined in :attr:`App.console`.
        """
        from cyclopts.help import format_doc, format_usage
        from cyclopts.help.formatters import DefaultFormatter

        tokens = normalize_tokens(tokens)

        command_chain, apps, _ = self.parse_commands(tokens)
        executing_app = apps[-1]
        overrides = {"_console": console}
        with self.app_stack(apps, overrides=overrides):
            console = executing_app.console

            # Prepare usage
            if executing_app.usage is None:
                usage = format_usage(self, command_chain, execution_path=apps)
            elif executing_app.usage:  # i.e. skip empty-string.
                usage = executing_app.usage + "\n"
            else:
                usage = None

            # Prepare description
            help_format = executing_app.app_stack.resolve("help_format", fallback=DEFAULT_FORMAT)
            description = format_doc(executing_app, help_format)

            # Prepare panels with their associated groups
            help_panels_with_groups = self._assemble_help_panels(tokens, help_format)

            # Render prologue
            if help_prologue := executing_app.app_stack.resolve("help_prologue"):
                from cyclopts.help import InlineText

                prologue = InlineText.from_format(help_prologue, format=help_format)
                console.print(prologue)
                console.print()  # Add blank line after prologue

            # Render usage
            default_formatter = executing_app.app_stack.resolve("help_formatter", fallback=DefaultFormatter())
            if hasattr(default_formatter, "render_usage"):
                default_formatter.render_usage(console, console.options, usage)
            elif usage:
                console.print(usage)

            # Render description
            if hasattr(default_formatter, "render_description"):
                default_formatter.render_description(console, console.options, description)
            elif description:
                console.print(description)

            # Render each panel with its group's formatter (or default)
            for group, panel in help_panels_with_groups:
                formatter = group.help_formatter if group else None
                if formatter is None:
                    formatter = default_formatter
                formatter = cast("HelpFormatter", formatter)
                formatter(console, console.options, panel)

            # Render epilogue
            if help_epilogue := executing_app.app_stack.resolve("help_epilogue"):
                from cyclopts.help import InlineText

                console.print()  # Add blank line before epilogue
                epilogue = InlineText.from_format(help_epilogue, format=help_format)
                console.print(epilogue)

    def _assemble_help_panels(
        self,
        tokens: None | str | Iterable[str],
        help_format,
    ) -> list[tuple[Optional["Group"], "HelpPanel"]]:
        from rich.console import Group as RichGroup
        from rich.console import NewLine

        from cyclopts.help import (
            HelpPanel,
            InlineText,
            create_parameter_help_panel,
            format_command_entries,
        )

        command_chain, execution_path, _ = self.parse_commands(tokens)
        command_app = execution_path[-1]
        config_chain = _canonical_command_chain(self, command_chain)

        help_format = command_app.app_stack.resolve("help_format", help_format, DEFAULT_FORMAT)

        panels: dict[str, tuple[Group, HelpPanel]] = {}
        # Handle commands first; there's an off chance they may be "upgraded"
        # to an argument/parameter panel.
        for subapp in _walk_metas(command_app):
            for group, apps_with_names in groups_from_app(subapp):
                if not group.show:
                    continue

                # Fetch a group's help-panel, or create it if it does not yet exist.
                try:
                    _, command_panel = panels[group.name]
                except KeyError:
                    command_panel = HelpPanel(title=group.name, theme=group.theme, format="command")
                    panels[group.name] = (group, command_panel)

                if group.help:
                    group_help = InlineText.from_format(group.help, format=help_format, force_empty_end=True)

                    if command_panel.description:
                        command_panel.description = RichGroup(command_panel.description, NewLine(), group_help)
                    else:
                        command_panel.description = group_help

                if command_app is self and self.app_stack.overrides.get("remap_flags"):
                    # ``interactive_shell`` accepts ``help`` for ``--help`` at the root; list it that
                    # way so it sorts alongside the other commands.
                    apps_with_names = [
                        x.evolve(names=(*(n[2:] for n in x.names if subapp._is_remappable_flag(n)), *x.names))
                        for x in apps_with_names
                    ]

                # Add the command to the group's help panel.
                command_panel.entries.extend(format_command_entries(apps_with_names, format=help_format))

        # Handle Arguments/Parameters
        # We have to combine all the help-pages of the command-app and it's meta apps.
        for subapp, argument_collection in _iter_resolution_argument_collections(execution_path, parse_docstring=True):
            # Special-case: add config.Env values to Parameter(env_var=)
            from cyclopts.config._env import Env

            configs: tuple[Callable, ...] = subapp.app_stack.resolve("_config") or ()
            env_configs = tuple(x for x in configs if isinstance(x, Env) and x.show)
            for argument in argument_collection:
                if not argument.parameter.allow_config:
                    continue
                for env_config in env_configs:
                    env_var = env_config._convert_argument(config_chain, argument)
                    assert isinstance(argument.parameter.env_var, tuple)
                    argument.parameter = Parameter.combine(
                        argument.parameter,
                        Parameter(env_var=(*argument.parameter.env_var, env_var)),
                    )

            for group in argument_collection.groups:
                if not group.show:
                    continue
                group_argument_collection = argument_collection.filter_by(group=group)
                if not group_argument_collection:
                    continue

                _, existing_panel = panels.get(group.name, (None, None))
                new_panel = create_parameter_help_panel(group, group_argument_collection, help_format)

                if existing_panel:
                    # An imperfect merging process
                    existing_panel.format = "parameter"
                    new_panel.entries = new_panel.entries + existing_panel.entries  # Commands go last
                    if new_panel.description:
                        if existing_panel.description:
                            new_panel.description = RichGroup(
                                existing_panel.description, NewLine(), new_panel.description
                            )
                    else:
                        new_panel.description = existing_panel.description

                panels[group.name] = (group, new_panel)

        groups = [x[0] for x in panels.values()]
        help_panels = [x[1] for x in panels.values()]

        out = []
        sorted_groups, sorted_panels = sort_groups(groups, help_panels)
        for group, help_panel in zip(sorted_groups, sorted_panels, strict=False):
            help_panel._remove_duplicates()
            if help_panel.format == "command":
                # don't sort format == "parameter" because order may matter there!
                help_panel._sort()
            out.append((group, help_panel))
        return out

    def generate_docs(
        self,
        output_format: "DocFormat" = "markdown",
        recursive: bool = True,
        include_hidden: bool = False,
        heading_level: int = 1,
        max_heading_level: int = 6,
        flatten_commands: bool = False,
        usage_name: str | None = None,
    ) -> str:
        """Generate documentation for this CLI application.

        Parameters
        ----------
        output_format : DocFormat
            Output format for the documentation. Accepts "markdown"/"md", "html"/"htm",
            or "rst"/"rest"/"restructuredtext". Default is "markdown".
        recursive : bool
            If True, generate documentation for all subcommands recursively.
            Default is True.
        include_hidden : bool
            If True, include hidden commands/parameters in documentation.
            Default is False.
        heading_level : int
            Starting heading level for the main application title.
            Default is 1 (single # for markdown, = for RST).
        max_heading_level : int
            Maximum heading level to use. Headings deeper than this will be capped
            at this level. Standard Markdown and HTML support levels 1-6.
            Default is 6.
        flatten_commands : bool
            If True, generate all commands at the same heading level instead of nested.
            Default is False.
        usage_name : str | None
            Optional replacement for the root app name shown in ``Usage:`` lines
            of the generated documentation. Useful when the runtime invocation
            differs from the app's configured name — for example, an app named
            ``"cli"`` that is typically invoked as ``uv run cli``. Only the
            ``Usage:`` lines change; document titles, section headings, and
            table-of-contents anchors continue to use ``app.name[0]``.
            Default is None (use ``app.name[0]``).

        Returns
        -------
        str
            The generated documentation.

        Raises
        ------
        ValueError
            If an unsupported output format is specified.

        Examples
        --------
        >>> app = App(name="myapp", help="My CLI Application")
        >>> docs = app.generate_docs()  # Generate markdown as string
        >>> html_docs = app.generate_docs(output_format="html")  # Generate HTML
        >>> rst_docs = app.generate_docs(output_format="rst")  # Generate RST
        >>> # To write to file, caller can do:
        >>> # Path("docs/cli.md").write_text(docs)
        >>> # Override the invocation shown in Usage: lines (e.g., uv run cli)
        >>> docs = app.generate_docs(usage_name="uv run cli")
        """
        from cyclopts.docs import (
            generate_markdown_docs,
            generate_rst_docs,
            normalize_format,
        )
        from cyclopts.docs.html import generate_html_docs

        output_format = normalize_format(output_format)

        if output_format == "markdown":
            doc = generate_markdown_docs(
                self,
                recursive=recursive,
                include_hidden=include_hidden,
                heading_level=heading_level,
                max_heading_level=max_heading_level,
                flatten_commands=flatten_commands,
                usage_name=usage_name,
            )
        elif output_format == "html":
            doc = generate_html_docs(
                self,
                recursive=recursive,
                include_hidden=include_hidden,
                heading_level=heading_level,
                max_heading_level=max_heading_level,
                flatten_commands=flatten_commands,
                usage_name=usage_name,
            )
        elif output_format == "rst":
            doc = generate_rst_docs(
                self,
                recursive=recursive,
                include_hidden=include_hidden,
                heading_level=heading_level,
                max_heading_level=max_heading_level,
                flatten_commands=flatten_commands,
                no_root_title=False,  # Default to False for direct API usage
                usage_name=usage_name,
            )

        return doc

    def command_tree(
        self,
        *,
        description: bool = True,
        include_hidden: bool = False,
        max_depth: int | None = None,
    ) -> "Tree":
        """Build a :class:`rich.tree.Tree` of this application's command hierarchy.

        The returned tree is a Rich renderable; print it with
        ``console.print(app.command_tree())`` or embed it within other Rich
        output. Hidden commands and built-in help/version flags are excluded by
        default.

        Parameters
        ----------
        description : bool
            Show each command's short description (from its docstring) next to
            its name. Default is True.
        include_hidden : bool
            Include hidden commands (``show=False``). Default is False.
        max_depth : int | None
            Maximum subcommand depth to display. ``None`` (default) shows all
            levels; ``1`` shows only top-level commands.

        Returns
        -------
        rich.tree.Tree
            A renderable tree of the command hierarchy.

        Examples
        --------
        >>> from rich.console import Console
        >>> app = App(name="myapp")
        >>> Console().print(app.command_tree())  # doctest: +SKIP
        """
        from rich.text import Text
        from rich.tree import Tree

        from cyclopts.docs.base import iterate_commands
        from cyclopts.help.help import docstring_parse

        def short_description(subapp: "App") -> str:
            try:
                return docstring_parse(subapp.help, "restructuredtext").short_description or ""
            except Exception:
                return ""

        def node_label(name: str, subapp: "App") -> Text:
            label = Text(name)
            if description:
                short = short_description(subapp)
                if short:
                    label.append("  ")
                    label.append(short, style="dim")
            return label

        def build(node, subapp: "App", depth: int) -> None:
            if max_depth is not None and depth > max_depth:
                return
            # resolve_lazy=True so the tree shows the complete hierarchy; lazy
            # commands left unresolved would be silently omitted entirely.
            for name, child in iterate_commands(subapp, include_hidden=include_hidden, resolve_lazy=True):
                branch = node.add(node_label(name, child))
                build(branch, child, depth + 1)

        tree = Tree(node_label(self.name[0], self))
        build(tree, self, 1)
        return tree

    def _run_complete(self, words: Iterable[str]) -> None:
        r"""Handle the reserved ``__complete`` command: print the engine's candidates as tab-delimited records.

        Errors are swallowed (a broken completer must never surface a traceback
        into the shell); ``CYCLOPTS_COMPLETION_DEBUG`` reveals them on stderr.

        Wire protocol (kept forward-compatible so a later cyclopts can extend it
        without breaking an already-installed completion script):

        * Each candidate is one line: ``value<TAB>description``. Generated scripts
          read only these two fields and ignore any further ``<TAB>``-delimited
          fields, which are reserved for future per-candidate metadata (e.g. a
          no-space hint or a display style), mirroring carapace's tab records.
        * A line whose first character is ``\x1f`` (ASCII Unit Separator) is a
          reserved *global* control-directive channel; generated scripts skip it.
        * The first directive, ``\x1fbegin``, opens the record stream: readers
          discard anything before it, so a program that prints during import (a
          banner, a chatty dependency) can't pollute the candidates.

        To keep those field/line delimiters unambiguous, tabs and newlines in the
        value and description are flattened to spaces, and a leading ``\x1f`` is
        stripped, so completer-supplied data can never forge a field or directive.

        *Full* mode, requested by setting ``CYCLOPTS_COMPLETION_WORDS`` (which then
        supplies the words, see :data:`~cyclopts.completion._engine.COMPLETION_WORDS_ENV_VAR`),
        serves the PowerShell script's completer-backed slots. Its records also
        cover command names, option names, and static choices for that slot,
        already filtered (case-insensitively) by the typed prefix. Two directives may precede the records:
        ``\x1fprefix<TAB><text>`` (completing an ``=``-form value: insert ``<text>``,
        e.g. ``--opt=``, before every candidate) and ``\x1ffiles`` (add the
        shell's own path completions).
        """
        from cyclopts.completion._engine import (
            COMPLETION_WORDS_ENV_VAR,
            FullCompletions,
            completion_debug_enabled,
            compute_completions,
            compute_full_completions,
            stdout_to_stderr,
        )

        def sanitize(text: str) -> str:
            return text.replace("\t", " ").replace("\n", " ").replace("\r", " ").lstrip("\x1f")

        full_words = os.environ.pop(COMPLETION_WORDS_ENV_VAR, None)
        if full_words is not None:
            words = full_words.split("\x1f")[:-1]
        full: FullCompletions | None = None

        # Leading newline: import-time output that ended without one would
        # otherwise glue onto the marker and hide it from the shell readers.
        print("\n\x1fbegin")
        try:
            # Completers are user code; anything they (or their subprocesses) print
            # must not be parsed as a record.
            with stdout_to_stderr():
                if full_words is None:
                    completions = compute_completions(self, list(words))
                else:
                    full = compute_full_completions(self, list(words))
                    completions = full.candidates
        except Exception:
            if completion_debug_enabled():
                import traceback

                traceback.print_exc()
            return None
        if full is not None:
            if full.prefix:
                print(f"\x1fprefix\t{sanitize(full.prefix)}")
            if full.files:
                print("\x1ffiles")
        for completion in completions:
            value = sanitize(completion.value)
            help = sanitize(completion.help)
            if help:
                print(f"{value}\t{help}")
            else:
                print(value)
        return None

    def generate_completion(
        self,
        *,
        prog_name: str | None = None,
        shell: Literal["zsh", "bash", "fish", "powershell"] | None = None,
    ) -> str:
        """Generate shell completion script for this application.

        Parameters
        ----------
        prog_name : str | None
            Program name for completion. If None, uses first name from app.name.
        shell : Literal["zsh", "bash", "fish", "powershell"] | None
            Shell type. If None, automatically detects current shell.
            Supported shells: "zsh", "bash", "fish", "powershell".

        Returns
        -------
        str
            Complete shell completion script.

        Examples
        --------
        Auto-detect shell and generate completion:

        >>> app = App(name="myapp")
        >>> script = app.generate_completion()
        >>> Path("_myapp").write_text(script)

        Explicitly specify shell type:

        >>> script = app.generate_completion(shell="zsh")

        Raises
        ------
        ValueError
            If app has no name or shell type is unsupported.
        ShellDetectionError
            If shell is None and auto-detection fails.
        """
        # A meta app forwards its tokens to the root app, so ``app.meta`` and
        # ``app`` describe the same command line; always generate from the root
        # (the runtime ``__complete`` engine resolves from there too).
        app = self
        while app._meta_parent is not None:
            app = app._meta_parent

        if prog_name is None:
            if not app.name:
                raise ValueError("App must have a name to generate completion script")
            prog_name = app.name[0] if isinstance(app.name, tuple) else app.name

        if shell is None:
            from cyclopts.completion import detect_shell

            shell = detect_shell()

        if shell == "zsh":
            from cyclopts.completion.zsh import generate_completion_script

            return generate_completion_script(app, prog_name)
        elif shell == "bash":
            from cyclopts.completion.bash import generate_completion_script

            return generate_completion_script(app, prog_name)
        elif shell == "fish":
            from cyclopts.completion.fish import generate_completion_script

            return generate_completion_script(app, prog_name)
        elif shell == "powershell":
            from cyclopts.completion.powershell import generate_completion_script

            return generate_completion_script(app, prog_name)
        else:
            raise ValueError(f"Unsupported shell: {shell}")

    def install_completion(
        self,
        *,
        shell: Literal["zsh", "bash", "fish", "powershell"] | None = None,
        output: Path | None = None,
        add_to_startup: bool = True,
    ) -> Path:
        """Install shell completion script to appropriate location.

        Generates and writes the completion script to a shell-specific location.

        Parameters
        ----------
        shell : Literal["zsh", "bash", "fish", "powershell"] | None
            Shell type for completion. If not specified, attempts to auto-detect current shell.
        output : Path | None
            Output path for the completion script. If not specified, uses shell-specific default:
            - zsh: ~/.zsh/completions/_cyclopts_<prog_name> (or $ZSH_CUSTOM/completions/_cyclopts_<prog_name> with oh-my-zsh)
            - bash: ~/.local/share/bash-completion/completions/<prog_name>
            - fish: ~/.config/fish/completions/<prog_name>.fish
            - powershell: Completions/<prog_name>.ps1 next to the PowerShell profile
        add_to_startup : bool
            If True (default), adds source line to shell RC file to ensure completion is loaded.
            For PowerShell, this is the current user's all-hosts profile (``$PROFILE.CurrentUserAllHosts``).
            Set to False if completions are already configured to auto-load.

        Returns
        -------
        Path
            Path where the completion script was installed.

        Examples
        --------
        Auto-detect shell and install:

        >>> app = App(name="myapp")
        >>> path = app.install_completion()

        Install for specific shell:

        >>> path = app.install_completion(shell="zsh")

        Install to custom path:

        >>> path = app.install_completion(output=Path("/custom/path"))

        Install without modifying RC files:

        >>> path = app.install_completion(shell="bash", add_to_startup=False)

        Raises
        ------
        ShellDetectionError
            If shell is None and auto-detection fails.
        ValueError
            If shell type is unsupported.
        """
        from cyclopts.completion.detect import detect_shell

        if shell is None:
            shell = detect_shell()

        from cyclopts.completion.install import add_to_rc_file, get_default_completion_path

        script_content = self.generate_completion(shell=shell)

        if output is None:
            output = get_default_completion_path(shell, self.name[0])
        output = output.absolute()

        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(script_content)

        # Fish does not need any startup script changes.
        if add_to_startup and shell in ("bash", "zsh", "powershell"):
            add_to_rc_file(output, self.name[0], shell)

        return output

    def register_install_completion_command(
        self,
        name: str | Iterable[str] = "--install-completion",
        add_to_startup: bool = True,
        **kwargs,
    ) -> None:
        """Register a command for installing shell completion.

        This is a convenience method that creates a command which calls
        :meth:`install_completion`. For more control over the command
        implementation, users can manually define their own command.

        Parameters
        ----------
        name : str | Iterable[str]
            Command name(s) for the install completion command.
            Defaults to "--install-completion".
        add_to_startup : bool
            If True (default), adds source line to shell RC file to ensure completion is loaded.
            Set to False if completions are already configured to auto-load.
        **kwargs
            Additional keyword arguments to pass to :meth:`command`.
            Can be used to customize the command registration (e.g., `help`, `group`, `help_flags`, `version_flags`).

        Examples
        --------
        Register install-completion command:

        >>> app = App(name="myapp")
        >>> app.register_install_completion_command()
        >>> app()  # Now responds to: myapp --install-completion

        Use a custom command name:

        >>> app.register_install_completion_command(name="--setup-completion")

        Customize help text:

        >>> app.register_install_completion_command(help="Install shell completion for myapp.")

        Customize command registration:

        >>> app.register_install_completion_command(group="Setup", help_flags=[])

        Install without modifying RC files:

        >>> app.register_install_completion_command(add_to_startup=False)

        See Also
        --------
        install_completion : The underlying method that performs the installation.
        """
        from cyclopts.completion.install import create_install_completion_command

        command_fn = create_install_completion_command(self.install_completion, add_to_startup)
        self.command(command_fn, name=name, **kwargs)

    def interactive_shell(
        self,
        prompt: str = "$ ",
        *,
        quit: None | str | Iterable[str] = None,
        dispatcher: Dispatcher | None = None,
        console: "Console | None" = None,
        exit_on_error: bool = False,
        result_action: ResultAction | None = None,
        error_console: "Console | None" = None,
        intro: str | None = None,
        history: bool | str | Path = False,
        remap_flags: bool = True,
        **kwargs,
    ) -> None:
        """Create a blocking, interactive shell.

        All registered commands can be executed in the shell.
        Ctrl-C clears a partially typed line; on an empty line it exits the shell.
        Ctrl-C during a command returns to the prompt unless
        :attr:`App.suppress_keyboard_interrupt` is :obj:`False`.
        Lines are split into tokens like in a POSIX shell, except that a backslash is an
        ordinary character on Windows, where it is the path separator.

        Parameters
        ----------
        prompt: str
            Shell prompt. Defaults to ``"$ "``.
        quit: str | Iterable[str]
            String or list of strings that will cause the shell to exit and this method to return.
            Defaults to ``["q", "quit", "exit"]``. A registered command with the same name takes precedence.
        dispatcher: Dispatcher | None
            Optional function that subsequently invokes the command.
            The ``dispatcher`` function must have signature:

            .. code-block:: python

                def dispatcher(command: Callable, bound: inspect.BoundArguments, ignored: dict[str, Any]) -> Any:
                    return command(*bound.args, **bound.kwargs)

            The default dispatcher additionally runs ``async`` commands using the
            resolved :attr:`App.backend` (defaulting to ``"asyncio"``), mirroring
            :meth:`App.__call__`. A custom ``dispatcher`` is responsible for handling
            async commands itself (e.g. via :func:`asyncio.run`).
        console: Console | None
            Rich Console to use for output. If :obj:`None`, uses :attr:`App.console`.
        exit_on_error: bool
            Whether to call ``sys.exit`` on parsing errors. Defaults to :obj:`False`.
        result_action: ResultAction | None
            How to handle command return values in the interactive shell.
            Defaults to ``"print_non_int_return_int_as_exit_code"`` which prints non-int results
            and returns int/bool as exit codes without calling sys.exit.
            If :obj:`None`, inherits from :attr:`App.result_action`.
        error_console: Console | None
            Rich Console to use for error messages and tracebacks. If :obj:`None`, uses :attr:`App.error_console`.
        intro: str | None
            Banner printed once when the shell starts; supports Rich markup
            (e.g. ``"[bold]Welcome[/bold]"``). :obj:`None` uses a default banner;
            an empty string prints nothing.
        history: bool | str | Path
            Persist ``readline`` history across sessions. A path (``~`` expanded) loads history
            from that file on entry and saves it on exit; :obj:`True` uses ``~/.<app_name>_history``.
            The file (and parent directories) is created if missing; read/write errors are ignored.
            Defaults to :obj:`False` (no persistence).
        remap_flags: bool
            Treat a bare long-flag word typed as the first token as that flag, so ``help`` and
            ``version`` behave like ``--help`` and ``--version``, and list them that way in the
            root help screen. Only the root is affected (``foo help`` is not remapped); short
            flags are not remapped. The word is left alone if it names a registered command or a
            parameter of the default command declares the flag itself. Defaults to :obj:`True`.
        `**kwargs`
            Get passed along to :meth:`parse_args`.
        """
        try:
            # Makes arrow keys and history work. Imported here rather than at module level
            # because ``readline`` alters ``input()`` process-wide and costs startup time;
            # programs that never open a shell should not pay for it.
            import readline
        except ImportError:  # pragma: no cover
            readline = None

        from cyclopts._edit import _split_command

        if quit is None:
            quit = ["q", "quit", "exit"]
        if isinstance(quit, str):
            quit = [quit]

        def default_dispatcher(command, bound, _):
            resolved_backend = cast(Literal["asyncio", "trio"], self.app_stack.resolve("backend", fallback="asyncio"))
            return _run_maybe_async_command(command, bound, resolved_backend)

        if dispatcher is None:
            dispatcher = default_dispatcher

        overrides = {}
        if result_action is not None:
            overrides["result_action"] = _result_action_converter(result_action)
        if console is not None:
            overrides["_console"] = console
        if error_console is not None:
            overrides["_error_console"] = error_console
        if kwargs.get("end_of_options_delimiter") is not None:
            overrides["end_of_options_delimiter"] = kwargs["end_of_options_delimiter"]
        overrides["exit_on_error"] = exit_on_error
        overrides["remap_flags"] = remap_flags

        # libedit (macOS) keeps reporting the previous line from ``get_line_buffer`` until
        # new text is typed, so an interrupted buffer equal to the last seen line means the
        # line was actually empty. GNU readline reports "" directly.
        previous_line = ""
        if history is True:
            history_path = Path.home() / f".{Path(self.name[0]).name}_history"
        elif history:
            history_path = Path(history).expanduser()
        else:
            history_path = None
        if readline and history_path:
            # History is process-global; start from the file alone so re-entering the shell
            # doesn't duplicate entries and unrelated ``input()`` calls don't leak in.
            readline.clear_history()  # pyright: ignore[reportAttributeAccessIssue]
            # libedit raises PermissionError (not FileNotFoundError) on its own header-only files.
            with suppress(OSError):
                readline.read_history_file(history_path)  # pyright: ignore[reportAttributeAccessIssue]
        if readline:
            from cyclopts.completion._readline import readline_completion

            completion = readline_completion(self, readline)
        else:
            completion = nullcontext()
        try:
            with completion, self.app_stack([], overrides):
                if intro is None:
                    intro = DEFAULT_SHELL_INTRO
                if intro:
                    self.console.print(intro, highlight=False)
                while True:
                    try:
                        user_input = input(prompt)
                    except EOFError:  # pragma: no cover
                        break
                    except KeyboardInterrupt:
                        print()
                        # typeshed guards ``get_line_buffer`` behind ``sys.platform != "win32"``;
                        # ``readline`` is ``None`` on Windows anyway, so this branch never runs there.
                        line_buffer = readline.get_line_buffer() if readline else ""  # pyright: ignore[reportAttributeAccessIssue]
                        if line_buffer in ("", previous_line):
                            break
                        previous_line = line_buffer
                        continue
                    previous_line = user_input + "\n"

                    try:
                        tokens = self._normalize_tokens(user_input, _split_command)
                    except CycloptsError:
                        # ``_normalize_tokens`` already reported the error (respecting
                        # ``exit_on_error``); keep the shell running.
                        continue
                    if not tokens:
                        continue
                    if tokens[0] in quit and tokens[0] not in _combined_meta_command_mapping(self):
                        break

                    # Keep the exception handlers inside the token ``app_stack`` context so that
                    # context-sensitive settings (e.g. ``error_console``) resolve from the invoked
                    # subcommand rather than the root app.
                    with self.app_stack(tokens):
                        try:
                            if remap_flags:
                                tokens = self._remap_bare_flags(tokens)
                            command, bound, ignored = self.parse_args(tokens, **kwargs)
                            result = dispatcher(command, bound, ignored)
                            self._handle_result_action(result, fallback="print_non_int_return_int_as_exit_code")
                        except CycloptsError:
                            # Upstream ``parse_args`` already printed the error
                            pass
                        except KeyboardInterrupt:
                            if not self.suppress_keyboard_interrupt:
                                raise
                            print()
                        except Exception:
                            import traceback

                            self.error_console.print(
                                traceback.format_exc(), markup=False, highlight=False, soft_wrap=True
                            )
        finally:
            if readline and history_path:
                # An unwritable history location must not turn a clean exit into a traceback.
                with suppress(OSError):
                    history_path.parent.mkdir(parents=True, exist_ok=True)
                    readline.write_history_file(history_path)  # pyright: ignore[reportAttributeAccessIssue]

    def _remap_bare_flags(self, tokens: list[str]) -> list[str]:
        """Rewrite a leading bare long-flag word into the flag (``help`` -> ``--help``)."""
        flag = "--" + tokens[0]
        return [flag, *tokens[1:]] if self._is_remappable_flag(flag) else tokens

    def _is_remappable_flag(self, flag: str) -> bool:
        """Whether ``remap_flags`` maps the dashless form of ``flag`` (``help`` for ``--help``) onto it for this app."""
        if not flag.startswith("--") or flag not in (*self.help_flags, *self.version_flags):
            return False
        if flag[2:] in _combined_meta_command_mapping(self):
            return False
        if self.default_command:
            collection = _safe_assemble_argument_collection(self)
            if collection is not None and collection._match_explicit(flag) is not None:
                return False
        return True

    def _handle_result_action(self, result: Any, fallback: ResultAction = "print_non_int_sys_exit") -> Any:
        """Handle command result based on result_action.

        Parameters
        ----------
        result : Any
            The command's return value.
        fallback : ResultAction
            The fallback result_action if none is configured. Defaults to "print_non_int_sys_exit".

        Returns
        -------
        Any
            Processed result based on action (may call sys.exit() and not return).
        """
        from cyclopts._result_action import handle_result_action

        action = cast(
            ResultAction,
            self.app_stack.resolve("result_action", fallback=fallback),
        )

        return handle_result_action(result, action, lambda x: self.console.print(x))

    def update(self, app: "App"):
        """Copy over all commands from another :class:`App`.

        Commands from the meta app will **not** be copied over.

        Parameters
        ----------
        app: cyclopts.App
            All commands from this application will be copied over.
        """
        self._commands.update(app._commands)

    def __repr__(self):
        """Only shows non-default values."""
        non_defaults = {}
        for a in self.__attrs_attrs__:  # pyright: ignore[reportAttributeAccessIssue]
            if not a.init:
                continue
            v = getattr(self, a.name)
            # Compare types first because of some weird attribute issues.
            if type(v) != type(a.default) or v != a.default:  # noqa: E721
                non_defaults[a.alias] = v

        signature = ", ".join(f"{k}={v!r}" for k, v in non_defaults.items())
        return f"{type(self).__name__}({signature})"


def _get_flag_index(tokens, flags, end_of_options_delimiter) -> int | None:
    """Index of the first of ``flags`` in ``tokens``, ignoring tokens at/after the end-of-options delimiter."""
    delimiter_index = None
    if end_of_options_delimiter:
        with suppress(ValueError):
            delimiter_index = tokens.index(end_of_options_delimiter)

    for flag in flags:
        with suppress(ValueError):
            index = tokens.index(flag)
            if delimiter_index is None or index < delimiter_index:
                break
    else:
        index = None

    return index


class TestFramework(StrEnum):
    UNKNOWN = ""
    PYTEST = "pytest"


@lru_cache
def _detect_test_framework() -> TestFramework:
    """Detects if we are currently being ran in a test framework.

    Returns
    -------
    TestFramework
        Name of the testing framework. Returns an empty string if not testing
        framework discovered.
    """
    # Check if pytest is in sys.modules; PYTEST_VERSION can be set if
    # a cyclopts script is invoked via subprocess within a pytest unit-test.
    if "pytest" in sys.modules and os.environ.get("PYTEST_VERSION") is not None:
        # "PYTEST_VERSION" is set as of pytest v8.2.0 (Apr 27, 2024)
        return TestFramework.PYTEST
    else:
        return TestFramework.UNKNOWN


@lru_cache  # Prevent logging of multiple warnings
def _log_framework_warning(framework: TestFramework) -> None:
    """Log a warning message for a given testing framework.

    Intended to catch developers invoking their app during unit-tests
    without providing commands and erroneously reading from :obj:`sys.argv`.

    TO ONLY BE CALLED WITHIN A CYCLOPTS.APP METHOD.
    """
    if framework == TestFramework.UNKNOWN:
        return
    import warnings

    for elem in inspect.stack():
        frame = elem.frame
        f_back = frame.f_back
        calling_module = inspect.getmodule(f_back)
        if calling_module is None or f_back is None:
            continue
        calling_module_name = calling_module.__name__.split(".")[0]
        if calling_module_name == "cyclopts":
            continue

        # The "self" is within the Cyclopts codebase App.ANY_METHOD_HERE,
        # so this is a safe lookup. Skip if self doesn't exist (e.g., standalone functions).
        if "self" not in frame.f_locals:
            continue
        called_cyclopts_app_instance = frame.f_locals["self"]
        # Find the variable name in the previous frame that references this object
        candidate_variables = {**f_back.f_globals, **f_back.f_locals}
        matched_app_variables = []
        for var_name, var_instance in candidate_variables.items():
            if var_instance is called_cyclopts_app_instance:
                matched_app_variables.append(var_name)
        if len(matched_app_variables) != 1:
            # We could not determine the exact variable name; just call it app
            var_name = "app"
        else:
            var_name = matched_app_variables[0]

        message = f'Cyclopts application invoked without tokens under unit-test framework "{framework.value}". Did you mean "{var_name}([])"?'
        warnings.warn(UserWarning(message), stacklevel=3)
        break
