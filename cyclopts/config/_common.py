import errno
import os
from abc import ABC, abstractmethod
from collections.abc import Iterable
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Any

from attrs import define, field

from cyclopts.argument import ArgumentCollection, update_argument_collection
from cyclopts.exceptions import CycloptsError
from cyclopts.utils import to_tuple_converter


def _root_keys_converter(value: Iterable[str]) -> tuple[str, ...]:
    return to_tuple_converter(value)  # type: ignore[return-value]


if TYPE_CHECKING:
    from cyclopts.core import App


def _stringify_keys(node: Any) -> Any:
    """Recursively convert mapping keys to strings; e.g. YAML reads the ``80`` of ``80: web`` as an integer."""
    if isinstance(node, dict):
        return {k if isinstance(k, str) else str(k): _stringify_keys(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_stringify_keys(v) for v in node]
    return node


@define(kw_only=True)
class ConfigBase(ABC):
    """Base class for configuration sources.

    Handles the common logic of processing configuration dictionaries
    and updating ArgumentCollections.
    """

    root_keys: Iterable[str] = field(default=(), converter=_root_keys_converter)
    allow_unknown: bool = field(default=False)
    use_commands_as_keys: bool = field(default=True)
    _source: str | None = field(default=None, alias="source")

    @property
    @abstractmethod
    def config(self) -> dict[str, Any]:
        """Return the configuration dictionary."""
        raise NotImplementedError

    @property
    @abstractmethod
    def source(self) -> str:
        """Return a string identifying the configuration source for error messages."""
        raise NotImplementedError

    def _ensure_mapping(self, node: Any, traversed: list[str]) -> None:
        """Raise a :class:`CycloptsError` if a visited configuration node is not a mapping.

        Parameters
        ----------
        node: Any
            The configuration node reached so far.
        traversed: list[str]
            Keys descended through to reach ``node``; empty for the document root.
        """
        if isinstance(node, dict):
            return
        keyword = "".join(f"[{k}]" for k in traversed)
        location = f"key {keyword} " if keyword else ""
        raise CycloptsError(
            msg=f'Configuration {location}in "{self.source}" must be a mapping, but got {type(node).__name__}.'
        )

    def __call__(
        self,
        app: "App",
        commands: tuple[str, ...],
        arguments: ArgumentCollection,
    ):
        traversed: list[str] = []
        root = self.config
        self._ensure_mapping(root, traversed)
        config: dict[str, Any] = _stringify_keys(root)
        for key in chain(self.root_keys, commands if self.use_commands_as_keys else ()):
            try:
                config = config[key]
            except KeyError:
                return
            traversed.append(key)
            self._ensure_mapping(config, traversed)

        # Hierarchical config uses current app; flat config uses root app to filter sibling commands
        if self.use_commands_as_keys:
            filter_app = app
        else:
            filter_app = next((a for a in app.app_stack.current_frame if not a._meta_parent), app)
        config = {k: v for k, v in config.items() if k not in filter_app}

        update_argument_collection(
            config,
            self.source,
            arguments,
            app.app_stack.stack[-1],
            # Every key descended through, command keys included, so messages name the full path.
            root_keys=traversed,
            allow_unknown=self.allow_unknown,
        )


class FileCacheKey:
    """Abstraction to quickly check if a file needs to be read again.

    If a newly instantiated ``CacheKey`` doesn't equal a previously instantiated ``CacheKey``,
    then the file needs to be re-read.
    """

    def __init__(self, path: str | Path):
        # Track the target identity so retargeting a symlink invalidates the cache.
        self.path = Path(path).resolve()
        if self.path.exists():
            stat = self.path.stat()
            # A replacement at the same path can preserve both size and mtime.
            self._metadata = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        else:
            self._metadata = None

    def __eq__(self, other):
        if not isinstance(other, type(self)):
            return False

        return self.path == other.path and self._metadata == other._metadata


@define
class ConfigFromFile(ConfigBase):
    """Configuration source that loads from a file.

    Supports file caching and parent directory searching.
    """

    path: str | Path = field(converter=Path)
    must_exist: bool = field(default=False, kw_only=True)
    search_parents: bool = field(default=False, kw_only=True)
    encoding: str | None = field(default=None, kw_only=True)

    _config: dict[str, Any] | None = field(default=None, init=False, repr=False)
    "Loaded configuration structure (to be loaded by subclassed ``_load_config`` method)."

    _config_cache_key: FileCacheKey | None = field(default=None, init=False, repr=False)
    "Conditions under which ``_config`` was loaded."

    _found_path: Path | None = field(default=None, init=False, repr=False)
    "File located by the most recent ``config`` lookup, which may be in a parent directory."

    @abstractmethod
    def _load_config(self, path: Path) -> dict[str, Any]:
        """Load the config dictionary from path.

        Do **not** do any downstream caching; ``ConfigFromFile`` handles caching.

        Parameters
        ----------
        path: Path
            Path to the file. Guaranteed to exist.

        Returns
        -------
        dict
            Loaded configuration.
        """
        raise NotImplementedError

    @property
    def config(self) -> dict[str, Any]:
        assert isinstance(self.path, Path)
        # Resolve the directory only: resolving the file itself can change its basename
        # when it is a symlink, causing us to load a different file or miss it entirely.
        directory = self.path.expanduser().parent.resolve()
        for parent in (directory, *directory.parents):
            candidate = parent / self.path.name
            if candidate.exists():
                self._found_path = candidate
                cache_key = FileCacheKey(candidate)
                if self._config_cache_key == cache_key:
                    return {} if self._config is None else self._config

                try:
                    self._config = self._load_config(candidate)
                    self._config_cache_key = cache_key
                except CycloptsError:
                    raise
                except Exception as e:
                    msg = getattr(type(e), "__name__", "")
                    exception_msg = str(e)
                    if exception_msg:
                        if msg:
                            msg += ": "
                        msg += exception_msg
                    raise CycloptsError(msg=msg) from e
                return {} if self._config is None else self._config
            if not self.search_parents:
                # Only look at the specified path; do not walk parent directories.
                break

        # No matching file was found.
        self._found_path = None
        if self.must_exist:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(self.path))

        self._config = {}
        self._config_cache_key = None
        return self._config

    @property
    def source(self) -> str:
        """Return a string identifying the configuration source for error messages."""
        if self._source is not None:
            return self._source
        if self._found_path is not None:
            return str(self._found_path)
        assert isinstance(self.path, Path)
        return str(self.path.absolute())

    @source.setter
    def source(self, value: str) -> None:
        self._source = value


@define
class Dict(ConfigBase):
    """Configuration source from an in-memory dictionary.

    Useful for programmatically generated configurations.
    """

    data: dict[str, Any]

    @property
    def config(self) -> dict[str, Any]:
        return self.data

    @property
    def source(self) -> str:
        """Return a string identifying the configuration source for error messages."""
        if self._source is not None:
            return self._source
        return "dict"

    @source.setter
    def source(self, value: str) -> None:
        self._source = value
