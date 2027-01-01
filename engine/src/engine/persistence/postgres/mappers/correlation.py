"""`correlation` rows ↔ `Correlation`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.correlation import Correlation
from engine.domain.traversal import TraversalId


def correlation_to_row(correlation: Correlation) -> dict[str, Any]:
    return {
        "tenant_id": correlation.tenant_id,
        "source": correlation.source,
        "correlation_key": correlation.correlation_key,
        "traversal_id": correlation.traversal_id,
        "node_id": correlation.node_id,
        "registered_at": correlation.registered_at,
        "expires_at": correlation.expires_at,
    }


def correlation_from_row(row: RowMapping) -> Correlation:
    return Correlation(
        tenant_id=row["tenant_id"],
        source=row["source"],
        correlation_key=row["correlation_key"],
        traversal_id=TraversalId(row["traversal_id"]),
        node_id=row["node_id"],
        registered_at=row["registered_at"],
        expires_at=row["expires_at"],
    )
