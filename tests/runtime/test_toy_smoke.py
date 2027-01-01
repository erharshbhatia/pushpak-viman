from datetime import timedelta

from engine.domain.outcome import Completed, NeedInput, Waiting
from tests.runtime.conftest import HarnessFactory


async def test_toy_survey_runs_end_to_end(make_harness: HarnessFactory) -> None:
    async with make_harness() as h:
        started = await h.start()
        assert isinstance(started.outcome, NeedInput)
        assert started.outcome.node_id == "ask_name"
        assert [m.response_id for m in started.outcome.messages] == ["hello"]
        tid = started.traversal_id

        out = await h.runtime.deliver_turn(tid, h.turn("Asha"))
        assert isinstance(out, NeedInput), out
        assert out.node_id == "ask_likes"
        assert "Asha" in out.prompt.text

        out = await h.runtime.deliver_turn(tid, h.turn(button="yes"))
        assert isinstance(out, NeedInput), out
        assert out.node_id == "ask_rating"
        assert [o.id for o in out.options] == ["1", "2", "3", "4", "5", "skip"]

        out = await h.runtime.deliver_turn(tid, h.turn("5"))
        assert isinstance(out, Waiting), out

        await h.advance(timedelta(seconds=11))
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.status.value == "COMPLETED"
        assert view.outcome == "DONE"
        final = h.listener.events[-1].outcome
        assert isinstance(final, Completed)
        assert final.messages[0].text == "Thanks, Asha. All done."
