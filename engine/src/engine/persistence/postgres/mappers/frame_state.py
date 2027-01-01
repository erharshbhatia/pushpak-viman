"""JSON form of a traversal's frame stack and pause state (`traversal.frame_stack`).

Document shape: `{"frames": [...], "wait": {...} | null, "prompt": {...} | null,
"active_turn": {...} | null, "last_input_turn_id": UUID | null, "last_visit_seq": n}`. It is always
read and written whole. The only SQL filter inside it is off the hot path: pinned-version usage
(`count_open_pinned`) matches `frames[*].graph_id` / `graph_version` by containment, so those
two keys are part of the stored contract.
"""

from engine.domain.outcome import OUTCOME_ADAPTER, NeedInput
from engine.domain.traversal import Frame, OpenWait, PendingPrompt, SubgraphReturn, Traversal
from engine.domain.turn import Attachment, Turn, TurnId
from engine.domain.values import JsonValue, ValueDecodeError
from engine.domain.wait import WaitKind
from engine.persistence.postgres.mappers.facts import facts_from_json, facts_to_json
from engine.persistence.postgres.mappers.json_fields import (
    arr,
    integer,
    iso,
    obj,
    opt_string,
    opt_timestamp,
    opt_uuid,
    string,
    uuid_text,
)


def state_to_json(traversal: Traversal) -> dict[str, JsonValue]:
    turn = traversal.active_turn
    return {
        "frames": [_frame_to_json(frame) for frame in traversal.frames],
        "wait": None if traversal.wait is None else _wait_to_json(traversal.wait),
        "prompt": None if traversal.prompt is None else _prompt_to_json(traversal.prompt),
        "active_turn": None if turn is None else _turn_to_json(turn),
        "last_input_turn_id": uuid_text(traversal.last_input_turn_id),
        "last_visit_seq": traversal.last_visit_seq,
    }


def frames_from_json(doc: dict[str, JsonValue]) -> tuple[Frame, ...]:
    return tuple(_frame_from_json(item) for item in arr(doc.get("frames"), "frames"))


def wait_from_json(doc: dict[str, JsonValue]) -> OpenWait | None:
    data = doc.get("wait")
    return None if data is None else _wait_from_json(obj(data, "wait"))


def prompt_from_json(doc: dict[str, JsonValue]) -> PendingPrompt | None:
    data = doc.get("prompt")
    return None if data is None else _prompt_from_json(obj(data, "prompt"))


def turn_from_json(doc: dict[str, JsonValue]) -> Turn | None:
    data = doc.get("active_turn")
    return None if data is None else _turn_from_json(obj(data, "active_turn"))


def _frame_to_json(frame: Frame) -> JsonValue:
    returned = frame.returned
    return {
        "graph_id": frame.graph_id,
        "graph_version": frame.graph_version,
        "cursor": frame.cursor,
        "ctx": facts_to_json(frame.ctx),
        "inputs": facts_to_json(frame.inputs),
        "attempts": dict(frame.attempts),
        "returned": None
        if returned is None
        else {"outcome": returned.outcome, "output": facts_to_json(returned.output)},
    }


def _frame_from_json(data: JsonValue) -> Frame:
    doc = obj(data, "frame")
    returned_doc = doc.get("returned")
    returned = None
    if returned_doc is not None:
        body = obj(returned_doc, "frame.returned")
        returned = SubgraphReturn(
            outcome=string(body.get("outcome"), "returned.outcome"),
            output=facts_from_json(body.get("output", {})),
        )
    attempts = obj(doc.get("attempts", {}), "frame.attempts")
    return Frame(
        graph_id=string(doc.get("graph_id"), "frame.graph_id"),
        graph_version=integer(doc.get("graph_version"), "frame.graph_version"),
        cursor=string(doc.get("cursor"), "frame.cursor"),
        ctx=facts_from_json(doc.get("ctx", {})),
        inputs=facts_from_json(doc.get("inputs", {})),
        attempts={node: integer(n, "frame.attempts") for node, n in attempts.items()},
        returned=returned,
    )


def _wait_to_json(wait: OpenWait) -> JsonValue:
    return {
        "node_id": wait.node_id,
        "frame_depth": wait.frame_depth,
        "kind": wait.kind.value,
        "opened_visit_seq": wait.opened_visit_seq,
        "event_source": wait.event_source,
        "event_key": wait.event_key,
        "hint_sources": list(wait.hint_sources),
        "deadline_at": iso(wait.deadline_at),
        "timer_id": uuid_text(wait.timer_id),
        "human_task_id": uuid_text(wait.human_task_id),
        "reason_codes": list(wait.reason_codes),
    }


def _wait_from_json(doc: dict[str, JsonValue]) -> OpenWait:
    return OpenWait(
        node_id=string(doc.get("node_id"), "wait.node_id"),
        frame_depth=integer(doc.get("frame_depth"), "wait.frame_depth"),
        kind=WaitKind(string(doc.get("kind"), "wait.kind")),
        opened_visit_seq=integer(doc.get("opened_visit_seq"), "wait.opened_visit_seq"),
        event_source=opt_string(doc.get("event_source"), "wait.event_source"),
        event_key=opt_string(doc.get("event_key"), "wait.event_key"),
        hint_sources=tuple(
            string(s, "wait.hint") for s in arr(doc.get("hint_sources", []), "hints")
        ),
        deadline_at=opt_timestamp(doc.get("deadline_at"), "wait.deadline_at"),
        timer_id=opt_uuid(doc.get("timer_id"), "wait.timer_id"),
        human_task_id=opt_uuid(doc.get("human_task_id"), "wait.human_task_id"),
        reason_codes=tuple(
            string(code, "wait.reason_code") for code in arr(doc.get("reason_codes", []), "codes")
        ),
    )


def _prompt_to_json(prompt: PendingPrompt) -> JsonValue:
    question: JsonValue = OUTCOME_ADAPTER.dump_python(prompt.question, mode="json")
    return {
        "node_id": prompt.node_id,
        "frame_depth": prompt.frame_depth,
        "question": question,
        "timer_id": uuid_text(prompt.timer_id),
        "state": dict(prompt.state),
        "asked_at": iso(prompt.asked_at),
    }


def _prompt_from_json(doc: dict[str, JsonValue]) -> PendingPrompt:
    question = OUTCOME_ADAPTER.validate_python(doc.get("question"))
    if not isinstance(question, NeedInput):
        raise ValueDecodeError("prompt.question: expected a NEED_INPUT outcome")
    return PendingPrompt(
        node_id=string(doc.get("node_id"), "prompt.node_id"),
        frame_depth=integer(doc.get("frame_depth"), "prompt.frame_depth"),
        question=question,
        timer_id=opt_uuid(doc.get("timer_id"), "prompt.timer_id"),
        state=obj(doc.get("state", {}), "prompt.state"),
        asked_at=opt_timestamp(doc.get("asked_at"), "prompt.asked_at"),
    )


def _turn_to_json(turn: Turn) -> JsonValue:
    return {
        "id": str(turn.id),
        "text": turn.text,
        "button": turn.button,
        "attachments": [
            {"media_type": a.media_type, "sha256": a.sha256, "size_bytes": a.size_bytes}
            for a in turn.attachments
        ],
    }


def _turn_from_json(doc: dict[str, JsonValue]) -> Turn:
    attachments = []
    for item in arr(doc.get("attachments", []), "turn.attachments"):
        body = obj(item, "turn.attachment")
        attachments.append(
            Attachment(
                media_type=string(body.get("media_type"), "attachment.media_type"),
                sha256=string(body.get("sha256"), "attachment.sha256"),
                size_bytes=integer(body.get("size_bytes"), "attachment.size_bytes"),
            )
        )
    turn_id = opt_uuid(doc.get("id"), "turn.id")
    if turn_id is None:
        raise ValueDecodeError("turn.id: missing")
    return Turn(
        id=TurnId(turn_id),
        text=opt_string(doc.get("text"), "turn.text"),
        button=opt_string(doc.get("button"), "turn.button"),
        attachments=tuple(attachments),
    )
