"""The stand-ins for the model in `rengine sim eval --no-model`.

Without a model the orchestrator still runs end to end: buttons, the graphs, the tools and
timers behave as with a model, and every typed message is read as saying nothing (an empty
reading, no model call). The runner does not judge the checks that follow a typed message
(`RunStatus.SKIPPED`), so these stand-ins never score the orchestrator; they let the graph and
engine paths run when model runs are kept to the cases under work.
"""

from engine.conversation.choice_check import CheckedChoice, ChoiceRequest
from engine.conversation.consent import Checked, ConsentRequest
from engine.conversation.reader import Read, ReadingRequest, Unread
from engine.conversation.reading import Reading


class EmptyReader:
    """`Reader`: every typed message reads as empty, with no model call."""

    async def read(self, request: ReadingRequest) -> Read | Unread:
        return Read(reading=Reading(), attempts=())


class NoConsent:
    """`ConsentCheck`: no model answered, so a typed yes is not consent (buttons still are)."""

    async def check(self, request: ConsentRequest) -> Checked:
        return Checked(consents=False, verdict=None)


class NoChoice:
    """`ChoiceCheck`: no model answered, so an option answer naming no option is not taken."""

    async def check(self, request: ChoiceRequest) -> CheckedChoice:
        return CheckedChoice(chosen=False, verdict=None)
