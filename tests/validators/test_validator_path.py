from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

import pytest

from cyclopts import validators


def test_path_type(tmp_path):
    validator = validators.Path()
    validator(Path, Path(tmp_path) / "does-not-exist")  # default configuration doesn't really check much.

    with pytest.raises(TypeError):
        validator(Path, "this is a string.")  # pyright: ignore[reportArgumentType]


def test_path_exists(tmp_path):
    validator = validators.Path(exists=True)
    validator(Path, tmp_path)

    with pytest.raises(ValueError):
        validator(Path, tmp_path / "foo")


def test_path_name_too_long(tmp_path):
    """A name too long for the file system cannot exist; it is not an ``OSError``."""
    path = tmp_path / ("a" * 300)
    validators.Path()(Path, path)
    validators.Path(file_okay=False, dir_okay=False)(Path, path)

    with pytest.raises(ValueError, match="does not exist"):
        validators.Path(exists=True)(Path, path)


def test_path_exists_sequence(tmp_path):
    validator = validators.Path()
    validator(tuple[Path, Path], (tmp_path, tmp_path))
    validator(list[Path], [tmp_path, tmp_path])


def test_path_file_okay(tmp_path):
    validator = validators.Path(file_okay=False)

    folder = tmp_path / "directory"
    folder.mkdir()
    validator(Path, folder)

    file = tmp_path / "file"
    file.touch()

    with pytest.raises(ValueError):
        validator(Path, file)


def test_path_dir_okay(tmp_path):
    validator = validators.Path(dir_okay=False)

    folder = tmp_path / "directory"
    folder.mkdir()
    with pytest.raises(ValueError):
        validator(Path, folder)

    file = tmp_path / "file"
    file.touch()
    validator(Path, file)


def test_path_invalid_values():
    with pytest.raises(ValueError):
        validators.Path(exists=True, dir_okay=False, file_okay=False)


@pytest.mark.parametrize(
    "ext",
    ["mp4", ".mp4", "Mp4", ".Mp4"],
)
def test_path_extension_match_single(ext):
    validator = validators.Path(ext=ext)
    validator(Path, Path("foo.mp4"))


@pytest.mark.parametrize(
    "ext",
    ["png", ".png"],
)
def test_path_extension_not_match_single(ext):
    validator = validators.Path(ext=ext)
    with pytest.raises(ValueError) as e:
        validator(Path, Path("foo.mp4"))
    assert str(e.value) == '"foo.mp4" must have extension "png".'


@pytest.mark.parametrize(
    "ext",
    [
        ("mp4", "avi"),
        (".mp4", ".avi"),
        ("Mp4", ".AVI"),
        (".Mp4", ".avi"),
    ],
)
def test_path_extension_match_multiple(ext):
    validator = validators.Path(ext=ext)
    validator(Path, Path("foo.mp4"))
    validator(Path, Path("foo.avi"))


@pytest.mark.parametrize(
    "ext",
    [(".png", ".jpg"), ("png", "jPG")],
)
def test_path_extension_not_match_multi(ext):
    validator = validators.Path(ext=ext)
    with pytest.raises(ValueError) as e:
        validator(Path, Path("foo.mp4"))
    assert str(e.value) == '"foo.mp4" does not match one of supported extensions {"png", "jpg"}.'


@pytest.mark.parametrize(
    "ext",
    ["tar.gz", ".tar.gz", "Tar.GZ", ("zip", ".tar.gz")],
)
def test_path_extension_match_multi_part(ext):
    validator = validators.Path(ext=ext)
    validator(Path, Path("foo.tar.gz"))
    validator(Path, Path("FOO.TAR.GZ"))


def test_path_extension_not_match_multi_part():
    validator = validators.Path(ext="tar.gz")
    for name in ("foo.gz", "foo.tgz", "footar.gz", "foo.tar", ".tar.gz"):
        with pytest.raises(ValueError) as e:
            validator(Path, Path(name))
        assert str(e.value) == f'"{name}" must have extension "tar.gz".'


def test_path_extension_hidden_file_without_stem():
    """A name that is only a leading dot plus the extension has no extension, matching ``Path.suffix``."""
    with pytest.raises(ValueError):
        validators.Path(ext="png")(Path, Path(".png"))
    validators.Path(ext="png")(Path, Path(".foo.png"))
    validators.Path(ext="tar.gz")(Path, Path(".foo.tar.gz"))


def test_path_exists_set(tmp_path):
    """Sets are validated element-wise, just like sequences."""
    validator = validators.Path(exists=True)
    validator(set[Path], {tmp_path})
    validator(frozenset[Path], frozenset({tmp_path}))

    with pytest.raises(ValueError):
        validator(set[Path], {tmp_path / "foo"})

    with pytest.raises(ValueError):
        validator(frozenset[Path], frozenset({tmp_path / "foo"}))


def test_path_exists_mapping(tmp_path):
    """Mapping **values** are validated element-wise."""
    validator = validators.Path(exists=True)
    validator(dict[str, Path], {"a": tmp_path})

    with pytest.raises(ValueError):
        validator(dict[str, Path], {"a": tmp_path / "foo"})


def test_path_ext_set(tmp_path):
    validator = validators.Path(ext="txt")
    validator(set[Path], {tmp_path / "foo.txt"})

    with pytest.raises(ValueError):
        validator(set[Path], {tmp_path / "foo.bin"})


@pytest.mark.parametrize("cls", [PurePath, PurePosixPath, PureWindowsPath])
def test_path_ext_pure_path(cls):
    validator = validators.Path(ext="txt")
    validator(cls, cls("foo.txt"))

    with pytest.raises(ValueError) as e:
        validator(cls, cls("foo.bin"))
    assert str(e.value) == '"foo.bin" must have extension "txt".'


def test_path_ext_pure_path_list():
    validator = validators.Path(ext="txt")
    with pytest.raises(ValueError):
        validator(list[PurePosixPath], [PurePosixPath("a.txt"), PurePosixPath("b.bin")])


def test_path_exists_pure_path_skipped(tmp_path):
    """A pure path has no filesystem, so ``exists``/``file_okay``/``dir_okay`` don't apply."""
    validators.Path(exists=True)(PurePath, PurePath(tmp_path / "does-not-exist"))
    validators.Path(dir_okay=False)(PurePath, PurePath(tmp_path))


def test_path_must_not_exist_broken_symlink(tmp_path):
    """file_okay=False + dir_okay=False means the name must be free, even for a broken symlink."""
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "missing-target")
    except (OSError, NotImplementedError):
        pytest.skip("Creating symlinks is not supported on this platform")

    with pytest.raises(ValueError, match="already exists"):
        validators.Path(file_okay=False, dir_okay=False)(Path, link)


def test_path_must_not_exist_fifo(tmp_path):
    """file_okay=False + dir_okay=False means the name must be free, even for a fifo."""
    import os

    mkfifo = getattr(os, "mkfifo", None)
    if mkfifo is None:
        pytest.skip("Fifos are not supported on this platform")
    fifo = tmp_path / "pipe"
    mkfifo(fifo)

    with pytest.raises(ValueError, match="already exists"):
        validators.Path(file_okay=False, dir_okay=False)(Path, fifo)
    # A fifo is still an existing path for the other configurations.
    validators.Path(exists=True)(Path, fifo)
