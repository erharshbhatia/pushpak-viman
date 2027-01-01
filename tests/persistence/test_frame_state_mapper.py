"""A prompt stored before `asked_at` was recorded still reads (as None)."""

from typing import cast

from sqlalchemy import RowMapping

from engine.domain.case import CaseId
from engine.domain.outcome import OUTCOME_ADAPTER, NeedInput, RenderedMessage
from engine.domain.values import JsonValue
from engine.persistence.postgres.mappers.frame_state import prompt_from_json
from engine.persistence.postgres.mappers.traversal import traversal_from_row, traversal_to_row
from tests.persistence.contracts.builders import new_id, traversal


def test_a_prompt_without_asked_at_reads_as_none() -> None:
    question = NeedInput(
        node_id="ask", node_type="COLLECT", prompt=RenderedMessage(response_id="r", text="Who?")
    )
    stored: dict[str, JsonValue] = {
        "prompt": {
            "node_id": "ask",
            "frame_depth": 0,
            "question": OUTCOME_ADAPTER.dump_python(question, mode="json"),
            "timer_id": None,
            "state": {},
        }
    }
    prompt = prompt_from_json(stored)
    assert prompt is not None
    assert (prompt.node_id, prompt.asked_at) == ("ask", None)


def test_a_traversal_without_last_input_turn_id_reads_as_unbound() -> None:
    old = traversal(CaseId(new_id()))
    row = traversal_to_row(old)
    del row["frame_stack"]["last_input_turn_id"]

    assert traversal_from_row(cast(RowMapping, row)) == old
