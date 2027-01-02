"""Argument class and related functionality."""

import inspect
import operator
import os
import re
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from datetime import timedelta, timezone
from functools import partial, reduce
from typing import TYPE_CHECKING, Any, Literal, get_args, get_origin

from attrs import define, evolve, field

from cyclopts._convert import (
    _UTC_OFFSET_RE,
    _abstract_to_concrete_type_mapping,
    _accepts_any_str,
    _bool,
    _convert_entry,
    _flatten_json_list,
    _timedelta,
    _validate_json_extra_keys,
    create_empty_instance,
    instantiate_from_dict,
    takes_scalar,
    token_count,
)
from cyclopts.annotations import (
    ITERABLE_TYPES,
    contains_enum,
    contains_hint,
    get_annotated_discriminator,
    get_choices_from_hint,
    get_hint_name,
    is_attrs,
    is_bool_flag,
    is_dataclass,
    is_enum_flag,
    is_generic_class_alias,
    is_namedtuple,
    is_nonetype,
    is_pydantic,
    is_typeddict,
    is_union,
    resolve,
    resolve_annotated,
    resolve_optional,
)
from cyclopts.exceptions import (
    CoercionError,
    CycloptsError,
    MissingArgumentError,
    MixedArgumentError,
    RepeatArgumentError,
    ValidationError,
)
from cyclopts.field_info import (
    FieldInfo,
    _attrs_field_infos,
    _generic_class_field_infos,
    _namedtuple_field_infos,
    _pydantic_field_infos,
    _typed_dict_field_infos,
    get_field_infos,
    is_structured_type,
    signature_parameters,
)
from cyclopts.parameter import Parameter, get_parameters
from cyclopts.token import Token
from cyclopts.utils import (
    UNSET,
    grouper,
    is_builtin,
    is_class_and_subclass,
    is_iterable,
    is_option_like,
    parse_version,
)

from .utils import (
    enum_flag_from_dict,
    missing_keys_factory,
    resolve_field_names,
    startswith,
)

if TYPE_CHECKING:
    from cyclopts.argument._collection import ArgumentCollection

_CHOICES_UNSUPPORTED = (
    "Parameter(choices=...) only supports single-token value types (not flags, multi-token tuples, "
    "or keyword-accepting classes); got {hint}. Annotate the individual fields instead."
)


def _admits_none(hint: Any) -> bool:
    hint = resolve(hint, optional=False)
    if is_union(hint):
        return any(member is Any or _admits_none(member) for member in get_args(hint))
    if get_origin(hint) is Literal:
        return None in get_args(hint)
    return is_nonetype(hint)


# Types that arbitrary text converts to, even if it starts with a ``[``.
_TEXT_TYPES = (str, bytes, bytearray, os.PathLike, re.Pattern)


def _accepts_type(hint: Any, target: type | tuple[type, ...]) -> bool:
    hint = resolve(hint)
    return is_class_and_subclass(hint, target) or any(_accepts_type(x, target) for x in get_args(hint))


def _is_json_list(value: str) -> bool:
    import json

    try:
        return isinstance(json.loads(value), list)
    except json.JSONDecodeError:
        return False


@define(kw_only=True)
class Argument:
    """Encapsulates functionality and additional contextual information for parsing a parameter.

    An argument is defined as anything that would have its own entry in the help page.
    """

    tokens: list[Token] = field(factory=list)
    """
    List of :class:`.Token` parsed from various sources.
    Do not directly mutate; see :meth:`append`.
    """

    field_info: FieldInfo = field(factory=FieldInfo)
    """
    Additional information about the parameter from surrounding python syntax.
    """

    parameter: Parameter = field(factory=Parameter)
    """
    Fully resolved user-provided :class:`.Parameter`.
    """

    hint: Any = field(default=str, converter=partial(resolve, optional=False))
    """
    The type hint for this argument; may be different from :attr:`.FieldInfo.annotation`.
    Annotated wrappers are stripped, but Optional is preserved for none-coercion.
    """

    index: int | None = field(default=None)
    """
    Associated python positional index for argument.
    If ``None``, then cannot be assigned positionally.
    """

    keys: tuple[str, ...] = field(default=())
    """
    **Python** keys that lead to this leaf.

    ``self.parameter.name`` and ``self.keys`` can naively disagree!
    For example, a ``self.parameter.name="--foo.bar.baz"`` could be aliased to "--fizz".
    The resulting ``self.keys`` would be ``("bar", "baz")``.

    This is populated based on type-hints and class-structure, not ``Parameter.name``.

    .. code-block:: python

        from cyclopts import App, Parameter
        from dataclasses import dataclass
        from typing import Annotated

        app = App()


        @dataclass
        class User:
            id: int
            name: Annotated[str, Parameter(name="--fullname")]


        @app.default
        def main(user: User):
            pass


        for argument in app.assemble_argument_collection():
            print(f"name: {argument.name:16} hint: {str(argument.hint):16} keys: {str(argument.keys)}")

    .. code-block:: bash

        $ my-script
        name: --user.id        hint: <class 'int'>    keys: ('id',)
        name: --fullname       hint: <class 'str'>    keys: ('name',)
    """

    _value: Any = field(alias="value", default=UNSET)
    """
    Converted value from last :meth:`convert` call.
    This value may be stale if fields have changed since last :meth:`convert` call.
    :class:`.UNSET` if :meth:`convert` has not yet been called with tokens.
    """

    _accepts_keywords: bool = field(default=False, init=False, repr=False)

    _default: Any = field(default=None, init=False, repr=False)
    _lookup: dict[str, FieldInfo] = field(factory=dict, init=False, repr=False)

    children: "ArgumentCollection" = field(init=False, repr=False)
    """
    Collection of other :class:`Argument` that eventually culminate into the python variable represented by :attr:`field_info`.
    """

    _marked_converted: bool = field(default=False, init=False, repr=False)
    _mark_converted_override: bool = field(default=False, init=False, repr=False)

    _missing_keys_checker: Callable | None = field(default=None, init=False, repr=False)

    _internal_converter: Callable | None = field(default=None, init=False, repr=False)

    _enum_flag_type: Any | None = field(default=None, init=False, repr=False)

    _keyless_members: tuple[Any, ...] = field(factory=tuple, init=False, repr=False)
    """Members of a keyword-accepting ``Union`` that take a keyless value, e.g. ``bool`` in ``Foo | bool``."""

    _mapping_member: Any = field(default=None, init=False, repr=False)
    """The ``dict`` member of a class-or-dict ``Union``, e.g. ``dict[str, int]`` in ``Foo | dict[str, int]``."""

    _union_branches: "list[tuple[Any, dict[str, FieldInfo]]]" = field(factory=list, init=False, repr=False)
    """Per-branch ``(member_type, field_infos)`` when :attr:`hint` is a ``Union`` with a keyword-accepting member.

    Empty for non-unions and single-composite optionals (e.g. ``Foo | None``). Drives
    branch-aware required-field detection so that supplying one ``Union`` member's fields
    doesn't demand another member's required fields, and selects the member to instantiate.
    See :meth:`_active_branch_required_keys` and :meth:`_resolve_union_member`.
    """

    def __attrs_post_init__(self):
        from cyclopts.argument._collection import ArgumentCollection

        self.children = ArgumentCollection()

        hint = self.resolved_hint
        hints = get_args(hint) if is_union(hint) else (hint,)

        if self.parameter.count:
            # Perform type-annotation validation.
            # Technically, bool is a subclass of int, so we need to explicitly check.
            if hint is bool or not (hint is int or (isinstance(hint, type) and issubclass(hint, int))):
                raise ValueError(
                    f"Parameter(count=True) requires an int type hint, got {self.hint}. "
                    f"Use 'Annotated[int, Parameter(count=True)]' for counting flags."
                )

        if self.parameter.requires_equals and self.parameter.consume_multiple:
            raise ValueError(
                "Parameter(requires_equals=True) and Parameter(consume_multiple=...) cannot be used together. "
                "requires_equals enforces '--option=value' syntax, which is incompatible with "
                "consume_multiple's space-separated value consumption."
            )

        if not self.parse:
            # Validate that non-parsed parameters are keyword-only or have defaults
            is_keyword_only = self.field_info.kind is self.field_info.KEYWORD_ONLY
            has_default = self.field_info.default is not self.field_info.empty
            if not (is_keyword_only or has_default):
                raise ValueError(
                    f"Non-parsed parameter '{self.field_info.name}' must be a KEYWORD_ONLY function parameter "
                    "or have a default value."
                )
            return

        if self.parameter.choices and self.token_count()[0] != 1:
            raise ValueError(_CHOICES_UNSUPPORTED.format(hint=self.hint))

        if self.parameter.accepts_keys is False:
            return

        keyless_members = []
        mapping_members = []
        for hint in hints:
            origin = get_origin(hint)
            hint_origin = {hint, origin}

            field_infos = get_field_infos(hint)
            if dict in hint_origin:
                mapping_members.append(hint)
                self._accepts_keywords = True
                key_type, val_type = str, str
                args = get_args(hint)
                with suppress(IndexError):
                    key_type = args[0]
                    val_type = args[1]
                if key_type is not str:
                    raise TypeError('Dictionary type annotations must have "str" keys.')
                self._default = val_type
            elif is_generic_class_alias(hint) and field_infos:
                self._missing_keys_checker = missing_keys_factory(get_field_infos)
                self._accepts_keywords = True
                self._update_lookup(field_infos)
            elif is_typeddict(hint):
                self._missing_keys_checker = missing_keys_factory(_typed_dict_field_infos)
                self._accepts_keywords = True
                self._update_lookup(field_infos)
            elif is_dataclass(hint):
                self._missing_keys_checker = missing_keys_factory(_generic_class_field_infos)
                self._accepts_keywords = True
                self._update_lookup(field_infos)
            elif is_namedtuple(hint):
                self._missing_keys_checker = missing_keys_factory(_namedtuple_field_infos)
                self._accepts_keywords = True
                if not hasattr(hint, "__annotations__"):
                    raise ValueError("Cyclopts cannot handle collections.namedtuple without type annotations.")
                self._update_lookup(field_infos)
            elif is_attrs(hint):
                self._missing_keys_checker = missing_keys_factory(_attrs_field_infos)
                self._accepts_keywords = True
                self._update_lookup(field_infos)
            elif is_pydantic(hint):
                self._missing_keys_checker = missing_keys_factory(_pydantic_field_infos)
                self._accepts_keywords = True
                self._update_lookup(field_infos)
            elif is_enum_flag(hint):
                self._enum_flag_type = hint
                self._accepts_keywords = True
                self._update_lookup(field_infos)
            elif not is_builtin(hint) and field_infos:
                self._missing_keys_checker = missing_keys_factory(_generic_class_field_infos)
                self._accepts_keywords = True
                self._update_lookup(field_infos)
            elif self.parameter.accepts_keys is None:
                if not is_nonetype(hint):
                    keyless_members.append(hint)
                continue

            if self.parameter.accepts_keys is None:
                continue

            self._accepts_keywords = True
            self._missing_keys_checker = missing_keys_factory(_generic_class_field_infos)
            cls = origin if is_generic_class_alias(hint) else hint
            for i, field_info in enumerate(signature_parameters(cls.__init__).values()):
                if i == 0 and field_info.name == "self":
                    continue
                if field_info.kind is field_info.VAR_KEYWORD:
                    self._default = field_info.annotation
                elif field_info.name not in self._lookup:
                    # Fields already registered via ``get_field_infos`` have richer metadata
                    # (e.g. resolved ``default_factory`` values) than the raw ``__init__``
                    # signature; don't re-register them.
                    self._update_lookup({field_info.name: field_info})

        if self._accepts_keywords and len(hints) > 1:
            # e.g. ``Foo | Bar`` or ``Foo | bool``; see ``_union_branches``.
            self._keyless_members = tuple(keyless_members)
            branches = [(member, fis) for member in hints if (fis := get_field_infos(member))]
            if branches:
                self._union_branches = branches
                self._mapping_member = next(iter(mapping_members), None)
                # The generic checker would introspect the ``typing.Union`` alias itself
                # (yielding phantom fields like ``origin``); branch-aware gating in
                # :meth:`_convert` supersedes it.
                self._missing_keys_checker = None

        if self.parameter.choices and self._accepts_keywords and not any(dict in {h, get_origin(h)} for h in hints):
            raise ValueError(_CHOICES_UNSUPPORTED.format(hint=self.hint))

    def _update_lookup(self, field_infos: dict[str, FieldInfo]):
        discriminator = get_annotated_discriminator(self.field_info.annotation)

        for key, field_info in field_infos.items():
            if existing_field_info := self._lookup.get(key):
                if existing_field_info == field_info:
                    pass
                elif discriminator and discriminator in field_info.names and discriminator in existing_field_info.names:
                    existing_field_info.annotation = Literal[existing_field_info.annotation, field_info.annotation]
                    existing_field_info.default = FieldInfo.empty
                else:
                    raise NotImplementedError
            else:
                self._lookup[key] = field_info

    @property
    def value(self):
        """Converted value from last :meth:`convert` call.

        This value may be stale if fields have changed since last :meth:`convert` call.
        :class:`.UNSET` if :meth:`convert` has not yet been called with tokens.
        """
        return self._value

    @value.setter
    def value(self, val):
        if self._marked:
            self._mark_converted_override = True
        self._marked = True
        self._value = val

    @property
    def _marked(self):
        """If ``True``, then this node in the tree has already been converted and ``value`` has been populated."""
        return self._marked_converted | self._mark_converted_override

    @_marked.setter
    def _marked(self, value: bool):
        self._marked_converted = value

    @property
    def resolved_hint(self) -> Any:
        """Hint with Optional stripped for dispatch and type matching."""
        return resolve_optional(self.hint)

    @property
    def _accepts_arbitrary_keywords(self) -> bool:
        args = get_args(self.resolved_hint) if is_union(self.resolved_hint) else (self.resolved_hint,)
        return any(dict in (arg, get_origin(arg)) for arg in args)

    @property
    def show_default(self) -> bool | str | Callable[[Any], str]:
        """Show the default value on the help page."""
        if self.required:
            return False
        elif self.parameter.show_default is None:
            return self.field_info.default not in (None, self.field_info.empty)
        elif isinstance(self.parameter.show_default, str):
            return self.parameter.show_default
        elif (self.field_info.default is self.field_info.empty) or not self.parameter.show_default:
            return False
        else:
            return self.parameter.show_default

    @property
    def _lone_null(self) -> bool:
        """A lone keyless ``None`` token (a JSON/config ``null``) with no populated children."""
        return (
            len(self.tokens) == 1
            and not self.tokens[0].keys
            and self.tokens[0].implicit_value is None
            and not any(child.has_tokens for child in self.children)
        )

    @property
    def _explicit_none(self) -> bool:
        """A lone ``null`` whose annotation allows ``None``, or whose default is ``None`` (``x: int = None``)."""
        return self._lone_null and (self._allows_none or self.field_info.default is None)

    @property
    def _is_none_string(self) -> bool:
        """A lone keyless "none"/"null" string whose annotation allows ``None``."""
        return (
            len(self.tokens) == 1
            and not self.tokens[0].keys
            and self.tokens[0].implicit_value is UNSET
            and self.tokens[0].value.lower() in {"none", "null"}
            and self._allows_none
        )

    @property
    def _allows_none(self) -> bool:
        if self.field_info.is_any:  # ``self.hint`` reads these as ``str``.
            return True
        return _admits_none(self.field_info.annotation)

    @property
    def _use_pydantic_type_adapter(self) -> bool:
        return bool(
            is_pydantic(get_origin(self.hint) or self.hint)
            or (
                is_union(self.hint)
                and (
                    any(is_pydantic(get_origin(x) or x) for x in get_args(self.hint))
                    or get_annotated_discriminator(self.field_info.annotation)
                )
            )
        )

    def _type_hint_for_key(self, key: str):
        try:
            return self._lookup[key].annotation
        except KeyError:
            if self._default is None:
                raise
            return self._default

    def _should_attempt_json_dict(self, tokens: Sequence[Token | str]) -> bool:
        """When parsing, should attempt to parse the token(s) as json dict data."""
        if not tokens:
            return False
        value = tokens[0].value if isinstance(tokens[0], Token) else tokens[0]
        if not value.strip().startswith("{"):
            return False

        if self._accepts_keywords:
            if self.parameter.json_dict is not None:
                return self.parameter.json_dict
            if _accepts_any_str(self.field_info.annotation):
                return False
            return True

        origin = get_origin(self.resolved_hint)
        if origin in ITERABLE_TYPES:
            args = get_args(self.resolved_hint)
            if args and args[0] is not str:
                return True

        return False

    def _should_attempt_json_list(
        self, tokens: Sequence[Token | str] | Token | str | None = None, keys: tuple[str, ...] = ()
    ) -> bool:
        """When parsing, should attempt to parse the token(s) as json list data."""
        if tokens is None:
            tokens = self.tokens
        if not tokens:
            return False
        _, consume_all = self.token_count(keys)
        if not consume_all:
            return False
        if isinstance(tokens, Token):
            value = tokens.value
        elif isinstance(tokens, str):
            value = tokens
        else:
            value = tokens[0].value if isinstance(tokens[0], Token) else tokens[0]
        if not value.strip().startswith("["):
            return False
        if self.parameter.json_list is not None:
            return self.parameter.json_list
        hint = resolve(_hint_at_keys(self.hint, keys))
        for arg in get_args(hint) or (str,):
            if _accepts_any_str(arg):
                return False
        if _accepts_type(hint, _TEXT_TYPES):
            # e.g. a file named ``[id].tsx``, or the regular expression ``[a-z]+``.
            return _is_json_list(value)
        return True

    def _is_option_like(self, token: str) -> bool:
        """Whether ``token`` is an option rather than a value for this argument.

        Negative durations and UTC offsets are values only for arguments accepting
        the corresponding type. Elsewhere they could be options (e.g. ``-1d``).
        """
        return (
            not self.parameter.allow_leading_hyphen
            and is_option_like(token)
            and not self._is_negative_time_value(token)
        )

    def _is_negative_time_value(self, token: str) -> bool:
        if _UTC_OFFSET_RE.fullmatch(token.strip()) and _accepts_type(self.hint, timezone):
            return True
        if not _accepts_type(self.hint, timedelta):
            return False
        try:
            _timedelta(timedelta, token)
        except ValueError:
            return False
        except OverflowError:
            pass  # Out of range, but still a duration; conversion reports it.
        return True

    def match(
        self,
        term: str | int,
        *,
        transform: Callable[[str], str] | None = None,
        delimiter: str = ".",
    ) -> tuple[tuple[str, ...], Any]:
        """Match a name search-term, or a positional integer index.

        Raises
        ------
        ValueError
            If no match is found.

        Returns
        -------
        tuple[str, ...]
            Leftover keys after matching to this argument.
            Used if this argument accepts_arbitrary_keywords.
        Any
            Implicit value.
            :obj:`~.UNSET` if no implicit value is applicable.
        """
        if not self.parse:
            raise ValueError
        return (
            self._match_index(term)
            if isinstance(term, int)
            else self._match_name(term, transform=transform, delimiter=delimiter)
        )

    def _normalize_trailing_keys(self, trailing: tuple[str, ...]) -> tuple[str, ...]:
        """Replace the field names in ``trailing`` with their canonical Python field names.

        Walks the type hint segment-by-segment:

        * Dynamic ``dict`` keys pass through unchanged (advance to the value type).
        * Segments addressing a structured type (pydantic / dataclass / attrs /
          TypedDict / NamedTuple) are looked up in :func:`_fields_by_name`; on hit,
          the segment is replaced with the canonical name (preceded by the names of
          the ``Parameter(name="*")`` fields that contain it) and the walk advances
          to that field's annotation.
        * On miss or when the hint is unwalkable (plain scalar, unresolved forward
          ref, etc.) remaining segments pass through unchanged.
        """
        name_transform = self.parameter.name_transform

        # Seed from ``self.hint`` (not ``field_info.annotation``): for
        # ``**kwargs: SubConfig``, the annotation is ``SubConfig`` but the hint
        # is ``dict[str, SubConfig]`` — we need the wrapped form so the first
        # trailing segment is routed as a dict key rather than a field name.
        hint = self.hint
        out: list[str] = []
        for i, segment in enumerate(trailing):
            resolved_hint = resolve_optional(resolve(hint))
            if get_origin(resolved_hint) is dict:
                out.append(segment)
                args = get_args(resolved_hint)
                hint = args[1] if len(args) > 1 else str
                continue

            # This argument's own fields are separate arguments, so its first key is never one of them.
            match = _fields_by_name(hint, name_transform).get(segment) if i else None
            if match is None:
                out.extend(trailing[i:])
                break
            keys, hint, name_transform = match
            out.extend(keys)

        return tuple(out)

    def _match_name(
        self,
        term: str,
        *,
        transform: Callable[[str], str] | None = None,
        delimiter: str = ".",
    ) -> tuple[tuple[str, ...], Any]:
        """Check how well this argument matches a token keyword identifier.

        Parameters
        ----------
        term: str
            Something like "--foo"
        transform: Callable
            Function that converts the cyclopts Parameter name(s) into
            something that should be compared against ``term``.

        Raises
        ------
        ValueError
            If no match found.

        Returns
        -------
        tuple[str, ...]
            Leftover keys after matching to this argument.
            Used if this argument accepts_arbitrary_keywords.
        Any
            Implicit value.
        """
        if self.field_info.kind is self.field_info.VAR_KEYWORD and self._accepts_arbitrary_keywords:
            keys = self._normalize_trailing_keys(tuple(term.lstrip("-").split(delimiter)))
            return keys, self._implicit_value_for_keys(keys)

        trailing = term
        implicit_value = UNSET

        if not self.parameter.name:
            raise ValueError(f"No name to match {term!r}")
        for name in self.parameter.name:
            if transform:
                name = transform(name)
            if startswith(term, name):
                trailing = term[len(name) :]
                implicit_value = True if self.parameter._is_bool_flag(self.resolved_hint) else UNSET
                if trailing:
                    if trailing[0] == delimiter:
                        trailing = trailing[1:]
                        break
                else:
                    return (), implicit_value
        else:
            hint = self._negatives_hint
            if is_union(hint):
                hints = get_args(hint)
            else:
                hints = (hint,)
            for hint in hints:
                hint = resolve_annotated(hint)
                double_break = False
                for name in self.parameter.get_negatives(hint):
                    if transform:
                        name = transform(name)
                    if startswith(term, name):
                        trailing = term[len(name) :]
                        if self.parameter._is_bool_flag(hint):
                            implicit_value = False
                        elif is_nonetype(hint) or hint is None:
                            implicit_value = None
                        else:
                            implicit_value = create_empty_instance(resolve_optional(hint))
                        if trailing:
                            if trailing[0] == delimiter:
                                trailing = trailing[1:]
                                double_break = True
                                break
                        else:
                            return (), implicit_value
                if double_break:
                    break
            else:
                raise ValueError

        if not self._accepts_arbitrary_keywords:
            raise ValueError

        keys = self._normalize_trailing_keys(tuple(trailing.split(delimiter)))
        return keys, self._implicit_value_for_keys(keys) if implicit_value is UNSET else implicit_value

    def _implicit_value_for_keys(self, keys: tuple[str, ...]) -> Any:
        """:obj:`True` if the value under ``keys`` is a flag, e.g. for ``dict[str, bool]``, otherwise :obj:`~.UNSET`."""
        if self.token_count(keys)[0] == 0 and is_bool_flag(self._type_hint_for_key(keys[0])):
            return True
        return UNSET

    def _strip_negative_prefix(self, keys: tuple[str, ...]) -> tuple[str, ...] | None:
        """Remove a :attr:`.Parameter.negative_bool` prefix from the last of ``keys``; :obj:`None` if it has none.

        An explicit :attr:`.Parameter.negative` replaces the generated negatives, and names no key, so nothing matches.
        """
        parameter = Parameter.combine(self.parameter, *get_parameters(self._type_hint_for_key(keys[0]))[1])
        if parameter.negative is not None:
            return None
        assert isinstance(parameter.negative_bool, tuple)
        key = keys[-1]
        for prefix in sorted(parameter.negative_bool, key=len, reverse=True):
            if prefix and len(key) > len(prefix) and key.replace("_", "-").startswith(prefix.replace("_", "-")):
                return (*keys[:-1], key[len(prefix) :])
        return None

    def _match_index(self, index: int) -> tuple[tuple[str, ...], Any]:
        if self.index is None:
            raise ValueError
        elif self.field_info.kind is self.field_info.VAR_POSITIONAL:
            if index < self.index:
                raise ValueError
        elif index != self.index:
            raise ValueError
        return (), UNSET

    def append(self, token: Token):
        """Safely add a :class:`Token`."""
        if not self.parse:
            raise ValueError

        if self.parameter.count and self.tokens:
            # An explicit ``=value`` (marked by a non-empty ``value``) sets the count
            # and must be the flag's only occurrence; plain repeats may still sum.
            explicit = next((x for x in (token, *self.tokens) if x.value and x.implicit_value is not UNSET), None)
            if explicit is not None:
                raise RepeatArgumentError(
                    token=token,
                    msg=f'"{explicit.keyword}={explicit.value}" sets the count explicitly '
                    "and cannot be combined with other occurrences of the flag.",
                )

        if any(x.address == token.address for x in self.tokens):
            if self.parameter.allow_repeating is False:
                raise RepeatArgumentError(token=token)
            _, consume_all = self.token_count(token.keys)
            is_flag_repeat = any(
                self._is_whole_implicit_value(x) for x in (token, *self.tokens) if x.address == token.address
            )
            if self.parameter.allow_repeating is True:
                if is_flag_repeat:
                    # A flag replaces the whole value, including every element of a multi-token occurrence.
                    self.tokens = [x for x in self.tokens if x.keys != token.keys]
                elif not consume_all:
                    # "last wins" for scalar types — remove old tokens with same address
                    self.tokens = [x for x in self.tokens if x.address != token.address]
            elif (not consume_all or is_flag_repeat) and not self.parameter.count:
                raise RepeatArgumentError(token=token)

        if self.tokens:
            if bool(token.keys) ^ any(x.keys for x in self.tokens):
                raise MixedArgumentError(argument=self)
        self.tokens.append(token)

    def _assigned_flag_token(self, token: Token, implicit_value: Any) -> Token | None:
        """Convert a flag's explicit boolean assignment (e.g. ``--no-flag=true``) into the token it stands for.

        ``implicit_value`` is what the bare flag sets, as returned by :meth:`match`.
        Returns :obj:`None` if the assignment has no effect (e.g. ``--empty-list=false``).
        """
        try:
            assigned = _bool(bool, token.value)
        except CoercionError as e:
            if e.token is None:
                e.token = token
            if e.argument is None:
                e.argument = self
            raise
        if not assigned:
            if not isinstance(implicit_value, bool):
                return None
            implicit_value = not implicit_value
        return token.evolve(value="", implicit_value=implicit_value)

    def _is_whole_implicit_value(self, token: Token) -> bool:
        """Whether a flag's implicit value is this argument's complete value.

        ``False`` for an element of an iterable, like each ``--flag`` of a ``list[bool]``,
        and for a keyed token, whose value belongs to a sub-key.
        """
        value = token.implicit_value
        if value is UNSET or token.keys:
            return False
        if self.field_info.is_any and not self.parameter.converter:
            # ``self.hint`` reads these as ``str``, but any value is whole for ``Any``, except a list's ``null`` element.
            return not token._in_list
        hint = self.resolved_hint
        for member in get_args(hint) if is_union(hint) else (hint,):
            member = resolve_annotated(member)
            origin = get_origin(member) or member
            if not isinstance(origin, type):
                continue
            try:
                if isinstance(value, origin):
                    return True
            except TypeError:  # e.g. TypedDict and non-runtime Protocols reject isinstance.
                continue
        return False

    @property
    def has_tokens(self) -> bool:
        """This argument, or a child argument, has at least 1 parsed token."""  # noqa: D404
        return bool(self.tokens) or any(x.has_tokens for x in self.children)

    @property
    def children_recursive(self) -> "ArgumentCollection":
        from cyclopts.argument._collection import ArgumentCollection

        out = ArgumentCollection()
        for child in self.children:
            out.append(child)
            out.extend(child.children_recursive)
        return out

    def _claim_children_for_keyless_value(self):
        """A keyless value (e.g. ``--x`` on ``Foo | bool``) is the whole value; no ``--x.<field>`` may join it."""
        if any(child.has_tokens for child in self.children):
            raise self._keyless_and_keyed_error()
        for child in self.children_recursive:
            child._marked = True

    def _reject_value_with_subkeys(self, keyed_tokens: Iterable[tuple[tuple[str, ...], Token]]) -> None:
        """A key's value (e.g. ``--x.a`` on ``dict[str, int]``) is its whole value; no ``--x.a.<field>`` may join it."""
        tokens = dict(keyed_tokens)
        for keys in tokens:
            for i in range(1, len(keys)):
                if (token := tokens.get(keys[:i])) is not None:
                    raise self._keyless_and_keyed_error(token._option_name or token.keyword)

    def _keyless_and_keyed_error(self, name: str | None = None) -> CoercionError:
        name = name or self.name
        return CoercionError(
            msg=f"Cannot combine a value for {name} with its {name}.<field> options.",
            argument=self,
            target_type=self.hint,
        )

    def _expand_json_object_tokens(self, *, from_config: bool) -> bool:
        """Expand keyless JSON-object tokens into the fields they set; return whether one was an empty ``{}``.

        ``from_config`` enforces :attr:`.Parameter.allow_config` on those fields.
        """
        from cyclopts.argument._collection import ArgumentCollection, _decodes_json_object, update_argument_collection

        if not self.children:
            return False
        json_tokens, other_tokens = [], []
        for token in self.tokens:
            is_json = not token.keys and token.implicit_value is UNSET and _decodes_json_object(self, token.value)
            (json_tokens if is_json else other_tokens).append(token)
        if not json_tokens:
            return False

        explicit_empty_mapping = False
        self.tokens = other_tokens
        # A ``dict`` member takes the keys no class field matches (``match`` accepts them on ``self``).
        targets = (
            ArgumentCollection([self, *self.children_recursive])
            if self._mapping_member is not None
            else self.children_recursive
        )
        for token in json_tokens:
            parsed_json = self._decode_json_object(token)
            if parsed_json:
                update_argument_collection(
                    {self.name.lstrip("-"): parsed_json},
                    token.source,
                    targets,
                    root_keys=(),
                    allow_unknown=False,
                    key_prefix=self.keys,
                    from_config=from_config,
                )
            else:
                explicit_empty_mapping = True
                # Placeholder so ``has_tokens`` still reports this argument as supplied.
                self.tokens.append(token.evolve(value="", implicit_value={}))
        return explicit_empty_mapping

    def _parse_count(self, token: Token) -> int:
        """Parse an explicit count (``--verbose=3``, or a config/env value) from ``token.value``.

        Plain ``int()``: a count is a number of occurrences, so fractional values like ``"1.5"``
        are rejected rather than rounded (unlike general int coercion via ``_int``), as are negatives.
        """
        try:
            count = int(token.value)
        except ValueError:
            raise CoercionError(token=token, argument=self, target_type=int) from None
        if count < 0:
            raise CoercionError(token=token, argument=self, msg="Count values must be non-negative.")
        return count

    def _pydantic_validate(self, value: Any, hint: Any = UNSET, config: Any = None) -> Any:
        import pydantic

        hint = self.field_info.annotation if hint is UNSET else hint
        validate = pydantic.TypeAdapter(hint, config=config).validate_python
        # ``_json`` is keyed by python field names; ``by_name`` (pydantic>=2.11) lets aliased fields accept them.
        if parse_version(pydantic.__version__) >= (2, 11):
            return validate(value, by_name=True)
        return validate(value)

    def _pydantic_accepts(self, value: str) -> bool:
        """Whether this argument's type accepts the string, e.g. ``str | None``, with or without its constraints."""
        origin = get_origin(self.resolved_hint) or self.resolved_hint
        is_iterable = _abstract_to_concrete_type_mapping.get(origin, origin) in ITERABLE_TYPES
        for hint in (self.field_info.annotation, self.resolved_hint | None):
            # The model that allows arbitrary types isn't part of this argument's annotation.
            with suppress(Exception):
                self._pydantic_validate([value] if is_iterable else value, hint, {"arbitrary_types_allowed": True})
                return True
        return False

    def _split_rejected_json_lists(self, locations: Iterable[tuple[int | str, ...]]) -> dict | None:
        """Same as ``_json``, but JSON arrays at ``locations`` supply a list's elements; ``None`` if there are none.

        Only for a retry, since a model may accept the array as a single element (e.g. of ``list[tuple[int, int]]``).
        """
        data = self._json()
        arrays = {
            (*argument.keys[len(self.keys) :], *token.keys)
            for argument in self.children_recursive
            for token in argument.tokens
            # Only config tokens have an ``_option_name``; a config array already has one token per element.
            if token._option_name is None and argument._should_attempt_json_list(token, token.keys)
        }
        split = False
        for location in locations:
            node = data
            path: tuple[Any, ...] = ()
            for key in location:
                if not isinstance(node, dict) or key not in node:
                    continue  # E.g. the tag of a union, or an index.
                path += (key,)
                if path in arrays and isinstance(node[key], list):
                    arrays.remove(path)
                    node[key] = [
                        x for element in node[key] for x in (element if isinstance(element, list) else [element])
                    ]
                    split = True
                node = node[key]
        return data if split else None

    def _convert_pydantic(self):
        if self.has_tokens:
            import pydantic

            for child in self.children_recursive:
                if child.parameter.choices and child.has_tokens:
                    # Persist the canonicalized tokens so ``_json`` (and pydantic) see the
                    # listed spelling rather than the raw input (e.g. Enum ``RED`` -> ``red``).
                    child.tokens = child._validate_choices(child._expand_json_list_tokens(child.tokens))
            keyless_value = self._keyless_json_value()
            try:
                return self._pydantic_validate(self._json() if keyless_value is UNSET else keyless_value)
            except Exception as e:  # A user's validator may raise anything for a "none" that it doesn't expect.
                error = e

            # Pydantic doesn't read "none" as ``None``. Only a retry, since a model may accept the string itself.
            none_arguments = [
                x
                for x in (self, *self.children_recursive)
                if x._is_none_string and not x._pydantic_accepts(x.tokens[0].value)
            ]
            if none_arguments:
                for argument in none_arguments:
                    argument.tokens = [argument.tokens[0].evolve(implicit_value=None)]
                try:
                    return self._pydantic_validate(self._json() if keyless_value is UNSET else None)
                except pydantic.ValidationError as e:
                    error = e
                except Exception:  # E.g. a user's validator that doesn't handle ``None``.
                    pass
            if not isinstance(error, pydantic.ValidationError):
                raise error
            if keyless_value is UNSET:
                with suppress(Exception):
                    if data := self._split_rejected_json_lists(x["loc"] for x in error.errors()):
                        return self._pydantic_validate(data)
            self._handle_pydantic_validation_error(error, value=keyless_value)
        else:
            return UNSET

    def _convert(self, converter: Callable | None = None):
        if self.parameter.converter:
            converter = self.parameter.resolve_converter(self.hint)
        # Children build their own default converter so it carries their own name.
        child_converter = converter
        if converter is None:
            converter = partial(
                _convert_entry,
                name_transform=self.parameter.name_transform,
                name=self.names[0] if self.names else None,
                json_dict=self.parameter.json_dict,
                single_value=True,
            )

        assert converter is not None  # Ensure converter is set at this point

        def safe_converter(hint, tokens):
            # Use resolved hint (without Annotated wrapper) for error messages
            error_hint = resolve_annotated(hint)
            # For user-provided converters, resolve Optional so they receive the
            # non-None type (e.g., `int` instead of `int | None`).
            # This makes the user's converter simpler for common scenarios of ``CustomType | None``
            # Built-in convert() gets the full union for none-coercion support.
            converter_hint = resolve_optional(hint) if self.parameter.converter else hint
            if isinstance(tokens, dict):
                try:
                    return converter(converter_hint, tokens)  # pyright: ignore
                except (AssertionError, ValueError, TypeError) as e:
                    raise CoercionError(msg=e.args[0] if e.args else None, argument=self, target_type=error_hint) from e
            else:
                try:
                    # Detect bound methods (classmethods/instance methods)
                    if inspect.ismethod(converter):
                        # Call with just tokens - cls/self already bound
                        return converter(tokens)  # pyright: ignore[reportCallIssue]
                    else:
                        # Regular function - pass type and tokens
                        return converter(converter_hint, tokens)  # pyright: ignore[reportCallIssue]
                except CoercionError as e:
                    # Without a ``msg``, the generated message would blame this one token's value.
                    if e.token is None and e.msg is not None:
                        e.token = tokens[0]
                    raise
                except ValidationError as e:
                    # An error from a nested class already names its own field.
                    if e.token is None and e.argument is None:
                        e.token = tokens[0]
                    raise
                except (AssertionError, ValueError, TypeError) as e:
                    token = tokens[0] if len(tokens) == 1 else None
                    raise CoercionError(
                        msg=e.args[0] if e.args else None, argument=self, target_type=error_hint, token=token
                    ) from e

        if not self.parse:
            out = UNSET
        elif self._explicit_none:
            # The whole value is ``None``, so no child (e.g. a required field of ``Foo | None``) converts alone.
            for child in self.children_recursive:
                child._marked = True
            return None
        elif self.parameter.count:
            if not self.tokens:
                return UNSET  # Absent flag: leave the function's default alone.
            out = self._count_value()
        elif self._lone_null and self.children:
            # A ``null`` for a non-nullable class; its fields would otherwise each report missing.
            raise CoercionError(token=self.tokens[0].evolve(value="null"), argument=self, target_type=self.hint)
        elif not self.children:
            positional: list[Token] = []
            keyword = {}

            expanded_tokens = self._expand_json_list_tokens(self.tokens)
            if self.parameter.choices:
                expanded_tokens = self._validate_choices(expanded_tokens)
            self._reject_value_with_subkeys((token.keys, token) for token in expanded_tokens)
            for token in expanded_tokens:
                if self._is_whole_implicit_value(token):
                    assert len(expanded_tokens) == 1
                    return token.implicit_value

                if token.keys:
                    lookup = keyword
                    for key in token.keys[:-1]:
                        lookup = lookup.setdefault(key, {})
                    lookup.setdefault(token.keys[-1], []).append(token)
                else:
                    positional.append(token)

                if positional and keyword:  # pragma: no cover
                    raise MixedArgumentError(argument=self)

            # self.hint has Annotated stripped but Optional preserved for none-coercion.
            # For VAR_POSITIONAL/VAR_KEYWORD, self.hint has the tuple/dict wrapper.
            if positional:
                if self.field_info and self.field_info.kind is self.field_info.VAR_POSITIONAL:
                    hint = get_args(self.hint)[0]
                    # A bool consumes no token after its keyword, but a positional bool is one token.
                    tokens_per_element = max(self.token_count()[0], 1)
                    if len(positional) % tokens_per_element:
                        raise CoercionError(
                            msg=f"Incorrect number of arguments: expected multiple of {tokens_per_element} "
                            f"but got {len(positional)}.",
                            token=positional[0],
                            argument=self,
                        )
                    out = tuple(safe_converter(hint, values) for values in grouper(positional, tokens_per_element))
                else:
                    # ``self.hint`` reads ``Any`` as ``str``, which has no lists.
                    is_any_list = self.field_info.is_any and positional[0]._in_list and not self.parameter.converter
                    hint = Any if is_any_list else self.hint
                    out = safe_converter(hint, tuple(positional))
            elif keyword:
                if self.field_info and self.field_info.kind is self.field_info.VAR_KEYWORD and not self.keys:
                    value_hint = Any if self.field_info.is_any else get_args(self.hint)[1]
                    out = {key: safe_converter(value_hint, value) for key, value in keyword.items()}
                else:
                    out = safe_converter(self.hint, keyword)
            elif self.required:
                raise MissingArgumentError(argument=self)
            else:
                return UNSET
        else:
            data = {}
            out = UNSET
            if (
                self._enum_flag_type
                and is_union(self.hint)
                and not any(token.keys for token in self.tokens)
                and not any(child.has_tokens for child in self.children)
            ):
                # e.g. ``bool | MyFlag``; the other members need a chance at the tokens.
                # With ``--x.<key>`` tokens too, the Flag path below combines or rejects them.
                positional_tokens = self.tokens
                if len(positional_tokens) == 1 and self._is_whole_implicit_value(positional_tokens[0]):
                    return positional_tokens[0].implicit_value
                if positional_tokens:
                    return safe_converter(self.hint, tuple(positional_tokens))

            if self._enum_flag_type:
                out = self._enum_flag_type(0)

            if self._enum_flag_type and self.tokens:
                converted_flags = safe_converter(self._enum_flag_type, self.tokens)
                out |= reduce(operator.or_, converted_flags) if isinstance(converted_flags, list) else converted_flags

            # An explicitly-supplied empty mapping (e.g. ``x = {}`` in a config file, or
            # ``--x={}`` on the cli) means "instantiate from defaults", not "missing".
            explicit_empty_mapping = self._expand_json_object_tokens(from_config=False)

            if self._use_pydantic_type_adapter:
                return self._convert_pydantic()

            if self.tokens and not self._enum_flag_type:
                positional_tokens = [token for token in self.tokens if not token.keys]
                if any(isinstance(token.implicit_value, dict) for token in positional_tokens):
                    explicit_empty_mapping = True
                    positional_tokens = [
                        token for token in positional_tokens if not isinstance(token.implicit_value, dict)
                    ]
                if positional_tokens:
                    self._claim_children_for_keyless_value()
                if len(positional_tokens) == 1 and self._is_whole_implicit_value(positional_tokens[0]):
                    return positional_tokens[0].implicit_value
                if positional_tokens:
                    return safe_converter(self.hint, tuple(positional_tokens))

            supplied_keys = {child.keys[-1] for child in self.children if child.has_tokens}
            mapping = self._mapping_member
            if mapping is not None and (
                any(token.keys for token in self.tokens)
                or (supplied_keys and self._resolve_union_member(supplied_keys) is None)
            ):
                # Keys no single class branch takes (e.g. ``--x.z`` on ``Foo | dict[str, int]``).
                return safe_converter(mapping, self._claim_keyed_tokens())
            active_required = self._active_branch_required_keys(supplied_keys)
            for child in self.children:
                assert len(child.keys) == (len(self.keys) + 1)
                # For multi-branch unions, requiredness is decided per active branch rather
                # than by the (cross-branch, over-counting) static ``child.required``.
                child_required = child.keys[-1] in active_required if active_required is not None else child.required
                if child.has_tokens:
                    data[child.keys[-1]] = child.convert_and_validate(converter=child_converter)
                elif child_required:
                    obj = data
                    for k in child.keys:
                        try:
                            obj = obj[k]
                        except Exception:
                            raise MissingArgumentError(argument=child) from None
                    child._marked = True
                elif active_required is not None:
                    # Inactive-branch leaf of a multi-branch union: the parent owns the whole
                    # subtree, so mark it (and descendants) handled to stop the collection loop
                    # from converting it standalone and raising on its static ``required``.
                    child._marked = True
                    for descendant in child.children_recursive:
                        descendant._marked = True

            instantiate = bool(data) or explicit_empty_mapping
            self._run_missing_keys_checker(data, instantiate)

            member = None
            if self._union_branches and instantiate:
                # ``instantiate_from_dict`` cannot build a bare ``Union``; pick the branch
                # whose fields accept the supplied data.
                member = self._resolve_union_member(set(data))
                if member is None and not data:
                    # ``{}`` with no default-constructible branch: report the first branch's
                    # missing field, matching the declaration-order preference above.
                    raise MissingArgumentError(argument=self._first_branch_missing_children()[0])
                if member is None or (member is not self._enum_flag_type and out):
                    # Supplied fields span multiple branches / match no single one, or
                    # sibling-member fields were mixed with enum.Flag values.
                    raise CoercionError(
                        msg=f"Cannot determine which {get_hint_name(self.hint)} variant the supplied fields belong to.",
                        argument=self,
                        target_type=self.hint,
                    )

            if self._enum_flag_type and member in (None, self._enum_flag_type):
                out |= enum_flag_from_dict(self._enum_flag_type, data, self.parameter.name_transform)
                if not data and not self.tokens:
                    out = UNSET
            elif instantiate:
                # Use resolved_hint to get the actual class type (Optional stripped)
                out = instantiate_from_dict(member or self.resolved_hint, data)
            elif self.required:
                raise MissingArgumentError(argument=self)  # pragma: no cover
            else:
                out = UNSET

        return out

    def convert(self, converter: Callable | None = None):
        """Converts :attr:`tokens` into :attr:`value`.

        Parameters
        ----------
        converter: Callable | None
            Converter function to use. Overrides ``self.parameter.converter``

        Returns
        -------
        Any
            The converted data. Same as :attr:`value`.
        """
        if not self._marked:
            try:
                self.value = self._convert(converter=converter)
            except CoercionError as e:
                if e.argument is None:
                    e.argument = self
                if e.target_type is None:
                    e.target_type = self.hint
                raise
            except CycloptsError as e:
                if e.argument is None:
                    e.argument = self
                raise

        return self.value

    def validate(self, value):
        """Validates provided value.

        Parameters
        ----------
        value:
            Value to validate.

        Returns
        -------
        Any
            The converted data. Same as :attr:`value`.
        """
        assert isinstance(self.parameter.validator, tuple)

        # Only use pydantic validation if pydantic v2+ is available.
        # Pydantic v1 has an incompatible API (e.g. no TypeAdapter).
        if "pydantic" in sys.modules:
            import pydantic

            pydantic_version = parse_version(pydantic.__version__)
            if pydantic_version < (2,):
                pydantic = None
        else:
            pydantic = None

        def validate_pydantic(hint, val):
            if not pydantic:
                return
            if self._use_pydantic_type_adapter:
                return

            try:
                pydantic.TypeAdapter(hint).validate_python(val)
            except pydantic.ValidationError as e:
                self._handle_pydantic_validation_error(e)
            except pydantic.PydanticUserError:
                pass

        def _resolve(validator, hint):
            if isinstance(validator, str):
                validator = getattr(hint, validator)
            return validator

        invalid: dict[str, Any] = {}  # The entry of ``*args`` or ``**kwargs`` being validated.
        try:
            if (
                not self.keys
                and self.field_info
                and self.field_info.kind is self.field_info.VAR_KEYWORD
                and self._accepts_arbitrary_keywords
            ):
                hint = resolve_optional(get_args(self.hint)[1])
                for validator in self.parameter.validator:
                    validator = _resolve(validator, hint)
                    is_method = inspect.ismethod(validator)
                    for key, val in value.items():
                        invalid = {
                            "value": val,
                            "token": next((token for token in self.tokens if token.keys[:1] == (key,)), None),
                        }
                        if is_method:
                            validator(val)  # pyright: ignore[reportCallIssue]
                        else:
                            validator(hint, val)
                invalid = {}
                validate_pydantic(dict[str, self.field_info.annotation], value)
            elif self.field_info and self.field_info.kind is self.field_info.VAR_POSITIONAL:
                hint = resolve_optional(get_args(self.hint)[0])
                for validator in self.parameter.validator:
                    validator = _resolve(validator, hint)
                    is_method = inspect.ismethod(validator)
                    for val in value:
                        invalid = {"value": val}
                        if is_method:
                            validator(val)  # pyright: ignore[reportCallIssue]
                        else:
                            validator(hint, val)
                invalid = {}
                validate_pydantic(tuple[self.field_info.annotation, ...], value)
            else:
                # Validators, like custom converters, receive the Optional-stripped type.
                hint = resolve_optional(self.hint)
                for validator in self.parameter.validator:
                    validator = _resolve(validator, hint)
                    if inspect.ismethod(validator):
                        validator(value)
                    else:
                        validator(hint, value)
                validate_pydantic(self.field_info.annotation, value)
        except (AssertionError, ValueError, TypeError) as e:
            raise ValidationError(exception_message=e.args[0] if e.args else "", argument=self, **invalid) from e

    def convert_and_validate(self, converter: Callable | None = None):
        """Converts and validates :attr:`tokens` into :attr:`value`.

        Parameters
        ----------
        converter: Callable | None
            Converter function to use. Overrides ``self.parameter.converter``

        Returns
        -------
        Any
            The converted data. Same as :attr:`value`.
        """
        val = self.convert(converter=converter)
        if val is not UNSET:
            self.validate(val)
        elif self.field_info.default is not FieldInfo.empty:
            self.validate(self.field_info.default)
        return val

    def token_count(self, keys: tuple[str, ...] = (), upcoming_tokens: "Sequence[Token] | None" = None):
        """The number of string tokens this argument consumes.

        Parameters
        ----------
        keys: tuple[str, ...]
            The **python** keys into this argument.
            If provided, returns the number of string tokens that specific
            data type within the argument consumes.
        upcoming_tokens: Sequence[Token] | None
            Optional sequence of upcoming CLI Token objects for token-aware parsing.

        Returns
        -------
        int
            Number of string tokens to create 1 element.
        consume_all: bool
            :obj:`True` if this data type is iterable.
        """
        if self.parameter.count:
            return 0, False

        # E.g. the type of the field ``size`` for ``("a", "size")`` into a ``dict[str, Model]``.
        hint = _hint_at_keys(self._type_hint_for_key(keys[0]), keys[1:]) if keys else self.hint

        # Check for explicit n_tokens override
        # This applies to values at any level: root values (keys=()) or nested values (keys=(...))
        # For example, **kwargs: Annotated[str, Parameter(n_tokens=2)] means each kwarg value needs 2 tokens
        if self.parameter.n_tokens is not None:
            if self.parameter.n_tokens == -1:
                return 1, True
            else:
                # Determine consume_all based on the hint at the requested level
                # by recursively calling token_count on the hint.
                # We ignore the token count from the recursive call and use our explicit n_tokens
                _, consume_all_from_type = token_count(hint)
                return self.parameter.n_tokens, consume_all_from_type

        if self._enum_flag_type and not keys:
            return 1, True
        tokens_per_element, consume_all = token_count(
            hint, upcoming_tokens=upcoming_tokens, json_dict=self.parameter.json_dict
        )
        if len(keys) > 1:
            # Only a first-level key is a flag for a bool; a deeper one takes a value (``--x.a.b true``).
            tokens_per_element = max(tokens_per_element, 1)
        return tokens_per_element, consume_all

    def _scalar_hint(self, keys: tuple[str, ...] = ()) -> Any:
        """The type under ``keys`` if it only takes a single value, so a config array can't bind to it; else ``None``."""
        if (
            not keys
            and self._keyless_members
            and self._use_pydantic_type_adapter
            and not any(getattr(member, "__pydantic_root_model__", False) for member, _ in self._union_branches)
        ):
            # The TypeAdapter never builds the model from keyless values, so only a keyless member could take the array.
            return self.hint if all(takes_scalar(m) for m in self._keyless_members) else None
        count, consume_all = self.token_count(keys)
        if count > 1 or consume_all:
            return None
        # ``self.hint`` reads ``Any`` as ``str``; arrays still bind to ``Any`` as before.
        hint = _hint_at_keys(Any if self.field_info.is_any else self.hint, keys)
        return hint if takes_scalar(hint) else None

    @property
    def _negatives_hint(self):
        # Mirrors ``field_info.annotation`` but substitutes ``type(default)`` when
        # there is no annotation, so an unannotated ``foo=False`` is treated as
        # ``bool`` for negative-flag purposes. Unlike ``self.hint``, this preserves
        # ``Optional`` / unions, which ``negative_none`` depends on.
        hint = self.field_info.annotation
        if hint is inspect.Parameter.empty or resolve(hint) is Any:
            default = self.field_info.default
            if default is not inspect.Parameter.empty and default is not None:
                hint = type(default)
        return resolve_annotated(hint)

    @property
    def negatives(self):
        """Negative flags from :meth:`.Parameter.get_negatives`.

        For ``**kwargs``, only the :attr:`.Parameter.negative_bool` prefixes that apply to its keys.
        """
        if self.field_info.kind is self.field_info.VAR_KEYWORD and self._accepts_arbitrary_keywords:
            if self.parameter.negative is not None or self._implicit_value_for_keys(("[KEYWORD]",)) is UNSET:
                return ()
            return evolve(self.parameter, negative_alias=None).get_negatives(bool)
        return self.parameter.get_negatives(self._negatives_hint)

    @property
    def name(self) -> str:
        """The **first** provided name this argument goes by."""
        return self.names[0]

    @property
    def positives(self) -> tuple[str, ...]:
        """Names the argument goes by, excluding :attr:`negatives`."""
        assert isinstance(self.parameter.name, tuple)
        return self.parameter.name

    @property
    def names(self) -> tuple[str, ...]:
        """Names the argument goes by (both positive and negative)."""
        return self.positives + self.negatives

    def env_var_split(self, value: str, delimiter: str | None = None) -> list[str]:
        """Split a given value with :meth:`.Parameter.env_var_split`."""
        # A custom splitter only has to accept ``(type_, val)``, so ``delimiter`` is passed only when given.
        if delimiter is None:
            return self.parameter.env_var_split(self.hint, value)
        return self.parameter.env_var_split(self.hint, value, delimiter=delimiter)

    def _split_env_value(self, value: str, keys: tuple[str, ...] = ()) -> list[str]:
        """Split an environment-variable value into token values.

        A JSON-looking value is a single token (mirrors the CLI path); otherwise it is split per
        :meth:`.Parameter.env_var_split` (e.g. whitespace for iterables, ``os.pathsep`` for path iterables).
        """
        if self._should_attempt_json_dict([value]) or self._should_attempt_json_list([value], keys):
            return [value]
        if keys:
            # E.g. split by ``list[str]`` for a key of a ``dict[str, list[str]]``, not by the dict type.
            hint = _hint_at_keys(self._type_hint_for_key(keys[0]), keys[1:])
            return self.parameter.env_var_split(hint, value)
        return self.env_var_split(value)

    @property
    def show(self) -> bool:
        """Show this argument on the help page.

        If an argument has child arguments, don't show it on the help-page, unless a union
        member takes a keyless value (e.g. ``--x``/``--no-x`` on ``Foo | bool``).
        Returns False for arguments that won't be parsed (including underscore-prefixed params).
        """
        if self.children and not self._keyless_members:
            return False
        if self.parameter.show is not None:
            # User explicitly set show
            return self.parameter.show
        if not self.parameter.name and not self.field_info.is_positional_only:
            # Nothing to render (e.g. PEP-692 Unpack[EmptyTypedDict] kwargs parent).
            return False
        # Default to whether this argument is parsed
        return self.parse

    @property
    def _is_flag_composite(self) -> bool:
        """A composite whose only keyless member is ``bool``, so a bare ``--x`` consumes no value."""
        return bool(self.children) and self._keyless_members == (bool,)

    @property
    def parse(self) -> bool:
        """Whether this argument should be parsed from CLI tokens.

        If ``Parameter.parse`` is a regex pattern, parse if the pattern matches
        the field name; otherwise don't parse.
        """
        if self.parameter.parse is None:
            return True
        if isinstance(self.parameter.parse, re.Pattern):
            return bool(self.parameter.parse.search(self.field_info.name))
        return bool(self.parameter.parse)

    @property
    def required(self) -> bool:
        """Whether or not this argument requires a user-provided value."""
        if self.parameter.required is None:
            return self.field_info.required
        else:
            return self.parameter.required

    def is_positional_only(self) -> bool:
        return self.field_info.is_positional_only

    def is_var_positional(self) -> bool:
        return self.field_info.kind == self.field_info.VAR_POSITIONAL

    def is_flag(self) -> bool:
        """Check if this argument is a flag (consumes no CLI tokens).

        Flags are arguments that don't consume command-line tokens after the option name.
        They typically have implicit values (e.g., `--verbose` for bool, `--no-items` for list).

        Returns
        -------
        bool
            True if the argument consumes zero tokens from the command line.

        Examples
        --------
        >>> from cyclopts import Parameter
        >>> bool_arg = Argument(hint=bool, parameter=Parameter(name="--verbose"))
        >>> bool_arg.is_flag()
        True
        >>> str_arg = Argument(hint=str, parameter=Parameter(name="--name"))
        >>> str_arg.is_flag()
        False
        """
        return self.token_count() == (0, False)

    def _explicit_choices(self) -> tuple[str, ...]:
        """Resolve ``Parameter.choices`` to strings; empty when not set."""
        choices = self.parameter.choices
        if not choices:
            return ()
        if isinstance(choices, tuple):
            return choices
        return tuple(get_choices_from_hint(choices, self.parameter.name_transform))  # pyright: ignore[reportArgumentType]

    def _expand_json_list_tokens(self, tokens: Sequence[Token]) -> list[Token]:
        """Split JSON-list tokens into one token per element."""
        out = []
        empty_lists = []
        for token in tokens:
            if _is_class_field(self.hint, token.keys) or not self._should_attempt_json_list(token, token.keys):
                out.append(token)
                continue
            count, _ = self.token_count(token.keys)
            # Only config tokens have an ``_option_name``; a config array already has one token per element.
            is_element = token._option_name is not None
            if is_element and token.keys and count <= 1:
                out.append(token)
                continue
            import json

            try:
                parsed_json = json.loads(token.value)
            except json.JSONDecodeError as e:
                raise CoercionError(token=token, target_type=self.hint) from e
            if not isinstance(parsed_json, list):
                raise CoercionError(token=token, target_type=self.hint)
            if not parsed_json:
                out.append(token.evolve(value="", implicit_value=[]))
                if not is_element and self.field_info.kind is not self.field_info.VAR_POSITIONAL:
                    empty_lists.append(out[-1])
            hint = _hint_at_keys(self.hint, token.keys)
            for element in _flatten_json_list(hint, parsed_json, count, token, is_element=is_element):
                if element is None:
                    out.append(token.evolve(value="", implicit_value=element))
                elif isinstance(element, dict):
                    out.append(token.evolve(value=json.dumps(element)))
                else:
                    out.append(token.evolve(value=str(element)))
        for token in empty_lists:
            # ``[]`` adds nothing to other values for the same key.
            if sum(x.keys == token.keys for x in out) > 1:
                out.remove(token)
        return out

    def _validate_choices(self, tokens: Sequence[Token]) -> list[Token]:
        """Reject tokens outside ``Parameter.choices``; rewrite matches to the listed spelling.

        Runs before the converter so it only ever sees a listed choice. When an ``Enum`` is
        involved (in ``choices`` or the type hint) matching follows :func:`get_enum_member`:
        ``name_transform`` is applied to both sides, and an exact match is preferred.
        """
        choices = self._explicit_choices()
        explicit = self.parameter.choices
        normalize = (
            self.parameter.name_transform
            if (not isinstance(explicit, tuple) and contains_enum(explicit)) or contains_enum(self.hint)
            else str
        )
        # Reversed so that the first of several choices with the same normalized name is used.
        lookup = {normalize(choice): choice for choice in reversed(choices)}
        out = []
        for token in tokens:
            # A non-keyed token on a dict-like leaf is not a single value; let the converter report it.
            if token.implicit_value is not UNSET or (self._accepts_keywords and not token.keys):
                out.append(token)
                continue
            try:
                canonical = token.value if token.value in choices else lookup[normalize(token.value)]
            except KeyError:
                raise CoercionError(token=token, argument=self, target_type=Literal[choices]) from None  # pyright: ignore
            out.append(token if canonical == token.value else token.evolve(value=canonical))
        return out

    def get_choices(self, force: bool = False) -> tuple[str, ...] | None:
        """Choices for the help page and shell completion.

        ``Parameter.choices`` takes precedence; otherwise derived from the type hint.

        Extracts choices from Literal types, Enum types, and Union types containing them.
        Respects the Parameter.show_choices setting unless force=True.

        Parameters
        ----------
        force : bool
            If True, return choices even when show_choices=False.
            Used by shell completion to always provide choices.

        Returns
        -------
        tuple[str, ...] | None
            Tuple of choice strings if choices exist and should be shown, None otherwise.

        Examples
        --------
        >>> argument = Argument(hint=Literal["dev", "staging", "prod"], parameter=Parameter(show_choices=True))
        >>> argument.get_choices()
        ('dev', 'staging', 'prod')
        >>> argument = Argument(hint=Literal["dev", "staging", "prod"], parameter=Parameter(show_choices=False))
        >>> argument.get_choices()  # Returns None for help text
        >>> argument.get_choices(force=True)  # Returns choices for completion
        ('dev', 'staging', 'prod')
        """
        if not force and not self.parameter.show_choices:
            return None
        if explicit := self._explicit_choices():
            return explicit
        choices = get_choices_from_hint(self.hint, self.parameter.name_transform)
        return tuple(choices) if choices else None

    def get_completions(self, context: Any) -> list[tuple[str, str]] | None:
        """Run this argument's :attr:`.Parameter.completer` (invoked as ``completer(context)``) at completion time.

        Unlike :meth:`get_choices` (static values from the type hint), this runs
        a user callback. Returns ``None`` if no completer is set, else a list of
        ``(value, description)`` tuples (see :attr:`.Parameter.completer` for the
        accepted return shapes).
        """
        from cyclopts.completion._engine import normalize_completions

        completer = self.parameter.completer
        if completer is None:
            return None
        return normalize_completions(completer(context))

    def _claim_keyed_tokens(self) -> dict[str, Any]:
        """Every token under this argument, nested by key like ``--x.a.b``; claims all children.

        Keys are as typed (``--x.my-field`` gives ``my-field``) and in input order, like a plain ``dict``.
        """
        keyed_tokens = []
        for argument in (self, *self.children_recursive):
            argument._marked = True
            for token in argument.tokens:
                keys = argument.keys[len(self.keys) :] + token.keys
                if not keys:
                    continue  # e.g. the placeholder of an explicit ``{}``
                name = token._option_name or token.keyword or ""
                with suppress(ValueError):
                    # A negative (``--x.no-flag``) keeps the field key; ``{"no-flag": False}`` would invert it.
                    if argument is not self and argument.match(name)[1] in (UNSET, True):
                        keys = self.match(name)[0]
                keyed_tokens.append((keys, token))

        self._reject_value_with_subkeys(keyed_tokens)
        out: dict[str, Any] = {}
        for keys, token in sorted(keyed_tokens, key=lambda item: item[1]._order):
            node = out
            for key in keys[:-1]:
                node = node.setdefault(key, {})
            node.setdefault(keys[-1], []).append(token)
        return out

    def _keyless_json_value(self) -> Any:
        """The whole value given without keys (e.g. ``--x`` or ``--x=false`` on ``Model | bool``); ``UNSET`` if none.

        ``_json`` decodes JSON objects, so those don't count.
        """
        keyless = [token for token in self.tokens if not token.keys and not _is_json_object_token(token)]
        if not keyless:
            return UNSET
        self._claim_children_for_keyless_value()
        if len(keyless) != len(self.tokens):
            raise self._keyless_and_keyed_error()
        values = [token.value if token.implicit_value is UNSET else token.implicit_value for token in keyless]
        return values[0] if len(values) == 1 else values

    def _count_value(self) -> int:
        # Config and env tokens carry only a string ``value``; parse it like ``--verbose=3``.
        total = 0
        for token in self.tokens:
            if token.implicit_value is UNSET:
                total += self._parse_count(token)
            elif isinstance(token.implicit_value, int):
                total += token.implicit_value
            else:
                # ``null`` or an empty list/dict from a config; neither is a count.
                value = "null" if token.implicit_value is None else str(token.implicit_value)
                raise CoercionError(token=token.evolve(value=value), argument=self, target_type=self.hint)
        return total

    def _json(self) -> dict:
        """Convert argument to be json-like for pydantic.

        All values will be str/list/dict. JSON-serialized strings (from sources
        like config files or environment variables) are deserialized back to their
        original dict/list structure.
        """
        out = {}
        if self._accepts_keywords:
            keyed_tokens: dict[tuple[str, ...], list[Token]] = {}
            for token in self.tokens:
                if not token.keys:
                    # A whole-value mapping: an explicit ``{}`` from a config file, or a JSON object
                    # given to a nested field (the top-level argument decodes its own before this).
                    out.update(self._decode_json_object(token))
                    continue
                keyed_tokens.setdefault(token.keys, []).append(token)
            self._reject_value_with_subkeys((keys, tokens[0]) for keys, tokens in keyed_tokens.items())
            for keys, tokens in keyed_tokens.items():
                node = out
                for key in keys[:-1]:
                    node = node.setdefault(key, {})
                node[keys[-1]] = self._json_value_at_keys(keys, tokens)
        for child in self.children:
            child._marked = True
            if not child.has_tokens:
                continue
            keys = child.keys[len(self.keys) :]
            # Use resolved_hint for checking iterable types (e.g., list[str] | None -> list[str])
            origin = get_origin(child.resolved_hint) or child.resolved_hint
            if child._explicit_none:
                out[keys[0]] = None
            elif child.parameter.count:
                out[keys[0]] = child._count_value()
            elif child._accepts_keywords:
                if (value := child._keyless_json_value()) is not UNSET:
                    out[keys[0]] = value
                    continue
                result = child._json()
                if result or any(not token.keys for token in child.tokens):
                    out.setdefault(keys[0], {}).update(result)
            elif _abstract_to_concrete_type_mapping.get(origin, origin) in ITERABLE_TYPES:
                elements = out.setdefault(keys[-1], [])
                for token in child.tokens:
                    if token.implicit_value is not UNSET:
                        if is_iterable(token.implicit_value):  # An empty container (``--empty-*``, ``[]``, or ``{}``).
                            elements.extend(token.implicit_value)
                        else:
                            elements.append(token.implicit_value)
                    else:
                        value = token.value
                        # Deserialize JSON strings (from update_argument_collection) back to dict/list
                        if isinstance(value, str) and value.strip() and value.strip()[0] in ("{", "["):
                            import json

                            try:
                                value = json.loads(value)
                            except json.JSONDecodeError:
                                pass
                        elements.append(value)
            else:
                token = child.tokens[0]
                out[keys[0]] = token.value if token.implicit_value is UNSET else token.implicit_value
        return out

    def _json_value_at_keys(self, keys: tuple[str, ...], tokens: list[Token]) -> Any:
        """The json-like value under ``keys`` (e.g. for ``dict[str, list[int]]``), given by all of ``tokens``."""
        values = [token.value if token.implicit_value is UNSET else token.implicit_value for token in tokens]
        hint = _hint_at_keys(self.hint, keys)
        resolved_hint = resolve(hint)
        origin = get_origin(resolved_hint) or resolved_hint
        if len(values) == 1 and (
            _abstract_to_concrete_type_mapping.get(origin, origin) not in ITERABLE_TYPES
            or isinstance(values[0], list | dict)  # An empty container from a config.
            or (values[0] is None and _admits_none(hint))
        ):
            return values[0]
        if not any(contains_hint(arg, _TEXT_TYPES) for arg in get_args(resolved_hint)):
            import json

            # Arrays and tables inside a config's array arrive as JSON; see ``update_argument_collection``.
            for i, value in enumerate(values):
                if isinstance(value, str) and value.startswith(("[", "{")):
                    with suppress(json.JSONDecodeError):
                        values[i] = json.loads(value)
        return values

    def _decode_json_object(self, token: Token) -> dict:
        if isinstance(token.implicit_value, dict):
            return token.implicit_value
        import json

        try:
            data = json.loads(token.value)
        except json.JSONDecodeError as e:
            raise CoercionError(token=token, target_type=self.hint, argument=self) from e
        if not isinstance(data, dict):
            raise CoercionError(token=token, target_type=self.hint, argument=self)
        _validate_json_extra_keys(data, self.resolved_hint, token)
        return data

    def _resolve_missing_keys(self, data) -> "list[tuple[tuple[str, ...], Argument | None]]":
        """Map each required-but-absent key reported by the checker to its child ``Argument``.

        Non-raising core shared by :meth:`_run_missing_keys_checker` (the conversion-time
        error path) and :meth:`_missing_children` (the read-only query path). The checker
        only inspects ``set(data)`` — the keys — so the values in ``data`` are irrelevant.

        Returns a list of ``(full_keys, argument)`` pairs in checker order; ``argument`` is
        ``None`` for a required key that maps to no Cyclopts-accessible child.
        """
        if not self._missing_keys_checker:
            return []
        out = []
        for key in self._missing_keys_checker(self, data):
            keys = self.keys + (key,)
            matched = self.children.filter_by(keys_prefix=keys)
            out.append((keys, matched[0] if matched else None))
        return out

    def _union_candidate_branches(self, supplied_keys: "set[str]") -> "list[tuple[Any, set[str]]]":
        """Branches that can fully account for ``supplied_keys`` (i.e. ``supplied ⊆ branch``).

        These are the ``Union`` members the user could be completing; a branch that doesn't
        contain every supplied field can't be the intended one. Yields ``(member, required_keys)``
        — the only branch information either caller needs. Returns ``[]`` when the supplied
        fields span multiple branches (over-supplied / ambiguous input) or when this is not a
        multi-branch ``Union``. In declaration order.
        """
        return [
            (member, {k for k, v in fis.items() if v.required})
            for member, fis in self._union_branches
            if supplied_keys <= set(fis)
        ]

    def _active_branch_required_keys(self, supplied_keys: "set[str]") -> "set[str] | None":
        """Required child keys still owed by the chosen branch of a multi-branch ``Union``.

        Picks among the candidate branches (see :meth:`_union_candidate_branches`): if any is
        already fully satisfied, nothing is owed (``set()``); otherwise the candidate closest
        to completion (fewest missing required fields, ties broken by declaration order) guides
        which fields are still required. This convergent guidance means the prompt loop fills
        the same branch that :meth:`_resolve_union_member` later instantiates. Supplying one
        ``Union`` member's fields never demands a sibling member's
        required fields. Returns ``None`` when :attr:`hint` is not a multi-branch ``Union``
        (caller falls back to the static :attr:`Argument.required` per child).
        """
        if not self._union_branches:
            return None
        if not supplied_keys:
            # Nothing supplied: the user hasn't committed to a branch, so don't demand any
            # particular one. Total omission is handled by the composite-level required check.
            return set()
        candidates = self._union_candidate_branches(supplied_keys)
        if not candidates:  # ambiguous/over-supplied: owe nothing, let instantiation error cleanly
            return set()
        required_per_candidate = [required for _, required in candidates]
        if any(required <= supplied_keys for required in required_per_candidate):
            return set()  # a complete branch exists
        return min(required_per_candidate, key=lambda required: len(required - supplied_keys))

    def _resolve_union_member(self, data_keys: "set[str]"):
        """The ``Union`` member to instantiate given the converted ``data_keys``.

        Picks the first candidate branch (``data ⊆ branch``) whose required fields are all
        present, since :func:`instantiate_from_dict` cannot instantiate a bare ``Union``.
        Returns ``None`` if no branch is satisfied (caller raises a clean error).
        """
        for member, required in self._union_candidate_branches(data_keys):
            if required <= data_keys:
                return member
        return None

    def _missing_children(self) -> "list[Argument]":
        """Direct child arguments the checker reports as required-and-absent (non-raising).

        Builds the provided-key set from token presence rather than converted values, so it
        can be called before/without conversion. When no child currently has a token (a
        fully-omitted composite) the checker returns every required child. For multi-branch
        ``Union`` composites, requiredness is branch-aware (see
        :meth:`_active_branch_required_keys`).

        Special case: a *required* multi-branch ``Union`` with no supplied fields hasn't
        committed to a branch, so :meth:`_active_branch_required_keys` owes nothing — which
        would leave an interactive prompt loop blind to a value it must collect. Default to
        the first branch's required fields so the loop converges on (and instantiates) it,
        matching the declaration-order preference of :meth:`_resolve_union_member`. This
        read-only query path only; conversion still errors on the composite itself.
        """
        supplied_keys = {child.keys[-1] for child in self.children if child.has_tokens}
        if self._union_branches and self.required and not supplied_keys:
            return self._first_branch_missing_children()
        active_required = self._active_branch_required_keys(supplied_keys)
        if active_required is not None:
            return [child for child in self.children if not child.has_tokens and child.keys[-1] in active_required]
        data = dict.fromkeys(supplied_keys)
        return [argument for _, argument in self._resolve_missing_keys(data) if argument is not None]

    def _first_branch_missing_children(self) -> "list[Argument]":
        first_branch_required = {k for k, v in self._union_branches[0][1].items() if v.required}
        return [child for child in self.children if not child.has_tokens and child.keys[-1] in first_branch_required]

    def _run_missing_keys_checker(self, data, instantiate: bool):
        if not self._missing_keys_checker or not (self.required or instantiate):
            return
        for keys, argument in self._resolve_missing_keys(data):
            if argument is not None:
                raise MissingArgumentError(argument=argument)
            missing_description = self.field_info.names[0] + "->" + "->".join(keys)
            raise ValueError(
                f'Required field "{missing_description}" is not accessible by Cyclopts; possibly due to conflicting POSITIONAL/KEYWORD requirements.'
            )

    def _handle_pydantic_validation_error(self, exc, value: Any = UNSET):
        import pydantic

        error = exc.errors()[0]
        if error["type"] == "missing":
            loc = error["loc"]

            # Pydantic includes list indices in loc for list-element errors
            # (e.g. ("animals", 0, "dog", "name")). Cyclopts doesn't model list
            # items as individual Arguments, so no prefix-match can correctly
            # map — fall through to the native pydantic error, which shows the
            # full nested path.
            if not any(isinstance(part, int) for part in loc):
                candidate = tuple(loc)
                while candidate:
                    missing_arguments = self.children_recursive.filter_by(keys_prefix=self.keys + candidate)
                    # An Argument that already has tokens cannot be "missing";
                    # the stripping heuristic has wandered into a populated sibling.
                    missing_arguments = [a for a in missing_arguments if not a.tokens]
                    if missing_arguments:
                        raise MissingArgumentError(argument=missing_arguments[0]) from exc
                    if len(candidate) == 1:
                        break
                    # For discriminated unions pydantic prepends the discriminator
                    # value (e.g. loc=("cat", "rainbow")). Strip leading elements
                    # until we find a real child Argument.
                    candidate = candidate[1:]
            # Fall through to ValidationError.

        if isinstance(exc, pydantic.ValidationError):
            raise ValidationError(exception_message=str(exc), argument=self, value=value) from exc
        else:
            raise exc


def _is_json_object_token(token: Token) -> bool:
    return isinstance(token.implicit_value, dict) or (
        token.implicit_value is UNSET and token.value.lstrip().startswith("{")
    )


def _fields_by_name(
    hint: Any, name_transform: Callable[[str], str]
) -> dict[str, tuple[tuple[str, ...], Any, Callable[[str], str]]]:
    """Map each name that a field of ``hint`` goes by to its python keys, annotation, and ``name_transform``.

    The names on the help page take precedence over the names of the field itself, which a config may also use.
    """
    hint, parameter = Parameter.from_annotation(hint, Parameter(name_transform=name_transform))
    inherited = Parameter(name_transform=parameter.name_transform)
    hint = resolve_optional(resolve(hint))
    shown = {}
    fallback = {}
    for member in get_args(hint) if is_union(hint) else (hint,):
        try:
            field_infos = get_field_infos(member)
        except Exception:  # E.g. an unresolved forward reference.
            continue
        for key, field_info in field_infos.items():
            _, field_parameter = Parameter.from_annotation(field_info.annotation, inherited)
            transform = field_parameter.name_transform
            match = ((key,), field_info.annotation, transform)
            for name in resolve_field_names(field_parameter, field_info):
                if name == "*":
                    for child_name, (keys, *child) in _fields_by_name(field_info.annotation, transform).items():
                        shown.setdefault(child_name, ((key, *keys), *child))
                else:
                    shown.setdefault(name, match)
            for name in (*map(transform, field_info.names), *field_info.names, key):
                fallback.setdefault(name, match)
    return fallback | shown


def _hint_at_keys(hint: Any, keys: tuple[str, ...]) -> Any:
    """The type a config value under ``keys`` binds to, e.g. ``int`` for ``dict[str, int]`` and ``("k",)``."""
    for key in keys:
        hint = resolve(hint)
        if is_class_and_subclass(get_origin(hint) or hint, Mapping) and not is_typeddict(hint):
            args = get_args(hint)
            hint = args[1] if len(args) == 2 else Any
        elif not is_union(hint) and (field_info := get_field_infos(hint).get(key)):
            hint = field_info.annotation
        else:
            return Any
    return hint


def _is_class_field(hint: Any, keys: tuple[str, ...]) -> bool:
    """Whether ``keys`` lead to a field of a class below a dict key, whose own arguments expand its tokens."""
    return any(is_structured_type(resolve(_hint_at_keys(hint, keys[:i]))) for i in range(1, len(keys)))
