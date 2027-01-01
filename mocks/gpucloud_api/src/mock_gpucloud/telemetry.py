"""Telemetry views built from an instance fixture."""

from datetime import datetime, timedelta
from typing import Final

from connectors_gpucloud.models import InstanceEvent, InstanceHealth, InstanceStatus, XidError
from mock_gpucloud.fixtures import InstanceFixture

MAX_SAFE_TEMPERATURE_C: Final = 87
IDLE_TEMPERATURE_C: Final = 41
"""What a GPU shows right after a restart that cleared its errors."""


def health_view(
    fixture: InstanceFixture,
    *,
    status: InstanceStatus,
    cleared: bool,
    loaded_at: datetime,
    now: datetime,
) -> InstanceHealth:
    gpus = fixture.gpus
    if cleared:
        reset = {
            "utilisation_pct": 0,
            "memory_used_pct": 0,
            "temperature_c": IDLE_TEMPERATURE_C,
            "thermal_throttling": False,
            "ecc_uncorrected": 0,
        }
        gpus = [gpu.model_copy(update=reset) for gpu in gpus]
    xids = (
        []
        if cleared
        else [
            XidError(
                code=item.code,
                gpu_index=item.gpu_index,
                meaning=item.meaning,
                occurred_at=loaded_at - timedelta(minutes=item.minutes_ago),
            )
            for item in fixture.xid_errors
        ]
    )
    return InstanceHealth(
        instance_id=fixture.instance_id,
        status=status,
        observed_at=now,
        average_utilisation_pct=round(sum(gpu.utilisation_pct for gpu in gpus) / len(gpus)),
        max_temperature_c=max(gpu.temperature_c for gpu in gpus),
        max_safe_temperature_c=MAX_SAFE_TEMPERATURE_C,
        thermal_throttling=any(gpu.thermal_throttling for gpu in gpus),
        ecc_uncorrected_total=sum(gpu.ecc_uncorrected for gpu in gpus),
        xid_error_count=len(xids),
        gpus=gpus,
        xid_errors=xids,
    )


def event_views(fixture: InstanceFixture, *, loaded_at: datetime) -> list[InstanceEvent]:
    return [
        InstanceEvent(
            event_id=f"ev-{fixture.instance_id}-{number}",
            instance_id=fixture.instance_id,
            severity=item.severity,
            kind=item.kind,
            message=item.message,
            occurred_at=loaded_at - timedelta(minutes=item.minutes_ago),
        )
        for number, item in enumerate(fixture.events, start=1)
    ]
