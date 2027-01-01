"""`read_operation` / `write_operation`: `@operation` with this connector's conventions.

A title, a description and a group are required everywhere: a workflow author picks an
operation by them in the builder, and an `AGENT` node's model picks its tools by them.
"""

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final

from pydantic import BaseModel

from connectors_gpucloud.models import ApiErrorCode
from engine.graph.tools import OpClass
from engine.tools.sdk import Callback, Freshness, OperationMethod, operation

ACCOUNTS: Final = "Accounts"
INSTANCES: Final = "Instances"
INCIDENTS: Final = "Incidents"
BILLING: Final = "Usage & cost"
CAPACITY: Final = "Capacity & quotas"
KNOWLEDGE: Final = "Help articles"
SUPPORT: Final = "Support"

OF_ACCOUNT: Final = ("account_id",)
"""The read returns the data of this account."""
PUBLIC: Final[tuple[str, ...]] = ()
"""The read returns the same for every customer."""

ERROR_LABELS: Final[Mapping[ApiErrorCode, str]] = {
    ApiErrorCode.NOT_FOUND: "Akasha Compute has no record of this",
    ApiErrorCode.OPERATION_IN_PROGRESS: "Another operation on this instance is still running",
    ApiErrorCode.INSTANCE_STOPPED: "The instance is stopped, so it cannot be restarted",
    ApiErrorCode.REQUEST_ALREADY_OPEN: "A request to raise this quota is already open",
    ApiErrorCode.LIMIT_NOT_HIGHER: "The new limit is not above the current one",
}
"""A plain sentence per business code, shown in the builder."""


def read_operation(
    name: str,
    *,
    request: type[BaseModel],
    response: Any,
    freshness: Freshness,
    title: str,
    description: str,
    group: str,
    identity_inputs: Iterable[str],
    business_errors: Iterable[ApiErrorCode] = (),
) -> Callable[[OperationMethod], OperationMethod]:
    """`identity_inputs`: the inputs that decide whose data is read; `PUBLIC` when nobody's is.
    Required, so that a new read states it."""
    codes = tuple(business_errors)
    return operation(
        name,
        op_class=OpClass.READ,
        request=request,
        response=response,
        freshness=freshness,
        timeout_s=5.0,
        title=title,
        description=description,
        group=group,
        identity_inputs=identity_inputs,
        business_errors=(code.value for code in codes),
        business_error_labels={code.value: ERROR_LABELS[code] for code in codes},
    )


def write_operation(
    name: str,
    *,
    request: type[BaseModel],
    response: Any,
    title: str,
    description: str,
    group: str,
    identity_inputs: Iterable[str],
    business_errors: Iterable[ApiErrorCode] = (),
    reconcile: str | None = None,
    callbacks: Iterable[Callback] = (),
) -> Callable[[OperationMethod], OperationMethod]:
    """With `reconcile`, an unknown outcome is settled by that method; without it, by the same
    call under the same key (the API answers a repeated key with the first result)."""
    codes = tuple(business_errors)
    return operation(
        name,
        op_class=OpClass.WRITE_RECONCILABLE if reconcile else OpClass.WRITE_IDEMPOTENT,
        request=request,
        response=response,
        timeout_s=10.0,
        reconcile=reconcile,
        title=title,
        description=description,
        group=group,
        identity_inputs=identity_inputs,
        business_errors=(code.value for code in codes),
        business_error_labels={code.value: ERROR_LABELS[code] for code in codes},
        callbacks=callbacks,
    )
