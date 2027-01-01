"""`human_task` / `human_task_note` rows ↔ `HumanTask` / `HumanTaskNote` (package and note
bodies may contain PII: never logged)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.human_task import HumanTask, HumanTaskId, HumanTaskNote, HumanTaskStatus


def task_to_row(task: HumanTask) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "tenant_id": task.tenant_id,
        "case_id": task.case_id,
        "traversal_id": task.traversal_id,
        "conversation_id": task.conversation_id,
        "queue": task.queue,
        "status": task.status.value,
        "assignee": task.assignee,
        "reason_codes": list(task.reason_codes),
        "package": dict(task.package),
        "outcome": dict(task.outcome) if task.outcome is not None else None,
        "sla_due_at": task.sla_due_at,
        "version": task.version,
        "created_at": task.created_at,
        "claimed_at": task.claimed_at,
        "released_at": task.released_at,
    }


def task_from_row(row: RowMapping) -> HumanTask:
    return HumanTask(
        task_id=HumanTaskId(row["task_id"]),
        tenant_id=row["tenant_id"],
        case_id=row["case_id"],
        traversal_id=row["traversal_id"],
        conversation_id=row["conversation_id"],
        queue=row["queue"],
        status=HumanTaskStatus(row["status"]),
        assignee=row["assignee"],
        reason_codes=tuple(row["reason_codes"]),
        package=row["package"],
        outcome=row["outcome"],
        sla_due_at=row["sla_due_at"],
        version=row["version"],
        created_at=row["created_at"],
        claimed_at=row["claimed_at"],
        released_at=row["released_at"],
    )


def note_to_row(note: HumanTaskNote) -> dict[str, Any]:
    return {
        "note_id": note.note_id,
        "tenant_id": note.tenant_id,
        "task_id": note.task_id,
        "author": note.author,
        "body": note.body,
        "created_at": note.created_at,
    }


def note_from_row(row: RowMapping) -> HumanTaskNote:
    return HumanTaskNote(
        note_id=row["note_id"],
        tenant_id=row["tenant_id"],
        task_id=HumanTaskId(row["task_id"]),
        author=row["author"],
        body=row["body"],
        created_at=row["created_at"],
    )
