"""The API's error codes and error body."""

from enum import StrEnum

from connectors_gpucloud.models.base import GpuCloudModel


class ApiErrorCode(StrEnum):
    NOT_FOUND = "NOT_FOUND"
    OPERATION_IN_PROGRESS = "OPERATION_IN_PROGRESS"
    INSTANCE_STOPPED = "INSTANCE_STOPPED"
    REQUEST_ALREADY_OPEN = "REQUEST_ALREADY_OPEN"
    LIMIT_NOT_HIGHER = "LIMIT_NOT_HIGHER"
    INVALID_INPUT = "INVALID_INPUT"
    UNAUTHORIZED = "UNAUTHORIZED"
    UNAVAILABLE = "UNAVAILABLE"
    GATEWAY_TIMEOUT = "GATEWAY_TIMEOUT"


class ApiErrorDetail(GpuCloudModel):
    code: ApiErrorCode
    message: str


class ApiErrorBody(GpuCloudModel):
    """Every reply outside 2xx."""

    error: ApiErrorDetail
