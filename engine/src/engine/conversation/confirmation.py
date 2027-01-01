"""When an account confirmation lapses. Pure.

A confirmation lasts while the customer keeps talking: it lapses when more than the idle
window passes between two customer messages of the conversation (60 minutes by default,
`ConversationSettings.confirmation_idle_s`), counted from the later of the previous message
and the confirmation itself.
"""

from datetime import datetime, timedelta


def confirmation_lapsed(
    confirmed_at: datetime | None,
    previous: datetime | None,
    current: datetime,
    *,
    idle: timedelta,
) -> bool:
    """True when `current` (the new message) comes more than `idle` after both the previous
    customer message and the confirmation. A confirmation without a time (stored before it
    was recorded) counts as made at `previous`; with neither time nothing can lapse."""
    times = [t for t in (confirmed_at, previous) if t is not None]
    if not times:
        return False
    return current - max(times) > idle
