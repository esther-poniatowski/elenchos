"""
Canonical text of a log, by the rules of section 7 of `docs/profile.md` on bytes.

The members of the objects of SARIF keep the order in which the log holds them, which `build_log`
fixes. The value of a member `properties` is a property bag, filled by the producer: the bag and
each object within it are written with their members sorted by UTF-16 code units, and each number
in the form of ECMA-262, as RFC 8785 writes them. The TypeScript writer then writes the same bytes,
since `JSON.stringify` writes the numbers of ECMA-262 and the sort undoes the order of JavaScript
objects, which place integer-like names first.

Functions
---------
log_text(log) -> str
    Return the canonical text of a log.
ecma_number(number) -> str
    Return the text of a number in the form of ECMA-262.
"""

import json
import math
import re
from decimal import Decimal
from typing import Any, Mapping

from ._errors import ProfileError

BAG_KEY = "properties"
"""Name of the member that holds a property bag, in every object of SARIF (SARIF §3.8.1)."""

MAX_INTEGER = 2**53 - 1
"""Largest integer that a double holds exactly: RFC 8785, Appendix B, bounds true integers by it."""

_SURROGATE = re.compile("[\ud800-\udfff]")
"""A lone surrogate: a Python string holds a valid character beyond U+FFFF as one code point."""


def ecma_number(number: float) -> str:
    """
    Return the text of a finite number in the form of ECMA-262, §7.1.12.1 (Number::toString).

    The digits are the shortest that read back as the number, which `repr` also returns; the form
    places the decimal point, or writes an exponent below 1e-6 and from 1e21.

    Raises
    ------
    ProfileError
        If the number is NaN or infinite, which JSON excludes.

    Examples
    --------
    >>> [ecma_number(x) for x in (1.0, -0.0, 1e-7, 1e-6, 1e20, 1e21, -2.5)]
    ['1', '0', '1e-7', '0.000001', '100000000000000000000', '1e+21', '-2.5']
    """
    if not math.isfinite(number):
        raise ProfileError(f"number {number!r} is not finite, and JSON excludes it")
    if not number:
        return "0"
    decimal = Decimal(repr(abs(number))).normalize()
    _, digit_tuple, exponent = decimal.as_tuple()
    assert isinstance(exponent, int)
    digits = "".join(map(str, digit_tuple))
    size = len(digits)
    point = size + exponent
    if size <= point <= 21:
        text = digits + "0" * (point - size)
    elif 0 < point <= 21:
        text = f"{digits[:point]}.{digits[point:]}"
    elif -6 < point <= 0:
        zeros = "0" * -point
        text = f"0.{zeros}{digits}"
    else:
        power = point - 1
        mantissa = digits if size == 1 else f"{digits[0]}.{digits[1:]}"
        sign = "+" if power >= 0 else "-"
        text = f"{mantissa}e{sign}{abs(power)}"
    return f"-{text}" if number < 0 else text


def _string(text: str) -> str:
    """Return the JSON text of a string, raising `ProfileError` on a lone surrogate."""
    if _SURROGATE.search(text):
        raise ProfileError(f"string {text!r} holds a lone surrogate, which UTF-8 cannot encode")
    return json.dumps(text, ensure_ascii=False)


def _utf16(name: str) -> bytes:
    """Return the key that orders names by their UTF-16 code units."""
    return name.encode("utf-16-be")


def _text(value: Any, indent: str, in_bag: bool) -> str:
    """Return the JSON text of a value whose first line is already indented by `indent`."""
    inner = indent + "  "
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        for name in value:
            if not isinstance(name, str):
                raise ProfileError(f"member name {name!r} is not a string")
        names = sorted(value, key=_utf16) if in_bag else list(value)
        members = [
            f"{inner}{_string(name)}: {_text(value[name], inner, in_bag or name == BAG_KEY)}"
            for name in names
        ]
        return "{\n" + ",\n".join(members) + f"\n{indent}}}"
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        items = [f"{inner}{_text(item, inner, in_bag)}" for item in value]
        return "[\n" + ",\n".join(items) + f"\n{indent}]"
    return _scalar(value)


def _scalar(value: Any) -> str:
    """Return the JSON text of a string, a number, a boolean or null."""
    if isinstance(value, str):
        return _string(value)
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, int):
        if abs(value) > MAX_INTEGER:
            raise ProfileError(f"integer {value} exceeds 2^53 - 1, beyond the exact doubles")
        return str(value)
    if isinstance(value, float):
        return ecma_number(value)
    raise ProfileError(f"value {value!r} of type {type(value).__name__} is not JSON")


def log_text(log: Mapping[str, Any]) -> str:
    """
    Return the canonical text of a log: indented by two spaces, non-ASCII written as itself.

    Raises
    ------
    ProfileError
        If the log holds a value that JSON excludes or that the canonical form refuses: a
        non-finite number, an integer beyond 2^53 - 1, a lone surrogate, or a member name that
        is not a string.

    Examples
    --------
    >>> log_text({"version": "2.1.0", "runs": []})
    '{\\n  "version": "2.1.0",\\n  "runs": []\\n}\\n'
    >>> print(log_text({"properties": {"lab/b": 1.0, "lab/a": [2, 1]}}), end="")
    {
      "properties": {
        "lab/a": [
          2,
          1
        ],
        "lab/b": 1
      }
    }
    """
    return _text(log, "", False) + "\n"
