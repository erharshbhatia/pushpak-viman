"""The active roots declare distinct intents: the rule every pointer move checks.

Routing indexes intents across the active root graphs (`IntentCatalog`), so two active roots
must never declare the same intent. The rule is checked from database state, inside the unit
of work that moves the pointer, after `ActiveGraphRepository.lock_active_set` has serialized
it against every other activation of the tenant (`lifecycle.activate`, publish with
activation, import with `--activate`). A process's registry may be stale, so it is never the
authority here.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from engine.application.builder.results import RefusalCode, Refused
from engine.domain.values import JsonValue
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWork

PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class IntentClash:
    intent: str
    served_by: str
    """The active `id@version` that already declares `intent`."""

    def render(self) -> str:
        return f"intent '{self.intent}' is already served by the active version {self.served_by}"


def declared_intents(spec: Mapping[str, JsonValue]) -> tuple[str, ...]:
    """The intent ids a stored spec document declares (a root graph's `intents[].id`)."""
    intents = spec.get("intents")
    if not isinstance(intents, list):
        return ()
    ids = (item.get("id") for item in intents if isinstance(item, dict))
    return tuple(intent for intent in ids if isinstance(intent, str))


async def intent_clashes(
    uow: UnitOfWork, tenant_id: str, *, graph_id: str, intents: Collection[str]
) -> list[IntentClash]:
    """Intents of `intents` that the active version of another graph id declares. The graph's
    own active version is ignored: activating `graph_id@v` replaces it. Read-only; call it
    after `lock_active_set` when the answer decides a pointer move."""
    if not intents:
        return []
    clashes: list[IntentClash] = []
    after: Cursor | None = None
    while True:
        page = await uow.active_graphs.list_active(tenant_id, limit=PAGE_SIZE, after=after)
        for pointer in page.items:
            if pointer.graph_id == graph_id:
                continue
            row = await uow.graphs.get(tenant_id, pointer.graph_id, pointer.version)
            served = declared_intents(row.spec) if row is not None else ()
            ref = f"{pointer.graph_id}@{pointer.version}"
            clashes.extend(IntentClash(i, ref) for i in served if i in intents)
        if page.next_cursor is None:
            return sorted(clashes, key=lambda clash: clash.intent)
        after = page.next_cursor


async def lock_active_set(uow: UnitOfWork, tenant_id: str) -> Refused | None:
    """Take the tenant's activation lock (Postgres waits for another holder). A backend that
    cannot wait (the memory twin) reports the holder as a refusal to retry."""
    try:
        await uow.active_graphs.lock_active_set(tenant_id)
    except ConcurrencyConflict:
        return Refused("another activation of this tenant is in progress; retry")
    return None


async def lock_and_check_intents(
    uow: UnitOfWork, tenant_id: str, *, ref: str, graph_id: str, intents: Collection[str]
) -> Refused | None:
    """Take the tenant's activation lock, then refuse activating `ref` if one of its intents
    is served by another active root (`RefusalCode.INTENT_CLASH`)."""
    locked = await lock_active_set(uow, tenant_id)
    if locked is not None:
        return locked
    clashes = await intent_clashes(uow, tenant_id, graph_id=graph_id, intents=intents)
    return clash_refusal(ref, clashes) if clashes else None


def clash_refusal(ref: str, clashes: Collection[IntentClash]) -> Refused:
    detail = "; ".join(clash.render() for clash in clashes)
    return Refused(
        f"{ref} cannot be active: {detail}; two active root graphs never share an intent",
        RefusalCode.INTENT_CLASH,
    )
