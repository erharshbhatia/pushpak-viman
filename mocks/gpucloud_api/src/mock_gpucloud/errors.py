"""The error the route handlers raise, and its body."""

from starlette.responses import JSONResponse

from connectors_gpucloud.models import ApiErrorBody, ApiErrorCode, ApiErrorDetail

HTTP_STATUS = {
    ApiErrorCode.NOT_FOUND: 404,
    ApiErrorCode.OPERATION_IN_PROGRESS: 409,
    ApiErrorCode.INSTANCE_STOPPED: 422,
    ApiErrorCode.REQUEST_ALREADY_OPEN: 409,
    ApiErrorCode.LIMIT_NOT_HIGHER: 422,
    ApiErrorCode.INVALID_INPUT: 400,
    ApiErrorCode.UNAUTHORIZED: 401,
    ApiErrorCode.UNAVAILABLE: 503,
    ApiErrorCode.GATEWAY_TIMEOUT: 504,
}


class ApiError(Exception):
    def __init__(self, code: ApiErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def response(self) -> JSONResponse:
        body = ApiErrorBody(error=ApiErrorDetail(code=self.code, message=self.message))
        return JSONResponse(body.model_dump(mode="json"), status_code=HTTP_STATUS[self.code])
