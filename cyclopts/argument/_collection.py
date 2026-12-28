"""ArgumentCollection class and related functionality."""

import copy as copy_module
import inspect
import itertools
from collections.abc import Callable, Iterable, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any, Self, SupportsIndex, TypeVar, get_args, overload

if TYPE_CHECKING:
    from cyclopts.core import App

from cyclopts.annotations import get_hint_name, is_typeddict, is_union, is_unpack, resolve, resolve_unpack
from cyclopts.exceptions import (
    CoercionError,
    CycloptsError,
    UnknownOptionError,
)
from cyclopts.field_info import (
    FieldInfo,
    signature_parameters,
)
from cyclopts.group import Group
from cyclopts.parameter import Parameter
from cyclopts.token import Token
from cyclopts.utils import UNSET, is_builtin, is_iterable

from ._argument import Argument
from .utils import (
    KIND_PARENT_CHILD_REASSIGNMENT,
    PARAMETER_SUBKEY_BLOCKER,
    extract_docstring_help,
    generate_short_alias,
    is_short_alias_eligible,
    reserve_explicit_shorts,
    resolve_field_names,
    resolve_parameter_name,
    to_cli_option_name,
    walk_leaves,
)

T = TypeVar("T")


class ArgumentCollection(list[Argument]):
    """A list-like container for :class:`Argument`."""

    def __init__(self, *args):
        super().__init__(*args)

    def copy(self, *, reset_tokens: bool = False) -> Self:
        """Returns a copy of the :class:`ArgumentCollection`.

        Parameters
        ----------
        reset_tokens: bool
            If ``True``, each :class:`Argument` is shallow-copied and given
            a fresh empty ``tokens`` list. All other fields (``field_info``,
            ``parameter``, lookup tables, etc.) are shared with the original.
            This is useful for running a parse pass without mutating the
            original collection.

            If ``False`` (default), returns a shallow copy where the same
            :class:`Argument` objects are shared.
        """
        if reset_tokens:
            ac = type(self)()
            for arg in self:
                arg_copy = copy_module.copy(arg)
                arg_copy.tokens = []
                ac.append(arg_copy)
        else:
            ac = type(self)(self)
        return ac

    @overload
    def __getitem__(self, term: SupportsIndex, /) -> Argument: ...
    @overload
    def __getitem__(self, term: slice, /) -> list[Argument]: ...
    @overload
    def __getitem__(self, term: str, /) -> Argument: ...
    def __getitem__(
        self,
        term: str | SupportsIndex | slice,
    ) -> Argument | list[Argument]:
        if isinstance(term, (SupportsIndex, slice)):
            return super().__getitem__(term)

        return self.get(term)

    def __contains__(self, item: object, /) -> bool:
        """Check if an argument or argument name exists in the collection.

        Parameters
        ----------
        item : Argument | str
            Either an Argument object or a string name/alias to search for.

        Returns
        -------
        bool
            True if the item is in the collection.

        Examples
        --------
        >>> argument_collection = ArgumentCollection(
        ...     [
        ...         Argument(parameter=Parameter(name="--foo")),
        ...         Argument(parameter=Parameter(name=("--bar", "-b"))),
        ...     ]
        ... )
        >>> "--foo" in argument_collection
        True
        >>> "-b" in argument_collection  # Alias matching
        True
        >>> "--baz" in argument_collection
        False
        """
        if isinstance(item, str):
            try:
                self[item]
                return True
            except KeyError:
                return False
        else:
            return super().__contains__(item)

    @overload
    def get(
        self,
        term: str | int,
        default: type[UNSET] = ...,
        *,
        transform: Callable[[str], str] | None = None,
        delimiter: str = ".",
    ) -> Argument: ...
    @overload
    def get(
        self,
        term: str | int,
        default: T,
        *,
        transform: Callable[[str], str] | None = None,
        delimiter: str = ".",
    ) -> Argument | T: ...
    def get(
        self,
        term: str | int,
        default: Any = UNSET,
        *,
        transform: Callable[[str], str] | None = None,
        delimiter: str = ".",
    ) -> Argument | Any:
        """Get an :class:`Argument` by name or index.

        This is a convenience wrapper around :meth:`match` that returns just
        the :class:`Argument` object instead of a tuple.

        Parameters
        ----------
        term : str | int
            Either a string keyword or an integer positional index.
        default : Any
            Default value to return if term not found. If :data:`~cyclopts.utils.UNSET` (default),
            will raise :exc:`KeyError`/:exc:`IndexError`.
        transform : Callable[[str], str] | None
            Optional function to transform string terms before matching.
        delimiter : str
            Delimiter for nested field access.

        Returns
        -------
        Argument | None
            The matched :class:`Argument`, or ``default`` if provided and not found.

        Raises
        ------
        :exc:`KeyError`
            If ``term`` is a string and not found (when ``default`` is :data:`~cyclopts.utils.UNSET`).
        :exc:`IndexError`
            If ``term`` is an int and is out-of-range (when ``default`` is :data:`~cyclopts.utils.UNSET`).

        See Also
        --------
        :meth:`match` : Returns a tuple of (:class:`Argument`, keys, value) with more detailed information.
        """
        try:
            argument, _, _ = self.match(term, transform=transform, delimiter=delimiter)
            return argument
        except ValueError:
            if default is UNSET:
                if isinstance(term, str):
                    raise KeyError(f"No such Argument: {term}") from None
                else:
                    raise IndexError(f"Argument index {term} out of range") from None
            return default

    def match(
        self,
        term: str | int,
        *,
        transform: Callable[[str], str] | None = None,
        delimiter: str = ".",
    ) -> tuple[Argument, tuple[str, ...], Any]:
        """Matches CLI keyword or index to their :class:`Argument`.

        Parameters
        ----------
        term: str | int
            One of:

            * :obj:`str` keyword like ``"--foo"`` or ``"-f"`` or ``"--foo.bar.baz"``.

            * :obj:`int` global positional index.

        Raises
        ------
        ValueError
            If the provided ``term`` doesn't match.

        Returns
        -------
        Argument
            Matched :class:`Argument`.
        tuple[str, ...]
            Python keys into :class:`Argument`. Non-empty iff :class:`Argument` accepts keys.
        Any
            Implicit value (if a flag). :obj:`~.UNSET` otherwise.
        """
        best_match_argument, best_match_keys, best_implicit_value = None, None, UNSET
        for argument in self:
            try:
                match_keys, implicit_value = argument.match(term, transform=transform, delimiter=delimiter)
            except ValueError:
                continue
            if best_match_keys is None or len(match_keys) < len(best_match_keys):
                best_match_keys = match_keys
                best_match_argument = argument
                best_implicit_value = implicit_value
            if not match_keys:
                break

        if best_match_argument is None or best_match_keys is None:
            raise ValueError(f"No Argument matches {term!r}")

        return best_match_argument, best_match_keys, best_implicit_value

    def _match_explicit(self, term: str) -> "Argument | None":
        """Match ``term`` against explicitly-declared parameters.

        Like :meth:`match`, but returns ``None`` instead of raising when there
        is no match, and does not count a ``**kwargs`` (VAR_KEYWORD) catch-all
        as a match — a catch-all matches ANY keyword, which is not evidence
        that the option was explicitly declared.
        """
        try:
            argument, _, _ = self.match(term)
        except ValueError:
            return None
        if argument.field_info.kind is argument.field_info.VAR_KEYWORD:
            return None
        return argument

    def _set_marks(self, val: bool):
        for argument in self:
            argument._marked = val

    def _convert(self):
        """Convert and validate all elements."""
        self._set_marks(False)
        for argument in sorted(self, key=lambda x: x.keys):
            if argument._marked:
                continue
            argument.convert_and_validate()

    @classmethod
    def _from_type(
        cls,
        field_info,
        keys: tuple[str, ...],
        *default_parameters: Parameter | None,
        group_lookup: dict[str, Group],
        group_arguments: Group,
        group_parameters: Group,
        parse_docstring: bool = True,
        docstring_lookup: dict[tuple[str, ...], Parameter] | None = None,
        positional_index: int | None = None,
        used_short_aliases: set[str] | None = None,
        pending_short_aliases: list["Argument"] | None = None,
        _resolve_groups: bool = True,
        _ancestor_hints: tuple[Any, ...] = (),
        _group_parameters: dict[int, Parameter] | None = None,
    ):
        from cyclopts.parameter import get_parameters

        out = cls()

        if docstring_lookup is None:
            docstring_lookup = {}

        cyclopts_parameters_no_group = []

        hint = field_info.hint
        # ``get_parameters`` resolves Annotated/NewType/type-aliases (including those nested
        # inside an ``Optional``, which ``resolve`` does not recurse into) while preserving Optional.
        hint, hint_parameters = get_parameters(hint)
        hint = resolve(hint, optional=False)  # Strip any remaining Annotated/Required, keep Optional
        cyclopts_parameters_no_group.extend(hint_parameters)

        if not keys:
            if field_info.kind is field_info.VAR_KEYWORD:
                if is_unpack(hint):
                    # PEP 692: ``**kwargs: Unpack[SomeTypedDict]`` — the TypedDict
                    # defines the schema, so unwrap and let the TypedDict-expansion
                    # machinery promote its fields to top-level CLI options.
                    hint = resolve_unpack(hint)
                    if not is_typeddict(hint):
                        raise TypeError(
                            f"`**{field_info.name}: Unpack[{get_hint_name(hint)}]` — PEP 692 "
                            f"requires the Unpack target to be a TypedDict."
                        )
                else:
                    hint = dict[str, hint]
            elif field_info.kind is field_info.VAR_POSITIONAL:
                hint = tuple[hint, ...]

        if _resolve_groups:
            cyclopts_parameters = []
            for cparam in cyclopts_parameters_no_group:
                resolved_groups = []
                for group in cparam.group:  # pyright:ignore
                    if isinstance(group, str):
                        group = group_lookup[group]
                    resolved_groups.append(group)
                    cyclopts_parameters.append(group.default_parameter)
                cyclopts_parameters.append(cparam)

                if resolved_groups:
                    has_visible_group = any(g.show for g in resolved_groups)
                    all_nameless = all(not g.name for g in resolved_groups)

                    if has_visible_group:
                        cyclopts_parameters.append(Parameter(group=resolved_groups))
                    elif all_nameless:
                        default_group = (
                            group_arguments
                            if field_info.kind in (field_info.POSITIONAL_ONLY, field_info.VAR_POSITIONAL)
                            else group_parameters
                        )
                        all_groups = (default_group,) + tuple(resolved_groups)
                        cyclopts_parameters.append(Parameter(group=all_groups))
                    else:
                        cyclopts_parameters.append(Parameter(group=resolved_groups))
        else:
            cyclopts_parameters = cyclopts_parameters_no_group

        upstream_group = (
            group_arguments
            if field_info.kind in (field_info.POSITIONAL_ONLY, field_info.VAR_POSITIONAL)
            else group_parameters
        )
        # Parameters are immutable, so one ``Parameter(group=...)`` per group can be shared by every field.
        if _group_parameters is None:
            group_parameter = Parameter(group=upstream_group)
        elif (group_parameter := _group_parameters.get(id(upstream_group))) is None:
            group_parameter = _group_parameters[id(upstream_group)] = Parameter(group=upstream_group)
        upstream_parameter = Parameter.combine(group_parameter, *default_parameters)
        immediate_parameter = Parameter.combine(*cyclopts_parameters)

        if keys:
            cparam = Parameter.combine(
                upstream_parameter,
                PARAMETER_SUBKEY_BLOCKER,
                immediate_parameter,
            )
            cparam = cparam._combine_with(
                name=resolve_parameter_name(
                    upstream_parameter.name,  # pyright: ignore
                    resolve_field_names(cparam, field_info),
                )
            )
        else:
            cparam = Parameter.combine(
                upstream_parameter,
                immediate_parameter,
            )
            assert isinstance(cparam.alias, tuple)
            if cparam.name:
                if field_info.is_keyword:
                    assert isinstance(cparam.name, tuple)
                    cparam = cparam._combine_with(name=resolve_parameter_name(cparam.name + cparam.alias))
            else:
                if field_info.kind in (field_info.POSITIONAL_ONLY, field_info.VAR_POSITIONAL):
                    cparam = cparam._combine_with(name=(name.upper() for name in field_info.names))
                elif field_info.kind is field_info.VAR_KEYWORD:
                    if is_unpack(field_info.hint):
                        # PEP 692: TypedDict fields are promoted to top-level options,
                        # so the kwargs argument itself must not contribute a name prefix.
                        cparam = cparam._combine_with(name=())
                    else:
                        cparam = cparam._combine_with(name=("--[KEYWORD]",))
                else:
                    assert cparam.name_transform is not None
                    cparam = cparam._combine_with(
                        name=tuple("--" + cparam.name_transform(name) for name in field_info.names)
                        + resolve_parameter_name(cparam.alias)
                    )

        if field_info.is_keyword_only:
            positional_index = None

        argument = Argument(field_info=field_info, parameter=cparam, keys=keys, hint=hint)

        # Auto-generate a short alias (e.g. ``-e`` for ``--env``), appended as a standalone
        # flag. Gated to root-namespace input-binding parameters so that promoted containers
        # and dotted nested fields don't silently claim letters. Phase 1 reserves explicit
        # shorts from *every* argument (including nested fields, whose explicit shorts are
        # global) and collects eligible arguments; the actual short is generated in phase 2
        # (see ``_from_callable``) once every explicit short is known, so an earlier
        # parameter's auto short can't shadow a later parameter's explicit one.
        if used_short_aliases is not None:
            reserve_explicit_shorts(argument, used_short_aliases)
            if is_short_alias_eligible(argument, immediate_parameter):
                assert pending_short_aliases is not None
                pending_short_aliases.append(argument)

        if positional_index is not None:
            if not argument._accepts_keywords or argument._enum_flag_type:
                argument.index = positional_index
                positional_index += 1

        out.append(argument)
        # A self-referencing type, e.g. a tree node, would otherwise expand forever.
        if argument._accepts_keywords and argument.resolved_hint not in _ancestor_hints:
            # Use resolved_hint for extracting docstrings (needs a class, not Optional[class])
            hint_docstring_lookup = {}
            if parse_docstring:
                hint = argument.resolved_hint
                # Earlier union members win, e.g. ``Foo``'s field docs on ``Foo | Bar``.
                for member in reversed(get_args(hint) if is_union(hint) else (hint,)):
                    if not is_builtin(member):
                        hint_docstring_lookup.update(extract_docstring_help(member))
            hint_docstring_lookup.update(docstring_lookup)

            for sub_field_name, sub_field_info in argument._lookup.items():
                updated_kind = KIND_PARENT_CHILD_REASSIGNMENT[(argument.field_info.kind, sub_field_info.kind)]
                if updated_kind is None:
                    continue

                sub_field_info.kind = updated_kind

                if sub_field_info.is_keyword_only:
                    positional_index = None

                subkey_docstring_lookup = {
                    k[1:]: v for k, v in hint_docstring_lookup.items() if k[0] == sub_field_name and len(k) > 1
                }

                # PEP 692: VAR_KEYWORD's `required=False` should not suppress an Unpack[TypedDict]
                # field's own Required marker — each field's required-ness comes from the TypedDict.
                if argument.field_info.kind is argument.field_info.VAR_KEYWORD:
                    child_required = sub_field_info.required
                else:
                    child_required = argument.required & sub_field_info.required

                subkey_argument_collection = cls._from_type(
                    sub_field_info,
                    keys + (sub_field_name,),
                    cparam,
                    (
                        Parameter(help=sub_field_info.help)
                        if sub_field_info.help
                        else hint_docstring_lookup.get((sub_field_name,))
                    ),
                    Parameter(required=child_required),
                    group_lookup=group_lookup,
                    group_arguments=group_arguments,
                    group_parameters=group_parameters,
                    parse_docstring=parse_docstring,
                    docstring_lookup=subkey_docstring_lookup,
                    positional_index=positional_index,
                    used_short_aliases=used_short_aliases,
                    pending_short_aliases=pending_short_aliases,
                    _resolve_groups=_resolve_groups,
                    _ancestor_hints=(*_ancestor_hints, argument.resolved_hint),
                    _group_parameters=_group_parameters,
                )
                if subkey_argument_collection:
                    argument.children.append(subkey_argument_collection[0])
                    out.extend(subkey_argument_collection)

                    if positional_index is not None:
                        positional_index = subkey_argument_collection._max_index
                        if positional_index is not None:
                            positional_index += 1

        return out

    @classmethod
    def _from_callable(
        cls,
        func: Callable,
        *default_parameters: Parameter | None,
        group_lookup: dict[str, Group] | None = None,
        group_arguments: Group | None = None,
        group_parameters: Group | None = None,
        parse_docstring: bool = True,
        _resolve_groups: bool = True,
        reserved: Iterable[str] | None = None,
        _field_infos: dict[str, FieldInfo] | None = None,
    ):
        out = cls()

        if group_arguments is None:
            group_arguments = Group.create_default_arguments()
        if group_parameters is None:
            group_parameters = Group.create_default_parameters()

        if _field_infos is None:
            _field_infos = signature_parameters(func)

        if _resolve_groups:
            group_lookup = {
                group.name: group
                for group in _resolve_groups_from_callable(
                    func,
                    *default_parameters,
                    group_arguments=group_arguments,
                    group_parameters=group_parameters,
                    _field_infos=_field_infos,
                )
            }
        else:
            group_lookup = {}

        docstring_lookup = extract_docstring_help(func) if parse_docstring else {}
        positional_index = 0
        used_short_aliases: set[str] = set(reserved or ())
        pending_short_aliases: list[Argument] = []
        group_parameters_cache: dict[int, Parameter] = {}
        for field_info in _field_infos.values():
            if parse_docstring:
                subkey_docstring_lookup = {
                    k[1:]: v for k, v in docstring_lookup.items() if k[0] == field_info.name and len(k) > 1
                }
            else:
                subkey_docstring_lookup = None
            iparam_argument_collection = cls._from_type(
                field_info,
                (),
                *default_parameters,
                Parameter(help=field_info.help) if field_info.help else docstring_lookup.get((field_info.name,)),
                group_lookup=group_lookup,
                group_arguments=group_arguments,
                group_parameters=group_parameters,
                positional_index=positional_index,
                used_short_aliases=used_short_aliases,
                pending_short_aliases=pending_short_aliases,
                parse_docstring=parse_docstring,
                docstring_lookup=subkey_docstring_lookup,
                _resolve_groups=_resolve_groups,
                _group_parameters=group_parameters_cache,
            )
            if positional_index is not None:
                positional_index = iparam_argument_collection._max_index
                if positional_index is not None:
                    positional_index += 1
            out.extend(iparam_argument_collection)

        # Phase 2: now that every explicit short flag has been reserved, generate auto
        # shorts in tree order (first-wins). Deferring to here ensures an explicit alias
        # on a later parameter is never shadowed by an earlier parameter's auto short.
        for argument in pending_short_aliases:
            shorts = generate_short_alias(argument, used_short_aliases)
            if shorts:
                assert isinstance(argument.parameter.name, tuple)
                argument.parameter = argument.parameter._combine_with(name=argument.parameter.name + shorts)

        return out

    @property
    def groups(self):
        groups = []
        for argument in self:
            assert isinstance(argument.parameter.group, tuple)
            for group in argument.parameter.group:
                if group not in groups:
                    groups.append(group)
        return groups

    @property
    def _root_arguments(self):
        for argument in self:
            if not argument.keys:
                yield argument

    @property
    def _max_index(self) -> int | None:
        return max((x.index for x in self if x.index is not None), default=None)

    def _missing(self) -> Self:
        """Leaf arguments still needing a value, given what's been parsed.

        Tree-aware counterpart to the static :attr:`Argument.required`. Includes
        conditionally-required fields of composites that have been *partially* supplied
        (e.g. ``--end`` when only ``--start`` was given) by delegating to each composite's
        own missing-keys checker — so it is correct for dataclasses, pydantic, attrs and
        TypedDicts alike. A *required* composite that received no tokens contributes all of
        its required leaves; an *optional* one contributes nothing.

        Returns leaf arguments in declaration order. Read-only: nothing is converted.
        """
        cls = type(self)
        out = cls()

        def expand_required(argument: Argument) -> None:
            # ``argument`` is known to be required and currently has no tokens. Append it
            # (if it's a parseable leaf) or recurse into each of its required children.
            # Requiredness is established by the caller/checker, *not* re-derived from the
            # static ``argument.required`` — conditionally-required leaves have it ``False``.
            if not argument.children:
                if argument.parse:
                    out.append(argument)
                return
            for child in argument._missing_children():  # empty data -> every required child
                expand_required(child)

        def walk(argument: Argument) -> None:
            if argument.has_tokens:
                if not argument.children:  # leaf already satisfied
                    return
                missing_ids = {id(a) for a in argument._missing_children()}  # activated composite
                for child in argument.children:
                    if child.has_tokens:
                        walk(child)  # recurse into (possibly nested) partial fills
                    elif id(child) in missing_ids:
                        expand_required(child)
            elif argument.required:  # fully-omitted required leaf or composite
                expand_required(argument)
            # optional, no tokens: contributes nothing

        for argument in self._root_arguments:
            walk(argument)
        return out

    def filter_by(
        self,
        *,
        group: Group | None = None,
        has_tokens: bool | None = None,
        has_tree_tokens: bool | None = None,
        keys_prefix: tuple[str, ...] | None = None,
        kind: inspect._ParameterKind | None = None,
        missing: bool | None = None,
        parse: bool | None = None,
        show: bool | None = None,
        value_set: bool | None = None,
    ) -> Self:
        """Filter the :class:`ArgumentCollection`.

        All non-None filters will be applied.

        Parameters
        ----------
        group: Group | None
            The :class:`.Group` the arguments should be in.
        has_tokens: bool | None
            Immediately has tokens (not including children).
        has_tree_tokens: bool | None
            :class:`Argument` and/or it's children have parsed tokens.
        kind: inspect._ParameterKind | None
            The :attr:`~inspect.Parameter.kind` of the argument.
        missing: bool | None
            The leaf :class:`Argument` still needs a value given what's been parsed,
            accounting for conditionally-required fields of partially-supplied composites.
            See :meth:`_missing`. ``False`` selects the complement.
        parse: bool | None
            If the argument is intended to be parsed or not.
        show: bool | None
            The :class:`Argument` is intended to be show on the help page.
        value_set: bool | None
            The converted value is set.
        """
        ac = self.copy()
        cls = type(self)

        if missing is not None:
            missing_ids = {id(x) for x in self._missing()}
            ac = cls(x for x in ac if not ((id(x) in missing_ids) ^ bool(missing)))
        if group is not None:
            ac = cls(x for x in ac if group in x.parameter.group)  # pyright: ignore
        if kind is not None:
            ac = cls(x for x in ac if x.field_info.kind == kind)
        if has_tokens is not None:
            ac = cls(x for x in ac if not (bool(x.tokens) ^ bool(has_tokens)))
        if has_tree_tokens is not None:
            ac = cls(x for x in ac if not (x.has_tokens ^ bool(has_tree_tokens)))
        if keys_prefix is not None:
            ac = cls(x for x in ac if x.keys[: len(keys_prefix)] == keys_prefix)
        if show is not None:
            ac = cls(x for x in ac if not (x.show ^ bool(show)))
        if value_set is not None:
            ac = cls(x for x in ac if ((x.value is UNSET) ^ bool(value_set)))
        if parse is not None:
            ac = cls(x for x in ac if not (x.parse ^ parse))

        return ac


def _resolve_groups_from_callable(
    func: Callable[..., Any],
    *default_parameters: Parameter | None,
    group_arguments: Group | None = None,
    group_parameters: Group | None = None,
    _field_infos: dict[str, FieldInfo] | None = None,
) -> list[Group]:
    argument_collection = ArgumentCollection._from_callable(
        func,
        *default_parameters,
        group_arguments=group_arguments,
        group_parameters=group_parameters,
        parse_docstring=False,
        _resolve_groups=False,
        _field_infos=_field_infos,
    )

    resolved_groups = []
    if group_arguments is not None:
        resolved_groups.append(group_arguments)
    if group_parameters is not None:
        resolved_groups.append(group_parameters)

    for argument in argument_collection:
        for group in argument.parameter.group:  # pyright: ignore
            if not isinstance(group, Group):
                continue

            if any(group != x and x._name == group._name for x in resolved_groups):
                raise ValueError("Cannot register 2 distinct Group objects with same name.")

            if group.default_parameter is not None and group.default_parameter.group:
                raise ValueError("Group.default_parameter cannot have a specified group.")  # pragma: no cover

            try:
                next(x for x in resolved_groups if x._name == group._name)
            except StopIteration:
                resolved_groups.append(group)

    for argument in argument_collection:
        for group in argument.parameter.group:  # pyright: ignore
            if not isinstance(group, str):
                continue
            try:
                next(x for x in resolved_groups if x.name == group)
            except StopIteration:
                resolved_groups.append(Group(group))

    return resolved_groups


def _meta_arguments(apps: Sequence["App"]) -> ArgumentCollection:
    """Collect the arguments of meta apps in the config frame, whose keys the app being populated skips.

    ``apps[-1]`` must be the app being populated; its own meta parameters are never excluded.
    """
    argument_collection = ArgumentCollection()
    for app in apps:
        if app._meta is None or app._meta is apps[-1]:
            continue
        argument_collection.extend(app._meta.assemble_argument_collection())
    return argument_collection


def _match_field_alias(
    option_key: str, subkeys: tuple[str, ...], key_prefix: tuple[str, ...], arguments: ArgumentCollection
) -> Argument | None:
    """Match a nested config key whose components may be field aliases (e.g. pydantic ``alias``)."""
    candidates = _alias_candidates(option_key, arguments) if subkeys else None
    if candidates is None:
        return None
    field_keys = (*key_prefix, *subkeys)
    for arg in candidates:
        if len(field_keys) != len(arg.keys):
            continue
        for i, (subkey, arg_key) in enumerate(zip(field_keys, arg.keys, strict=False)):
            if subkey == arg_key:
                continue
            if i == len(arg.keys) - 1:
                if subkey not in arg.field_info.names:
                    break
            else:
                parent_keys = arg.keys[: i + 1]
                if not any(
                    parent_arg.keys == parent_keys and subkey in parent_arg.field_info.names
                    for parent_arg in candidates
                ):
                    break
        else:
            return arg
    return None


def _alias_candidates(option_key: str, arguments: ArgumentCollection) -> ArgumentCollection | None:
    """Arguments that a nested config key under ``option_key`` may set through field aliases.

    Child argument keys are relative to their root argument, so alias matching for
    ``{"p": {"timeout": 3}}`` must only consider the descendants of the root argument
    named ``p``; otherwise a same-named field of another parameter could match.

    If no root argument exists (children-only collection, e.g., from JSON env var
    processing), every argument is a candidate since the option_key is implicitly valid.

    Parameters
    ----------
    option_key : str
        The top-level config key (e.g., "p" from {"p": {"timeout": 3}}).
    arguments : ArgumentCollection
        The argument collection to search.

    Returns
    -------
    ArgumentCollection | None
        The candidate arguments, or ``None`` if ``option_key`` names no root argument.
    """
    root_args = [arg for arg in arguments if arg.keys == ()]
    if not root_args:
        return arguments
    cli_parent = to_cli_option_name(option_key)
    for root_arg in root_args:
        if (
            root_arg.parameter.name and cli_parent in root_arg.parameter.name
        ) or option_key in root_arg.field_info.names:
            return root_arg.children_recursive
    return None


def _decodes_json_object(argument: Argument, value: str) -> bool:
    if argument._use_pydantic_type_adapter:
        # ``Argument._convert_pydantic`` decodes a JSON object regardless of ``json_dict``.
        return value.lstrip().startswith("{")
    return argument._should_attempt_json_dict([value])


def _is_keyless_value(argument: Argument, value: Any) -> bool:
    """A whole value (e.g. ``false``) for a composite ``argument``, as opposed to a JSON object or a field value."""
    if isinstance(value, Token):
        if value.keys:
            return False
        if value.implicit_value is not UNSET:
            return not isinstance(value.implicit_value, dict)
        value = value.value
    if isinstance(value, dict):
        return False
    return not (isinstance(value, str) and _decodes_json_object(argument, value))


def expand_json_objects(arguments: ArgumentCollection, *, from_config: bool):
    """Expand keyless JSON-object tokens into the fields they set, so a later source can see which are taken."""
    for argument in sorted(arguments, key=lambda a: len(a.keys)):
        argument._expand_json_object_tokens(from_config=from_config)


def earlier_source_filter(arguments: Iterable[Argument]) -> Callable[[Argument, tuple[str, ...], Any], bool]:
    """Build a predicate: whether earlier sources' tokens (already expanded per field) win over a new value.

    Each source fills only what earlier sources left unset. An argument with tokens keeps them; a keyless value (e.g. ``--no-x``) also keeps every ``--x.<field>``;
    and ``--x.<field>`` values reject a later keyless value. ``enum.Flag`` values combine.
    """
    taken: set[int] = set()
    rejects_keyless: set[int] = set()
    for argument in arguments:
        composite = argument.children and not argument._enum_flag_type
        if argument.tokens:
            taken.add(id(argument))
            if composite and any(_is_keyless_value(argument, token) for token in argument.tokens):
                taken.update(id(child) for child in argument.children_recursive)
        if composite and any(child.has_tokens for child in argument.children):
            rejects_keyless.add(id(argument))

    def rejects(argument: Argument, remaining_keys: tuple[str, ...], value: Any) -> bool:
        return id(argument) in taken or (
            id(argument) in rejects_keyless and not remaining_keys and _is_keyless_value(argument, value)
        )

    return rejects


def is_negative(implicit_value: Any) -> bool:
    """Whether :meth:`ArgumentCollection.match` matched a negative name (e.g. ``--no-flag``, ``--empty-list``)."""
    return implicit_value is not UNSET and implicit_value is not True


def _restore_dotted_keys(
    argument: Argument, subkeys: tuple[str, ...], remaining_keys: tuple[str, ...]
) -> tuple[str, ...]:
    """Rejoin the ``subkeys`` containing a "." that matching split into ``remaining_keys``."""
    for start in range(len(subkeys) - 1, -1, -1):
        split_keys = argument._normalize_trailing_keys(tuple(".".join(subkeys[start:]).split(".")))
        # Matching removes a negative prefix (e.g. ``no-``) from the last key.
        if len(split_keys) == len(remaining_keys) and split_keys[:-1] == remaining_keys[:-1]:
            return argument._normalize_trailing_keys(subkeys[start:])
    return remaining_keys


def update_argument_collection(
    config: dict,
    source: str,
    arguments: ArgumentCollection,
    apps: Sequence["App"] | None = None,
    *,
    root_keys: Iterable[str],
    allow_unknown: bool,
    key_prefix: tuple[str, ...] = (),
    from_config: bool = True,
):
    """Updates an argument collection with values from a configuration dictionary.

    This function takes configuration data (typically from JSON, TOML, YAML files
    or environment variables) and populates the corresponding arguments in the
    ArgumentCollection with tokens representing those values.

    The function handles various naming conventions, including:
    - Exact matches (e.g., "storage_class" matches "storage_class")
    - Transformed matches (e.g., "storage-class" matches "storage_class")
    - Pydantic aliases (e.g., "storageClass" matches field with alias "storageClass")

    Parameters
    ----------
    config : dict
        Configuration dictionary with nested structure mapping to CLI arguments.
    source : str
        Source identifier (e.g., file path or "env") for error messages and tracking.
    arguments : ArgumentCollection
        Collection of arguments to populate with configuration values.
    apps : Optional[Sequence[App]]
        Stack of apps leading to the app being populated, which is ``apps[-1]``.
        Config keys belonging to their meta apps are skipped instead of reported as unknown.
    root_keys : Iterable[str]
        Base path keys to prepend to all configuration keys.
    allow_unknown : bool
        If True, ignore unrecognized configuration keys instead of raising errors.
    key_prefix : tuple[str, ...]
        Keys of the argument whose JSON value ``config`` holds, when it is nested;
        aliases are matched against field keys below it.
    from_config : bool
        Whether the values come from :attr:`.App.config`, and so are subject to :attr:`.Parameter.allow_config`.
        ``False`` when expanding a JSON value from the CLI or :attr:`.Parameter.env_var`.

    Raises
    ------
    CycloptsError
        If a configuration key sets a parameter with ``allow_config=False`` and allow_unknown is False.
    UnknownOptionError
        If a configuration key doesn't match any argument and allow_unknown is False.

    Notes
    -----
    Arguments that already have tokens are skipped to preserve command-line
    precedence over configuration files.
    """
    meta_arguments = _meta_arguments(apps or ())
    rejects = earlier_source_filter(arguments)

    for option_key, option_value in config.items():
        for subkeys, value in walk_leaves(option_value):
            cli_option_name = to_cli_option_name(option_key, *subkeys)
            complete_keyword = "".join(f"[{k}]" for k in itertools.chain(root_keys, (option_key,), subkeys))

            try:
                meta_argument, _, _ = meta_arguments.match(cli_option_name)
            except ValueError:
                meta_argument = None
            if meta_argument is not None and meta_argument.parameter.allow_config:
                continue

            argument = None
            remaining_keys = ()
            implicit_value = UNSET
            try:
                argument, remaining_keys, implicit_value = arguments.match(cli_option_name)
            except ValueError:
                pass
            else:
                remaining_keys = _restore_dotted_keys(argument, subkeys, remaining_keys)

            is_catch_all = argument is not None and argument.field_info.kind is argument.field_info.VAR_KEYWORD
            if argument is None or is_catch_all:
                if alias_argument := _match_field_alias(option_key, subkeys, key_prefix, arguments):
                    argument, remaining_keys, implicit_value = alias_argument, (), UNSET
                elif is_catch_all and meta_argument is not None:
                    # A CLI-only meta parameter's key must not fall through to a command's ``**kwargs``.
                    argument = None

            excluded = argument is not None and from_config and not argument.parameter.allow_config
            if argument is None or excluded:
                # While populating a meta app, leave the key for the command's pass to accept or reject.
                if allow_unknown or (apps and apps[-1]._meta_parent):
                    continue
                if argument is None:
                    raise UnknownOptionError(
                        token=Token(keyword=complete_keyword, source=source), argument_collection=arguments
                    ) from None
                raise CycloptsError(
                    msg=f'Parameter {argument.name} cannot be set from a config; got key {complete_keyword} from "{source}".',
                    argument=argument,
                )

            if rejects(argument, remaining_keys, value):
                continue

            if is_negative(implicit_value) and value is not None:
                # e.g. ``no-flag = true`` means ``flag = false``.
                token = Token(
                    keyword=complete_keyword,
                    value=str(value),
                    source=source,
                    keys=remaining_keys,
                    _option_name=cli_option_name,
                )
                if flag_token := argument._assigned_flag_token(token, implicit_value):
                    argument.append(flag_token)
                continue

            if isinstance(value, list) and value and (hint := argument._scalar_hint(remaining_keys)) is not None:
                import json

                raise CoercionError(
                    token=Token(
                        keyword=complete_keyword,
                        value=json.dumps(value, default=str),
                        source=source,
                        keys=remaining_keys,
                    ),
                    argument=argument,
                    target_type=hint,
                )

            if not is_iterable(value):
                value = (value,)

            make_token = partial(
                Token, keyword=complete_keyword, source=source, keys=remaining_keys, _option_name=cli_option_name
            )
            if value:
                for i, v in enumerate(value):
                    if v is None:
                        token = make_token(implicit_value=None, index=i)
                    else:
                        if isinstance(v, dict | list):
                            # Serialize to JSON string; will be deserialized in Argument._json()
                            import json

                            # e.g. TOML and YAML have native dates, which JSON doesn't.
                            value_str = json.dumps(v, default=str)
                        else:
                            value_str = str(v)
                        token = make_token(value=value_str, index=i)
                    argument.append(token)
            else:
                argument.append(make_token(implicit_value=value))
