"""JSON Canonicalization Scheme (RFC 8785): one byte sequence per JSON value."""

import json
import math


def canonical(value) -> bytes:
    return _text(value).encode("utf-8")


def _text(value) -> str:
    if value is None or isinstance(value, (bool, str)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (int, float)):
        return _number(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(map(_text, value)) + "]"
    if isinstance(value, dict):
        # Names are ordered by UTF-16 code units, not by code points.
        names = sorted(value, key=lambda name: name.encode("utf-16-be"))
        return "{" + ",".join(f"{_text(n)}:{_text(value[n])}" for n in names) + "}"
    raise TypeError(f"{type(value).__name__} is not a JSON value")


def _number(value) -> str:
    """Write a number the way JavaScript does, which is what the RFC asks for."""
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError("the number is too large for JSON") from error
    if not math.isfinite(number):
        raise ValueError("JSON has no infinity or NaN")
    if number == 0:
        return "0"
    sign = "-" if number < 0 else ""
    mantissa, _, exponent = repr(abs(number)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    point = len(whole) + int(exponent or 0)
    digits = whole + fraction
    leading = len(digits) - len(digits.lstrip("0"))
    digits, point = digits[leading:].rstrip("0"), point - leading
    count = len(digits)
    if count <= point <= 21:
        text = digits + "0" * (point - count)
    elif 0 < point <= 21:
        text = f"{digits[:point]}.{digits[point:]}"
    elif -6 < point <= 0:
        text = "0." + "0" * -point + digits
    else:
        tail = f".{digits[1:]}" if count > 1 else ""
        text = f"{digits[0]}{tail}e{'+' if point > 0 else '-'}{abs(point - 1)}"
    return sign + text
