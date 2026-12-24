import json

import pytest

from cyclopts.utils import (
    Sentinel,
    _pascal_to_snake,
    caller_module_name,
    grouper,
    is_option_like,
    json_decode_error_verbosifier,
    parse_version,
)


def test_grouper():
    assert [(1,), (2,), (3,), (4,)] == list(grouper([1, 2, 3, 4], 1))
    assert [(1, 2), (3, 4)] == list(grouper([1, 2, 3, 4], 2))
    assert [(1, 2, 3, 4)] == list(grouper([1, 2, 3, 4], 4))

    with pytest.raises(ValueError):
        grouper([1, 2, 3, 4], 3)


@pytest.mark.parametrize(
    "token,expected",
    [
        ("--foo", True),
        ("-f", True),
        ("-j", True),  # Imaginary number, but more likely a short flag; issue #328.
        ("-255", False),
        ("-3.14", False),
        ("-1e5", False),
        ("-10:", False),  # Slice.
        ("-1/2", False),  # Fraction.
        ("-12/345", False),
        ("-1_000/2_0", False),
        ("-1__0/2", True),
        ("-1/", True),  # Not a valid number.
        ("-a/2", True),
        ("-0xFF", False),
        ("-0o17", False),
        ("-0b101", False),
        ("0xFF", False),
        ("-0x", True),  # Not a valid number.
        ("-", False),  # Conventional spelling for stdin/stdout.
    ],
)
def test_is_option_like(token, expected):
    assert is_option_like(token) == expected


@pytest.mark.parametrize("token", ["-255", "-3.14", "-0xFF", "-0b101", "-10:"])
def test_is_option_like_allow_numbers(token):
    """With ``allow_numbers=True``, any leading-hyphen token is option-like."""
    assert is_option_like(token, allow_numbers=True)


def test_sentinel():
    class SENTINEL_VALUE(Sentinel):  # noqa: N801
        pass

    assert str(SENTINEL_VALUE) == "<SENTINEL_VALUE>"
    assert bool(SENTINEL_VALUE) is False


@pytest.mark.parametrize(
    "input_str,expected",
    [
        # Basic PascalCase
        ("PascalCase", "pascal_case"),
        ("MyClass", "my_class"),
        # Single word
        ("Class", "class"),
        ("class", "class"),
        # Already snake_case
        ("snake_case", "snake_case"),
        # Multiple consecutive uppercase letters followed by lowercase
        ("HTTPServer", "http_server"),
        ("XMLParser", "xml_parser"),
        ("HTMLElement", "html_element"),
        # Numbers - NO separator between lowercase and digits (avoid cmd1 -> cmd_1 breakage)
        ("cmd1", "cmd1"),
        ("cmd2", "cmd2"),
        ("Test123", "test123"),
        ("version2", "version2"),
        ("Test123ABC", "test123_abc"),
        # All uppercase followed by numbers (no separator added)
        ("ABC123", "abc123"),
        # Uppercase letters followed by numbers, then more uppercase
        ("ABC123DEF", "abc123_def"),
        # Digits followed by uppercase (separator added)
        ("test2Class", "test2_class"),
        ("version2Config", "version2_config"),
        # Mixed cases
        ("getUserID", "get_user_id"),
        ("getHTTPResponseCode", "get_http_response_code"),
        # Edge cases
        ("", ""),
        ("A", "a"),
        ("AB", "ab"),
        ("ABC", "abc"),
        ("AbC", "ab_c"),
        # Common identifiers that should NOT be split
        ("username", "username"),
        ("filepath", "filepath"),
        ("ageinyears", "ageinyears"),
    ],
)
def test_pascal_to_snake(input_str, expected):
    """Test PascalCase to snake_case conversion.

    Converts PascalCase identifiers to snake_case format by inserting underscores
    and converting to lowercase:
    - Between consecutive uppercase letters and an uppercase+lowercase sequence (HTTPServer -> http_server)
    - Between a lowercase letter and an uppercase letter (myClass -> my_class)
    - Between a digit and an uppercase letter (test2Class -> test2_class)
    - Does NOT insert underscore between lowercase letter and digit (cmd1 stays cmd1)
    - Converts all characters to lowercase
    """
    assert _pascal_to_snake(input_str) == expected


@pytest.mark.parametrize(
    "version_string,expected",
    [
        ("2.11.2", (2, 11, 2)),
        ("2.0.0b2", (2, 0, 0)),
        ("2.11.0a1", (2, 11, 0)),
        ("3.0.0rc1", (3, 0, 0)),
        ("1.10.19", (1, 10, 19)),
        ("2.0.0.dev1", (2, 0, 0)),
    ],
)
def test_parse_version(version_string, expected):
    assert parse_version(version_string) == expected


@pytest.mark.parametrize(
    "doc",
    [
        "",
        "{\n",
        '{\n  "a": 1,\n',
    ],
)
def test_json_decode_error_verbosifier_error_at_end_of_document(doc):
    """A document ending in a newline reports an error on a line ``str.splitlines`` discards."""
    with pytest.raises(json.JSONDecodeError) as exc_info:
        json.loads(doc)

    assert json_decode_error_verbosifier(exc_info.value).split("\n")[:3] == ["JSONDecodeError:", "    ", "    ^"]


def test_json_decode_error_verbosifier_line_separator_in_string():
    r"""``\u2028`` is legal raw inside a JSON string, but ``str.splitlines`` breaks on it.

    ``JSONDecodeError.lineno`` counts only ``\n``, so splitting any other way points the caret
    at a different line than the one the error refers to.
    """
    with pytest.raises(json.JSONDecodeError) as exc_info:
        json.loads('{"a": "x\u2028y",\n  bad}')

    assert json_decode_error_verbosifier(exc_info.value).split("\n")[:3] == [
        "JSONDecodeError:",
        "      bad}",
        "      ^",
    ]


def test_caller_module_name():
    assert caller_module_name(0) == __name__


def test_caller_module_name_no_such_frame():
    assert caller_module_name(1_000_000) is None
