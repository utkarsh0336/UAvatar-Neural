"""RFC 9457 problem+json errors with stable codes (API_Design_UI.md section 9). Never echo user content."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM = "application/problem+json"
_CODES = {400: "VALIDATION_ERROR", 401: "AUTH_REQUIRED", 403: "FORBIDDEN", 404: "RESOURCE_NOT_FOUND",
          405: "METHOD_NOT_ALLOWED", 409: "CONFLICT", 410: "SESSION_EXPIRED", 413: "PAYLOAD_TOO_LARGE",
          422: "INVALID_INPUT", 429: "RATE_LIMITED", 503: "SERVICE_UNAVAILABLE"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, title: str, detail: str = "", **extra):
        self.status, self.code, self.title, self.detail, self.extra = status, code, title, detail, extra


def problem(request: Request, status: int, code: str, title: str, detail: str = "", **extra) -> JSONResponse:
    body = {"type": "about:blank", "title": title, "status": status, "code": code,
            "detail": detail or title, "request_id": getattr(request.state, "request_id", ""), **extra}
    return JSONResponse(body, status_code=status, media_type=PROBLEM)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(request: Request, e: ApiError):
        return problem(request, e.status, e.code, e.title, e.detail, **e.extra)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, e: StarletteHTTPException):
        return problem(request, e.status_code, _CODES.get(e.status_code, "HTTP_ERROR"), str(e.detail))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, e: RequestValidationError):
        fields = [{"field": ".".join(str(p) for p in err["loc"][1:]), "message": err["msg"]} for err in e.errors()]
        return problem(request, 422, "INVALID_INPUT", "Invalid input", field_errors=fields)
