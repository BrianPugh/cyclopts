import inspect
import sys
from typing import (  # noqa: F401
    Annotated,
    Any,
    ClassVar,
    Optional,
    Self,
    TypeVar,
    get_args,
    get_origin,
    get_type_hints,
)

import attrs
from attrs import field

from cyclopts.annotations import (
    NotRequired,
    Required,
    get_type_vars,
    is_annotated,
    is_attrs,
    is_dataclass,
    is_enum,
    is_enum_flag,
    is_generic_class_alias,
    is_namedtuple,
    is_pydantic,
    is_pydantic_leaf,
    is_pydantic_secret,
    is_type_qualifier,
    is_typeddict,
    is_union,
    resolve,
    resolve_annotated,
    substitute_type_vars,
)
from cyclopts.utils import UNSET, is_builtin

POSITIONAL_OR_KEYWORD = inspect.Parameter.POSITIONAL_OR_KEYWORD
POSITIONAL_ONLY = inspect.Parameter.POSITIONAL_ONLY
KEYWORD_ONLY = inspect.Parameter.KEYWORD_ONLY
VAR_POSITIONAL = inspect.Parameter.VAR_POSITIONAL
VAR_KEYWORD = inspect.Parameter.VAR_KEYWORD


def _replace_annotated_type(src_type, dst_type):
    """Replace the innermost type of ``src_type`` with ``dst_type``, keeping all ``Annotated`` metadata.

    Wrappers between the ``Annotated`` layers (type aliases, ``Optional``, type qualifiers, ...) are dropped.
    """
    src_type = resolve(src_type, annotated=False)
    if is_annotated(src_type):
        inner, *metadata = get_args(src_type)
        return Annotated[(_replace_annotated_type(inner, dst_type), *metadata)]  # pyright: ignore
    return dst_type


@attrs.define
class FieldInfo:
    """Extension of :class:`inspect.Parameter`."""

    names: tuple[str, ...] = ()
    kind: inspect._ParameterKind = inspect.Parameter.POSITIONAL_OR_KEYWORD

    required: bool = field(kw_only=True, default=False)
    default: Any = field(default=inspect.Parameter.empty, kw_only=True)
    annotation: Any = field(default=inspect.Parameter.empty, kw_only=True)

    help: str | None = field(default=None, kw_only=True)
    """Can be populated by additional metadata from another library; e.g. ``pydantic.FieldInfo.description``."""

    ###################
    # Class Variables #
    ###################
    empty: ClassVar = inspect.Parameter.empty
    POSITIONAL_OR_KEYWORD: ClassVar = inspect.Parameter.POSITIONAL_OR_KEYWORD
    POSITIONAL_ONLY: ClassVar = inspect.Parameter.POSITIONAL_ONLY
    KEYWORD_ONLY: ClassVar = inspect.Parameter.KEYWORD_ONLY
    VAR_POSITIONAL: ClassVar = inspect.Parameter.VAR_POSITIONAL
    VAR_KEYWORD: ClassVar = inspect.Parameter.VAR_KEYWORD
    POSITIONAL: ClassVar[frozenset[inspect._ParameterKind]] = frozenset(
        {POSITIONAL_OR_KEYWORD, POSITIONAL_ONLY, VAR_POSITIONAL}
    )
    KEYWORD: ClassVar[frozenset[inspect._ParameterKind]] = frozenset({POSITIONAL_OR_KEYWORD, KEYWORD_ONLY, VAR_KEYWORD})

    @classmethod
    def from_iparam(cls, iparam: inspect.Parameter, *, annotation: Any = UNSET, required: bool | None = None) -> Self:
        if required is None:
            required = (
                iparam.default is iparam.empty
                and iparam.kind != iparam.VAR_KEYWORD
                and iparam.kind != iparam.VAR_POSITIONAL
            )

        return cls(
            names=(iparam.name,),
            annotation=iparam.annotation if annotation is UNSET else annotation,
            kind=iparam.kind,
            default=iparam.default,
            required=required,
        )

    @property
    def hint(self):
        """Annotation with cyclopts type-inferring."""
        hint = self.annotation
        if hint is inspect.Parameter.empty or resolve(hint) is Any:
            hint = _replace_annotated_type(hint, str if self.is_any else type(self.default))
        return hint

    @property
    def is_any(self) -> bool:
        """Whether this takes any value: annotated ``Any`` (or not at all) with no default to infer a type from.

        :attr:`hint` reads such a parameter as ``str``.
        """
        return (self.annotation is inspect.Parameter.empty or resolve(self.annotation) is Any) and (
            self.default is inspect.Parameter.empty or self.default is None
        )

    @property
    def name(self):
        """The **first** provided name."""
        return self.names[0]

    @property
    def is_positional(self) -> bool:
        return self.kind in self.POSITIONAL

    @property
    def is_positional_only(self) -> bool:
        return self.kind in (POSITIONAL_ONLY, VAR_POSITIONAL)

    @property
    def is_keyword(self) -> bool:
        return self.kind in self.KEYWORD

    @property
    def is_keyword_only(self) -> bool:
        return self.kind in (KEYWORD_ONLY, VAR_KEYWORD)

    def evolve(self, **kwargs):
        return attrs.evolve(self, **kwargs)


def _type_qualifiers(annotation) -> set:
    """Origins of the qualifiers wrapping ``annotation``, which may nest (e.g. ``ReadOnly[NotRequired[int]]``)."""
    out = set()
    while is_type_qualifier(origin := get_origin(annotation := resolve_annotated(annotation))):
        out.add(origin)
        annotation = get_args(annotation)[0]
    return out


def _typed_dict_field_infos(typeddict) -> dict[str, FieldInfo]:
    # The ``__required_keys__`` and ``__optional_keys__`` attributes of TypedDict are kind of broken in <cp3.11.
    out = {}
    for name, annotation in get_type_hints(typeddict, include_extras=True).items():
        qualifiers = _type_qualifiers(annotation)
        if Required in qualifiers:
            required = True
        elif NotRequired in qualifiers:
            required = False
        elif typeddict.__total__:  # Fields are REQUIRED by default.
            required = True
        else:  # Fields are OPTIONAL by default
            required = False
        out[name] = FieldInfo((name,), FieldInfo.KEYWORD_ONLY, annotation=annotation, required=required)
    return out


def _generic_class_field_infos(
    f,
    include_var_positional=False,
    include_var_keyword=False,
) -> dict[str, FieldInfo]:
    if is_generic_class_alias(f):
        f = get_origin(f)
    out = {}
    for name, field_info in signature_parameters(f.__init__).items():
        if field_info.name == "self":
            continue
        if not include_var_positional and field_info.kind is field_info.VAR_POSITIONAL:
            continue
        if not include_var_keyword and field_info.kind is field_info.VAR_KEYWORD:
            continue
        out[name] = field_info
    return out


def _pydantic_field_infos(model) -> dict[str, FieldInfo]:
    from pydantic_core import PydanticUndefined

    out = {}
    for python_name, pydantic_field in model.model_fields.items():
        names = []
        if pydantic_field.alias:
            # Register the CLI names the model's config accepts from its callers. Cyclopts
            # itself always validates by field name (``by_name=True`` in ``_convert_pydantic``),
            # so this choice only decides which spellings the CLI exposes.
            #   * validate_by_name  -> field names are accepted.
            #   * validate_by_alias -> aliases are accepted (defaults to True).
            # populate_by_name is the pre-2.11 spelling of validate_by_name; it is not
            # recommended in pydantic 2.11+ and is slated for removal in pydantic v3, so
            # we honor both across the supported pydantic range.
            # Mirrors pydantic's _build_effective_config: pydantic <2.14 wrote the normalized
            # values back into model_config, 2.14+ leaves model_config as declared.
            validate_by_alias = model.model_config.get("validate_by_alias", True)
            validate_by_name = model.model_config.get("validate_by_name")
            if validate_by_name is None:
                populate_by_name = model.model_config.get("populate_by_name")
                if populate_by_name is None:
                    validate_by_name = not validate_by_alias
                else:
                    validate_by_alias = True
                    validate_by_name = populate_by_name

            if validate_by_name:
                names.append(python_name)
            if validate_by_alias:
                names.append(pydantic_field.alias)

                # Add legacy-compatible CLI form if not already present.
                # This allows both "user-name" (new) and "username" (legacy) to work as CLI options.
                # Old transform behavior: alias.lower() (no pascal_to_snake)
                # New transform behavior: _pascal_to_snake(alias).lower()
                legacy_form = pydantic_field.alias.lower()
                if legacy_form not in names:
                    names.append(legacy_form)
        else:
            names.append(python_name)

        # Extract Field with description from metadata
        help = pydantic_field.description or None
        for meta in pydantic_field.metadata:
            if hasattr(meta, "description") and meta.description:
                help = meta.description

        # Pydantic places ``Annotated`` data into pydantic.FieldInfo.metadata, while
        # pydantic.FieldInfo.annotation contains the "real" resolved type-hint.
        # We have to re-combine them into a single Annotated hint.
        # For discriminated unions, pydantic stores discriminator separately (not in metadata),
        # so include pydantic_field itself to preserve the discriminator attribute.
        if pydantic_field.discriminator:
            annotation = Annotated[(pydantic_field.annotation, pydantic_field) + tuple(pydantic_field.metadata)]  # pyright: ignore
        elif pydantic_field.metadata:
            annotation = Annotated[(pydantic_field.annotation,) + tuple(pydantic_field.metadata)]  # pyright: ignore
        else:
            annotation = pydantic_field.annotation

        if pydantic_field.default_factory is not None:
            try:
                default = pydantic_field.get_default(call_default_factory=True)
            except (TypeError, ValueError):
                # Factories that require validated data cannot be invoked during introspection;
                # treat those fields as having no introspectable default.
                default = FieldInfo.empty
        elif pydantic_field.default is PydanticUndefined:
            default = FieldInfo.empty
        else:
            default = pydantic_field.default

        out[python_name] = FieldInfo(
            names=tuple(names),
            kind=inspect.Parameter.KEYWORD_ONLY if pydantic_field.kw_only else inspect.Parameter.POSITIONAL_OR_KEYWORD,
            annotation=annotation,
            default=default,
            required=pydantic_field.is_required(),
            help=help,
        )
    return out


def _namedtuple_field_infos(hint) -> dict[str, FieldInfo]:
    out = {}
    type_hints = get_type_hints(hint, include_extras=True)
    for name in hint._fields:
        out[name] = FieldInfo(
            names=(name,),
            kind=FieldInfo.POSITIONAL_OR_KEYWORD,
            annotation=type_hints.get(name, str),
            default=hint._field_defaults.get(name, FieldInfo.empty),
            required=name not in hint._field_defaults,
        )
    return out


def _attrs_field_infos(hint) -> dict[str, FieldInfo]:
    out = {}
    field_infos = signature_parameters(hint.__init__)
    for attribute in hint.__attrs_attrs__:
        if not attribute.init:
            continue

        field_info = field_infos[attribute.alias]

        if isinstance(attribute.default, attrs.Factory):  # pyright: ignore
            required = False
            # ``takes_self`` factories cannot be invoked without an instance; treat those
            # fields as having no introspectable default.
            default = FieldInfo.empty if attribute.default.takes_self else attribute.default.factory()
        elif attribute.default is attrs.NOTHING:
            required = True
            default = FieldInfo.empty
        else:
            required = False
            default = attribute.default

        help = attribute.metadata.get("help") if attribute.metadata else None

        out[field_info.name] = field_info.evolve(
            names=(attribute.alias,), required=required, default=default, help=help
        )
    return out


def _dataclass_field_infos(hint) -> dict[str, FieldInfo]:
    import dataclasses

    out = {}
    fields = dataclasses.fields(hint)
    type_hints = get_type_hints(hint, include_extras=True)  # resolves stringified type hints
    for f in fields:
        if not f.init:
            continue
        if f.default_factory is not dataclasses.MISSING:
            default = f.default_factory()
            required = False
        elif f.default is not dataclasses.MISSING:
            default = f.default
            required = False
        else:
            default = FieldInfo.empty
            required = True

        annotation = type_hints.get(f.name, FieldInfo.empty)

        kind = FieldInfo.KEYWORD_ONLY if f.kw_only else FieldInfo.POSITIONAL_OR_KEYWORD

        # Extract help text with precedence order:
        # 1. metadata["help"] - explicit help in metadata
        # 2. metadata["doc"] - doc stored in metadata
        # 3. f.doc - Python 3.14+ field(doc=...) parameter
        help = None
        if f.metadata:
            help = f.metadata.get("help") or f.metadata.get("doc")
        if not help and hasattr(f, "doc"):
            help = f.doc  # type: ignore[attr-defined]

        out[f.name] = FieldInfo(
            names=(f.name,),
            kind=kind,
            required=required,
            annotation=annotation,
            default=default,
            help=help,
        )
    return out


def _enum_flag_field_infos(enum_flag) -> dict[str, FieldInfo]:
    """Extract field infos from a Flag enum, treating each member as a boolean field."""
    out = {}
    for member_name in enum_flag.__members__:
        out[member_name] = FieldInfo(
            names=(member_name,),
            kind=FieldInfo.KEYWORD_ONLY,
            # The Enum member should NEVER have a type-annotation.
            # Thusly, it by definition cannot have an Annotated[...].
            # see: https://typing.python.org/en/latest/spec/enums.html#defining-members
            annotation=bool,  # Each flag acts as a boolean
            default=False,  # Default to False (not included in combination)
            required=False,  # All flags are optional
        )
    return out


def _own_field_names(cls, field_infos: dict[str, FieldInfo]) -> set[str]:
    """Names in ``field_infos`` that ``cls`` declares itself, rather than inherits."""
    if is_typeddict(cls):
        return set()  # ``__annotations__`` includes inherited fields, so they can't be told apart.
    elif is_attrs(cls):
        return {attribute.alias for attribute in cls.__dict__.get("__attrs_attrs__", ()) if not attribute.inherited}
    elif is_dataclass(cls) or is_namedtuple(cls):
        return set(inspect.get_annotations(cls))
    else:
        return set(field_infos) if "__init__" in cls.__dict__ else set()


def _bind_type_arguments(hint, field_infos: dict[str, FieldInfo]) -> dict[str, FieldInfo]:
    """Replace type variables in the annotations of ``field_infos`` with the type arguments of ``hint`` and its bases.

    ``field_infos`` are those of the unsubscripted class.
    """
    unbound = {name for name, field_info in field_infos.items() if get_type_vars(field_info.annotation)}
    if not unbound:
        return field_infos

    cls = get_origin(hint) or hint
    annotations = {name: field_info.annotation for name, field_info in field_infos.items()}

    # An inherited field uses the type variables of the base that declares it, which are
    # unrelated to those of ``cls``; e.g. ``class Boxes(Box[list[T]], Generic[T])``.
    inherited = unbound - _own_field_names(cls, field_infos)
    for base in cls.__dict__.get("__orig_bases__", cls.__bases__):
        if not inherited:
            break
        base_cls = get_origin(base) or base
        if not getattr(base_cls, "__orig_bases__", None):
            continue
        base_field_infos = _get_unbound_field_infos(base_cls)
        for name, bound in _bind_type_arguments(base, base_field_infos).items():
            if name in inherited and field_infos[name].annotation == base_field_infos[name].annotation:
                annotations[name] = bound.annotation
                inherited.remove(name)

    parameters = getattr(cls, "__parameters__", ())
    if all(isinstance(p, TypeVar) for p in parameters):
        substitutions = dict(zip(parameters, get_args(hint), strict=False))
    else:  # Type arguments don't map one-to-one to e.g. a ``TypeVarTuple``.
        substitutions = {}
    return {
        name: field_info.evolve(annotation=substitute_type_vars(annotations[name], substitutions))
        for name, field_info in field_infos.items()
    }


def get_field_infos(hint) -> dict[str, FieldInfo]:
    is_alias = is_generic_class_alias(hint)
    cls = get_origin(hint) if is_alias else hint
    field_infos = _get_unbound_field_infos(cls)
    # Pydantic validates its own classes, including models like ``Model[int]``, which are real classes.
    # A subscripted pydantic dataclass is a plain alias, so its type arguments are bound here.
    if getattr(cls, "__orig_bases__", None) and (is_alias or not is_pydantic(cls)):
        return _bind_type_arguments(hint, field_infos)
    return field_infos


def _get_unbound_field_infos(hint) -> dict[str, FieldInfo]:
    # Early return for builtin types (int, str, etc.) to avoid expensive introspection.
    # Provides ~5-6x speedup for argument parsing by skipping signature_parameters() calls.
    if is_builtin(hint):
        return {}

    # Pydantic secret types (SecretStr, SecretBytes) should be treated as simple types
    if is_pydantic_secret(hint):
        return {}

    # NewType is a runtime identity function that returns its argument unchanged.
    # Use the field_infos of the underlying supertype instead of NewType's misleading __init__.
    if hasattr(hint, "__supertype__"):
        return get_field_infos(hint.__supertype__)

    if is_dataclass(hint):
        # This must be before ``is_pydantic`` check so that we
        # can handle pydantic dataclasses as vanilla dataclasses.
        return _dataclass_field_infos(hint)
    elif is_pydantic(hint):
        return _pydantic_field_infos(hint)
    elif is_namedtuple(hint):
        return _namedtuple_field_infos(hint)
    elif is_typeddict(hint):
        return _typed_dict_field_infos(hint)
    elif is_attrs(hint):
        return _attrs_field_infos(hint)
    elif is_enum_flag(hint):
        return _enum_flag_field_infos(hint)
    elif is_enum(hint):
        # Plain (non-Flag) Enums are leaf choice-sets converted by member name;
        # a user-defined ``__init__`` must not cause decomposition into children.
        return {}
    elif is_pydantic_leaf(hint):
        # ``AnyUrl``'s ``__init__`` references itself; decomposing it would recurse forever.
        return {}
    else:
        return _generic_class_field_infos(hint)


def is_structured_type(hint) -> bool:
    """Whether ``hint`` (or a member of a union) is a class built from fields, like a dataclass."""
    hint = resolve(hint)
    return any(get_field_infos(t) for t in (get_args(hint) if is_union(hint) else (hint,)))


def signature_parameters(f: Any) -> dict[str, FieldInfo]:
    if "functools" in sys.modules:
        from functools import partial

        func = f.func if isinstance(f, partial) else f
    else:
        func = f

    type_hints = get_type_hints(func, include_extras=True)

    out = {}
    for name, iparam in inspect.signature(f).parameters.items():
        annotation = type_hints.get(name, iparam.annotation)
        out[name] = FieldInfo.from_iparam(iparam, annotation=annotation)

    if inspect.isclass(func):
        # ``inspect.signature`` on a class surfaces raw ``__init__`` defaults, which use
        # library-private sentinels for factory fields (dataclasses' ``_HAS_DEFAULT_FACTORY``
        # — also reused by pydantic's generated ``__signature__`` — and attrs' ``NOTHING``).
        # ``get_field_infos`` already resolves defaults per-library; merge its
        # default/requiredness over the raw signature values.
        for name, field_info in get_field_infos(func).items():
            for candidate in field_info.names or (name,):
                if candidate in out:
                    out[candidate] = out[candidate].evolve(default=field_info.default, required=field_info.required)

    return out
