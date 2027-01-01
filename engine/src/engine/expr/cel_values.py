"""Value conversion between plain Python values and `celpy` types (CEL adapter internals).

`UNKNOWN` travels through CEL as a marked `CELEvalError`: CEL's error absorption
(`false && err == false`, `true || err == true`, everything else propagates the error) is
exactly the `UNKNOWN` semantics of graph-format §5.2.
"""

import operator
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import cast

from celpy import celtypes
from celpy.evaluation import CELEvalError

from engine.expr.unknown import UNKNOWN, Unknown, Value

UNKNOWN_MARKER = "__graph_unknown__"
_MISSING_CAUSES = (KeyError, IndexError)


def unknown_error(reason: str = "") -> CELEvalError:
    return CELEvalError(UNKNOWN_MARKER, None, (reason,))


def is_unknown_error(error: CELEvalError) -> bool:
    """True for an `UNKNOWN` marker or a missing field / index (which reads as `UNKNOWN`)."""
    if error.args and error.args[0] == UNKNOWN_MARKER:
        return True
    cause = error.args[1] if len(error.args) > 1 else None
    return isinstance(cause, type) and issubclass(cause, _MISSING_CAUSES)


def to_cel(value: object) -> object:
    """A plain value (or `Unknown`) as a CEL value; `Decimal` becomes a double."""
    if isinstance(value, Unknown):
        return unknown_error(value.reason)
    if value is None:
        return None
    if isinstance(value, bool):
        return celtypes.BoolType(value)
    if isinstance(value, int):
        return celtypes.IntType(value)
    if isinstance(value, float | Decimal):
        return celtypes.DoubleType(float(value))
    if isinstance(value, str):
        return celtypes.StringType(value)
    if isinstance(value, datetime):
        return celtypes.TimestampType(value if value.tzinfo else value.replace(tzinfo=UTC))
    if isinstance(value, date):
        return celtypes.TimestampType(datetime(value.year, value.month, value.day, tzinfo=UTC))
    if isinstance(value, timedelta):
        return celtypes.DurationType(value)
    if isinstance(value, Mapping):
        return celtypes.MapType({celtypes.StringType(str(k)): to_cel(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        return celtypes.ListType(cast(list[celtypes.Value], [to_cel(item) for item in value]))
    raise TypeError(f"cannot pass a {type(value).__name__} to an expression")


def from_cel(value: object) -> Value | Unknown:
    """A CEL result as a plain value (`CELEvalError` inside a container reads as `UNKNOWN`)."""
    if isinstance(value, CELEvalError):
        return UNKNOWN
    if value is None:
        return None
    if isinstance(value, celtypes.BoolType | bool):
        return bool(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    if isinstance(value, str):
        return str(value)
    if isinstance(value, datetime):
        return datetime.fromtimestamp(value.timestamp(), tz=UTC)
    if isinstance(value, timedelta):
        return timedelta(seconds=value.total_seconds())
    if isinstance(value, Mapping):
        return {str(k): from_cel(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_cel(item) for item in value]
    raise TypeError(f"unsupported expression result {type(value).__name__}")


type Comparison = Callable[[object, object], object]


def _as_number(value: object) -> float | None:
    if isinstance(value, celtypes.BoolType | bool) or not isinstance(value, int | float):
        return None
    return float(value)


def heterogeneous(original: Comparison, python_op: Callable[[float, float], bool]) -> Comparison:
    """Wrap a CEL comparison so `int` and `double` compare by value (CEL spec, 2023).

    cel-python 0.5 rejects `1 == 1.0` and `2.5 > 0`; graph guards compare decimal amounts
    against integer literals, so mixed numeric comparisons are allowed here.
    """

    def compare(left: object, right: object) -> object:
        left_number, right_number = _as_number(left), _as_number(right)
        if left_number is not None and right_number is not None and type(left) is not type(right):
            return celtypes.BoolType(python_op(left_number, right_number))
        return original(left, right)

    return compare


COMPARISON_OPERATORS: Mapping[str, Callable[[float, float], bool]] = {
    "_<_": operator.lt,
    "_<=_": operator.le,
    "_>_": operator.gt,
    "_>=_": operator.ge,
    "_==_": operator.eq,
    "_!=_": operator.ne,
}


def _first_error(left: object, right: object) -> CELEvalError | None:
    errors = [v for v in (left, right) if isinstance(v, CELEvalError)]
    unknown = [e for e in errors if is_unknown_error(e)]
    candidates = unknown or errors
    return candidates[0] if candidates else None


def _logical(decisive: bool) -> Comparison:
    """Three-valued `&&` (decisive `false`) / `||` (decisive `true`), graph-format §5.2.

    cel-python 0.5 absorbs one error but rejects `err && err`; here any operand error that
    isn't decided away propagates, preferring `UNKNOWN`.
    """

    def combine(left: object, right: object) -> object:
        for value in (left, right):
            if isinstance(value, celtypes.BoolType) and bool(value) is decisive:
                return celtypes.BoolType(decisive)
        error = _first_error(left, right)
        if error is not None:
            return error
        if isinstance(left, celtypes.BoolType) and isinstance(right, celtypes.BoolType):
            return celtypes.BoolType(not decisive)
        raise TypeError(
            f"logical operator applied to {type(left).__name__}, {type(right).__name__}"
        )

    return combine


def _conditional(condition: object, when_true: object, when_false: object) -> object:
    """`c ? a : b`: an erroneous (e.g. `UNKNOWN`) condition makes the result that error."""
    if isinstance(condition, CELEvalError):
        return condition
    if isinstance(condition, celtypes.BoolType):
        return when_true if condition else when_false
    raise TypeError(f"condition must be bool, not {type(condition).__name__}")


LOGICAL_OPERATORS: Mapping[str, Callable[..., object]] = {
    "_&&_": _logical(False),
    "_||_": _logical(True),
    "_?_:_": _conditional,
}
