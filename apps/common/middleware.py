import logging
import re
import time
import uuid
from contextvars import ContextVar

request_id_context: ContextVar[str] = ContextVar("request_id", default="-")
_UUID_PATTERN = re.compile(r"^[0-9a-fA-F-]{36}$")
logger = logging.getLogger("iam.http")


class RequestIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        supplied_id = request.headers.get("X-Request-ID", "")
        request_id = supplied_id if _UUID_PATTERN.fullmatch(supplied_id) else str(uuid.uuid4())
        request.request_id = request_id
        token = request_id_context.set(request_id)
        started_at = time.perf_counter()

        try:
            response = self.get_response(request)
        except Exception:
            logger.exception(
                "http_request_failed",
                extra={"method": request.method, "path": request.path},
            )
            raise
        else:
            response["X-Request-ID"] = request_id
            logger.info(
                "http_request",
                extra={
                    "method": request.method,
                    "path": request.path,
                    "status_code": response.status_code,
                    "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
                },
            )
            return response
        finally:
            request_id_context.reset(token)
