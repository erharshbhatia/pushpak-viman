"""Live `EXTRACT` and model-assisted slot extraction through the durable runtime.

Real Gemini on the understanding tier: marked `model`, failing without
GOOGLE_API_KEY. Assertions are on outcomes (edge, typed value, audit rows), never wording.
"""

import pytest

from engine.domain.model_call import ModelPurpose
from engine.domain.outcome import Completed, NeedInput
from engine.models.prompts import SLOT_EXTRACTION_PROMPT_REF
from tests.models.ai_nodes import ai_nodes_rig

pytestmark = pytest.mark.model


async def test_extract_reads_a_short_complaint_and_audits_the_call() -> None:
    async with ai_nodes_rig(models=True) as rig:
        tid = (await rig.start()).traversal_id
        await rig.bundle.runtime.deliver_turn(tid, rig.turn("1023456789"))
        complaint = rig.turn(
            "Every node in the cluster has been unreachable since this morning. Nothing we run on it works."
        )

        done = await rig.bundle.runtime.deliver_turn(tid, complaint)

        assert isinstance(done, Completed), done
        assert done.outcome == "READ"
        extract = next(v for v in await rig.visits(tid) if v.node_id == "read_complaint")
        assert extract.edge_label == "next"
        output = extract.result["output"]
        assert isinstance(output, dict)
        assert output["kind"] == "OUTAGE"
        calls = await rig.model_calls(tid)
        assert [c.purpose for c in calls] == [ModelPurpose.EXTRACT]
        assert calls[0].visit_seq == extract.visit_seq
        assert calls[0].prompt_ref == "complaint_intake@1:read_complaint"
        assert calls[0].input_tokens > 0

        # Re-delivering the same turn returns the saved outcome: the model is not asked again.
        again = await rig.bundle.runtime.deliver_turn(tid, complaint)
        assert again == done
        assert len(await rig.model_calls(tid)) == 1


async def test_collect_reads_a_spelled_out_number_with_the_model() -> None:
    async with ai_nodes_rig(models=True) as rig:
        tid = (await rig.start()).traversal_id

        asked = await rig.bundle.runtime.deliver_turn(
            tid, rig.turn("my id is one zero two three four five six seven eight nine")
        )

        assert isinstance(asked, NeedInput), asked
        assert asked.node_id == "ask_complaint"
        collect = next(
            v for v in await rig.visits(tid) if v.node_id == "ask_number" and v.edge_label
        )
        assert collect.result["output"] == "1023456789"
        calls = await rig.model_calls(tid)
        assert [(c.purpose, c.prompt_ref) for c in calls] == [
            (ModelPurpose.EXTRACT, SLOT_EXTRACTION_PROMPT_REF)
        ]
