import os
from typing import TYPE_CHECKING

from attrs import define, field

from cyclopts.argument import Argument, ArgumentCollection, Token
from cyclopts.argument._collection import _meta_arguments, earlier_source_filter, is_negative

if TYPE_CHECKING:
    from cyclopts.core import App


def _transform(s: str) -> str:
    return s.upper().replace("-", "_").replace(".", "_").lstrip("_")


def _is_cli_only(arguments: ArgumentCollection, env_key: str, delimiter: str) -> bool:
    try:
        argument, _, _ = arguments.match(env_key, transform=_transform, delimiter=delimiter)
    except ValueError:
        return False
    return not argument.parameter.allow_config


@define
class Env:
    prefix: str = ""
    source: str = field(default="env", kw_only=True)
    command: bool = field(default=True, kw_only=True)
    show: bool = field(default=True, kw_only=True)

    def _prefix(self, commands: tuple[str, ...]) -> str:
        prefix = self.prefix
        if self.command and commands:
            prefix += "_".join(_transform(x) for x in commands) + "_"

        return prefix

    def _convert_argument(self, commands: tuple[str, ...], argument: Argument) -> str:
        """For generating environment variable names for the help-page.

        Internal Cyclopts use only.
        """
        return self._prefix(commands) + _transform(argument.name)

    def __call__(self, app: "App", commands: tuple[str, ...], arguments: ArgumentCollection):
        rejects = earlier_source_filter(arguments)
        meta_arguments = _meta_arguments(app.app_stack.stack[-1])

        prefix = self._prefix(commands)

        candidate_env_keys = [x for x in os.environ if x.startswith(prefix)]
        candidate_env_keys.sort()
        delimiter = "_"
        for candidate_env_key in candidate_env_keys:
            env_key = candidate_env_key[len(prefix) :]
            try:
                argument, remaining_keys, implicit_value = arguments.match(
                    env_key, transform=_transform, delimiter=delimiter
                )
            except ValueError:
                continue
            if not argument.parameter.allow_config:
                continue
            if argument.field_info.kind is argument.field_info.VAR_KEYWORD and _is_cli_only(
                meta_arguments, env_key, delimiter
            ):
                # A CLI-only meta parameter's env var must not fall through to a command's ``**kwargs``.
                continue
            env_value = os.environ[candidate_env_key]
            if rejects(argument, remaining_keys, env_value):
                continue

            # There's inherently an ambiguity because we use "_" as the key-delimiter.
            # However, we can somewhat resolve this ambiguity by checking if the argument
            # accepts subkeys. If there are no children arguments, then just re-combine the
            # remaining_keys.
            if not argument.children and remaining_keys:
                remaining_keys = (delimiter.join(remaining_keys),)

            remaining_keys = tuple(x.lower() for x in remaining_keys)
            if is_negative(implicit_value):
                # e.g. ``NO_FLAG=true`` means ``FLAG=false``.
                token = Token(keyword=candidate_env_key, value=env_value, source=self.source, keys=remaining_keys)
                if flag_token := argument._assigned_flag_token(token, implicit_value):
                    argument.append(flag_token)
                continue

            for i, value in enumerate(argument._split_env_value(env_value, remaining_keys)):
                token = Token(keyword=candidate_env_key, value=value, source=self.source, index=i, keys=remaining_keys)
                argument.append(token)
