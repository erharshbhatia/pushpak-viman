"""`EXTRACT` and model-assisted `COLLECT` inside the durable runtime, without a model gateway.

Proves bootstrap registers `EXTRACT`, and that a runtime built without `model_scope` takes the
node's `error` edge with the reason in the visit audit (no model is called).
"""

from engine.domain.outcome import Completed, NeedInput
from tests.models.ai_nodes import ai_nodes_rig


async def test_without_a_model_gateway_extract_takes_its_error_edge() -> None:
    async with ai_nodes_rig(models=False) as rig:
        started = await rig.start()
        assert isinstance(started.outcome, NeedInput)
        tid = started.traversal_id

        asked = await rig.bundle.runtime.deliver_turn(tid, rig.turn("it is 1023456789"))
        assert isinstance(asked, NeedInput)
        assert asked.node_id == "ask_complaint"

        done = await rig.bundle.runtime.deliver_turn(tid, rig.turn("nothing works since noon"))

        assert isinstance(done, Completed)
        assert done.outcome == "NOT_READ"
        extract = next(v for v in await rig.visits(tid) if v.node_id == "read_complaint")
        assert extract.edge_label == "error"
        assert extract.result["audit"] == {"reason": "no model gateway is wired"}
        assert await rig.model_calls(tid) == []
