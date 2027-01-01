"""The bundled customers, and a synthesizer that makes others from a route's conditions."""

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Final

from pydantic import ValidationError

from engine.application.builder.fixtures import FixtureInfo, FixtureProblem, Unsatisfiable
from engine.domain.values import JsonValue
from engine.settings import Settings
from tests.reserve.models import FixtureData

RENEWAL_TOOLS: Final = [
    "accounts.find_by_phone",
    "reservations.list_due",
    "reservations.get_quote",
    "renewals.create",
    "renewals.get_status",
]


def _due(number: int, price: str, *, discount: str | None = None) -> dict[str, Any]:
    return {
        "reservation": {
            "reservation_id": f"RSV-{number}",
            "pool": "A100",
            "pool_label": "A100 GPUs",
            "term": "October 2026",
            "price": price,
            "ends_on": "2026-10-10",
        },
        "discount": {"amount": discount, "until": "2026-09-30"} if discount else None,
    }


def _account(number: int, name: str, phone: str, *due: dict[str, Any]) -> dict[str, Any]:
    return {"account_id": f"acct-{number}", "name": name, "phone": phone, "due": list(due)}


def _fixture(summary: str, *accounts: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": summary,
        "covers": {"intents": ["RENEW_RESERVATION"], "tools": RENEWAL_TOOLS},
        "accounts": list(accounts),
    }


ONE_DUE: Final = "one_account_one_due"
THREE_ACCOUNTS: Final = "three_accounts"
TWO_DUE: Final = "one_account_two_due"
NONE_DUE: Final = "one_account_none_due"

BUNDLED: Final[Mapping[str, dict[str, Any]]] = {
    ONE_DUE: _fixture(
        "Customer with one account and one reservation due",
        _account(1001, "Northwind Labs", "5550100001", _due(5001, "7400", discount="74")),
    ),
    THREE_ACCOUNTS: _fixture(
        "Customer with three accounts, one reservation due each",
        _account(1002, "Fabrikam Vision", "5550100002", _due(5002, "1200")),
        _account(1003, "Fabrikam Speech", "5550100002", _due(5003, "2400")),
        _account(1004, "Fabrikam Robotics", "5550100002", _due(5004, "3600")),
    ),
    TWO_DUE: _fixture(
        "Customer with one account and two reservations due",
        _account(1005, "Tailspin Models", "5550100005", _due(5005, "900"), _due(5006, "1800")),
    ),
    NONE_DUE: _fixture(
        "Customer with one account and nothing due",
        _account(1006, "Litware Research", "5550100006"),
    ),
}


def bundled(fixture_id: str) -> dict[str, Any] | None:
    found = BUNDLED.get(fixture_id)
    return deepcopy(found) if found is not None else None


def resolved(base: str | None, data: Mapping[str, Any]) -> dict[str, Any] | None:
    """`data` laid over a bundled fixture; None when there is no such base."""
    start = bundled(base) if base is not None else {}
    return None if start is None else {**start, **data}


@dataclass(frozen=True, slots=True)
class Synthesized:
    base: str | None
    data: dict[str, Any]


_ACCOUNTS_TOOL: Final = "accounts.find_by_phone"
_DUE_TOOL: Final = "reservations.list_due"
_COMPARE: Final[Mapping[str, Callable[[Decimal, Decimal], bool]]] = {
    "count==": lambda a, b: a == b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
}
_MAX_RECORDS: Final = 20


@dataclass(slots=True)
class _Counts:
    accounts: list[tuple[str, Decimal]] = field(default_factory=list)
    due: list[tuple[str, Decimal]] = field(default_factory=list)


class ReserveSynthesizer:
    """How many accounts a customer has, and how many reservations each has due.

    Every other condition is refused with a reason an author can read."""

    def packaged(self) -> Sequence[FixtureInfo]:
        return [
            FixtureInfo(id=key, covers=data["covers"], title=data["summary"])
            for key, data in BUNDLED.items()
        ]

    def synthesize(
        self, constraints: Sequence[dict[str, JsonValue]], base_hint: str | None
    ) -> Synthesized | Unsatisfiable:
        counts = _Counts()
        for constraint in constraints:
            refused = _collect(constraint, counts)
            if refused is not None:
                return refused
        accounts = _first_match(counts.accounts, prefer=1)
        due = _first_match(counts.due, prefer=1)
        if accounts is None or due is None:
            return Unsatisfiable("No number of records meets all these requirements together.")
        if accounts == 0 and counts.due:
            return Unsatisfiable("A customer without an account cannot have reservations.")
        phone = BUNDLED[ONE_DUE]["accounts"][0]["phone"]
        records = [
            _account(
                2001 + index,
                f"Example Customer {index + 1}",
                phone,
                *(_due(6000 + 100 * index + item, "1200") for item in range(due)),
            )
            for index in range(accounts)
        ]
        base = base_hint if base_hint in BUNDLED else ONE_DUE
        return Synthesized(base, {"summary": "Generated customer", "accounts": records})

    def validate(self, base: str | None, data: Mapping[str, JsonValue]) -> list[FixtureProblem]:
        whole = resolved(base, data)
        if whole is None:
            return [FixtureProblem("base", f"There is no fixture {base!r}.", fixture=1)]
        try:
            FixtureData.model_validate(whole)
        except ValidationError as error:
            return [
                FixtureProblem(
                    _field(item["loc"]),
                    _message(item["loc"], item["msg"]),
                    value=item["input"] if isinstance(item["input"], str | int) else None,
                    fixture=1,
                )
                for item in error.errors()
            ]
        return []


def create(settings: Settings) -> ReserveSynthesizer:
    """The factory `RE_BUILDER__FIXTURE_SYNTHESIZER` names."""
    return ReserveSynthesizer()


def _collect(constraint: Mapping[str, JsonValue], counts: _Counts) -> Unsatisfiable | None:
    tool, operator = constraint.get("tool"), str(constraint.get("op"))
    described = f"{tool} {constraint.get('field')} {operator} {constraint.get('value')}"
    target = {_ACCOUNTS_TOOL: counts.accounts, _DUE_TOOL: counts.due}.get(str(tool))
    if target is None or constraint.get("field") != "count" or operator not in _COMPARE:
        return Unsatisfiable("The generator cannot set this from customer data.", described)
    try:
        target.append((operator, Decimal(str(constraint.get("value")))))
    except InvalidOperation:
        return Unsatisfiable("The requested number of records is not a number.", described)
    return None


def _first_match(rules: Sequence[tuple[str, Decimal]], *, prefer: int) -> int | None:
    candidates: tuple[int, ...] = (prefer, *range(_MAX_RECORDS))
    for count in candidates:
        if all(_COMPARE[operator](Decimal(count), value) for operator, value in rules):
            return count
    return None


def _field(location: tuple[int | str, ...]) -> str:
    text = ""
    for part in location:
        text += f"[{part}]" if isinstance(part, int) else f".{part}"
    return text.removeprefix(".")


def _message(location: tuple[int | str, ...], message: str) -> str:
    if location and location[-1] == "phone":
        return "Use exactly 10 digits for this phone."
    return f"{message}."
