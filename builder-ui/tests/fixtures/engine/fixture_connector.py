"""What the fixtures need beyond the demo connector: two more event sources' bodies.

`scripts/build-fixtures.py` loads this next to `connectors_gpucloud`, so the catalogs hold a
source with several statuses (`maintenance`) and one that only hints (`rack_monitor`).
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel

from engine.graph.extensions import GraphExtensions
from engine.graph.model_types import type_defs_from_model
from engine.tools.sdk import value_labels


@value_labels(
    {
        "PLANNED": "Planned",
        "ENGINEER_ASSIGNED": "Engineer assigned",
        "IN_PROGRESS": "Work in progress",
        "FAULT_FOUND": "Fault found",
        "TESTING": "Being tested",
        "DONE": "Finished",
    }
)
class MaintenanceStatus(StrEnum):
    PLANNED = "PLANNED"
    ENGINEER_ASSIGNED = "ENGINEER_ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    FAULT_FOUND = "FAULT_FOUND"
    TESTING = "TESTING"
    DONE = "DONE"


class MaintenanceUpdate(BaseModel):
    event_id: str
    ticket_id: str
    status: MaintenanceStatus
    status_page: str | None = None
    occurred_at: datetime


class RackSignal(BaseModel):
    id: str
    operation_id: str
    status: str
    occurred_at: datetime


def install(ext: GraphExtensions) -> None:
    for model in (MaintenanceUpdate, RackSignal):
        for type_def in type_defs_from_model("fixture", model):
            ext.types.register(type_def)
