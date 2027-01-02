from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cyclopts.argument import Argument, ArgumentCollection


def _choice_names(argument: "Argument") -> list[str]:
    # ``**kwargs: Unpack[...]`` has no name.
    if argument.positives in ((), ("*",)):
        return [name for child in argument.children for name in _choice_names(child)]
    return ["/".join(dict.fromkeys(argument.positives))]


class LimitedChoice:
    def __init__(
        self,
        min: int = 0,
        max: int | None = None,
        allow_none: bool = False,
    ):
        """Group validator that limits the number of selections per group.

        Commonly used for enforcing mutually-exclusive parameters (default behavior).

        A parameter counts as selected when it is given a value from any source, regardless of
        the value itself; e.g. ``--no-flag`` counts the same as ``--flag``.
        Set ``Parameter(negative="")`` on boolean flags to remove their negative variants.

        A class (e.g. a dataclass) counts as a single option, no matter how many of its fields are given.
        To count its fields individually, assign the group to each field instead of to the class.
        If ``min`` is negative, then every field is required.

        Parameters
        ----------
        min: int
            The minimum (inclusive) number of CLI parameters allowed.
            If negative, then **all** parameters in the group must have CLI values provided.
        max: int | None
            The maximum (inclusive) number of CLI parameters allowed.
            Defaults to ``1`` if ``min==0``, ``min`` otherwise.
        allow_none: bool
            If :obj:`True`, also allow 0 CLI parameters (even if ``min`` is greater than 0).
            Defaults to :obj:`False`.
        """
        self.min = min
        self.max = (self.min or 1) if max is None else max
        if self.max < self.min:
            raise ValueError("max must be >=min.")
        self.allow_none = allow_none

    def __call__(self, argument_collection: "ArgumentCollection"):
        field_ids = {id(x) for a in argument_collection for x in a.children_recursive}
        options = [a for a in argument_collection if id(a) not in field_ids]
        supplied = [a for a in options if a.has_tokens]
        n_arguments = len(supplied)

        if self.allow_none and n_arguments == 0:
            return
        elif self.min < 0:
            # Require all arguments in the group to be supplied.
            # The value of a whole class stands for its fields.
            group_ids = {id(a) for a in argument_collection}
            covered_ids = {id(x) for a in argument_collection if a.tokens for x in a.children_recursive}
            missing_names = sorted(
                a.name
                for a in argument_collection
                if not a.has_tokens
                and id(a) not in covered_ids
                and not any(id(x) in group_ids for x in a.children_recursive)
            )
            if not missing_names:
                return
            if len(missing_names) == 1:
                raise ValueError(f"Missing argument: {missing_names[0]}")
            else:
                raise ValueError(f"Missing arguments: {missing_names}")
        elif self.min <= n_arguments <= self.max:
            return
        else:
            given = [next(x for x in (a, *a.children_recursive) if x.tokens) for a in supplied]
            offenders = "{" + ", ".join(a.tokens[0].keyword or a.name for a in given) + "}"
            if self.min == 0 and self.max == 1:
                raise ValueError(f"Mutually exclusive arguments: {offenders}")

            if self.min == self.max:
                requirement = f"Exactly {self.min}"
            elif self.min == 0:
                requirement = f"At most {self.max}"
            elif self.max >= len(options):
                requirement = f"At least {self.min}"
            else:
                requirement = f"Between {self.min} and {self.max}"
            if self.allow_none:
                requirement += " (or none)"
            received = f"Received {n_arguments} argument{'' if n_arguments == 1 else 's'}"
            if n_arguments:
                received += f": {offenders}"
            choices = "{" + ", ".join(name for a in options for name in _choice_names(a)) + "}"
            verb = "may" if self.min == 0 else "must"
            raise ValueError(f"{received}. {requirement} of {choices} {verb} be specified.")


class MutuallyExclusive(LimitedChoice):
    def __init__(self):
        """Alias for :class:`LimitedChoice` to make intentions more obvious.

        Only 1 argument in the group can be supplied a value.
        """
        super().__init__()


mutually_exclusive = MutuallyExclusive()
all_or_none = LimitedChoice(-1, allow_none=True)
