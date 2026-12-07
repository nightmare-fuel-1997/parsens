"""HTTP & WebSocket error-reporting middlewares with X-Request-ID correlation."""

from __future__ import annotations

import re
import uuid

from apps.monitoring.error_reporting import (
    build_http_context,
    report_exception,
    report_message,
    sanitize_text,
    sanitize_value,
)

_REQ_ID_CLEAN_RE = re.compile(r"[^A-Za-z0-9._\-]")


def _resolve_request_id(request) -> str:
    raw = str(request.META.get("HTTP_X_REQUEST_ID", "") or "").strip()
    cleaned = _REQ_ID_CLEAN_RE.sub("", raw)[:64]
    return cleaned or uuid.uuid4().hex[:12]


class ErrorReportingMiddleware:
    """Assign `request.request_id`, attach `X-Request-ID`, and report unhandled 5xx/exceptions."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        req_id = _resolve_request_id(request)
        request.request_id = req_id

        response = self.get_response(request)
        try:
            response["X-Request-ID"] = req_id
        except Exception:
            pass

        status_code = getattr(response, "status_code", 200)
        if status_code >= 500 and not getattr(request, "_error_reported", False):
            ctx = build_http_context(request)
            ctx["status_code"] = status_code
            try:
                content = getattr(response, "content", b"")
                if isinstance(content, (bytes, bytearray)) and content:
                    ctx["response_preview"] = sanitize_text(
                        bytes(content[:500]).decode("utf-8", errors="replace"),
                        max_len=300,
                    )
            except Exception:
                pass
            report_message(
                title=f"HTTP {status_code}",
                message=f"{getattr(request, 'method', '')} {getattr(request, 'path', '')} returned {status_code}",
                source="http",
                level="ERROR",
                location=f"{getattr(request, 'method', 'HTTP')} {getattr(request, 'path', '/')}",
                func=str(ctx.get("view") or "http_response"),
                context=ctx,
                request_id=req_id,
                fingerprint_parts=("http_status", status_code, getattr(request, "method", ""), ctx.get("view") or getattr(request, "path", "")),
            )
            try:
                request._error_reported = True
            except Exception:
                pass

        return response

    def process_exception(self, request, exception):
        if getattr(request, "_error_reported", False):
            return None
        req_id = getattr(request, "request_id", None) or _resolve_request_id(request)
        ctx = build_http_context(request)
        report_exception(exception, source="http", context=ctx, request_id=req_id)
        try:
            request._error_reported = True
        except Exception:
            pass
        return None


class WebSocketErrorReportingMiddleware:
    """ASGI middleware catching unhandled WebSocket consumer exceptions (strips ?token=)."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "websocket":
            return await self.inner(scope, receive, send)
        try:
            return await self.inner(scope, receive, send)
        except Exception as exc:
            client = scope.get("client")
            client_str = f"{client[0]}:{client[1]}" if isinstance(client, (list, tuple)) and len(client) >= 2 else ""
            route_kwargs = (scope.get("url_route") or {}).get("kwargs") or {}
            ws_ctx = {
                "path": scope.get("path", ""),
                "client": client_str,
                "route_kwargs": sanitize_value(dict(route_kwargs), max_str=100),
            }
            report_exception(exc, source="websocket", context=ws_ctx)
            raise
