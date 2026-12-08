"""Agent-ready Telegram error reporting engine for Parsense backend & frontend.

Uses Python standard library only (`urllib.request`, `traceback`, `linecache`)
so reporting works even when external services or dependencies are degraded.
"""

from __future__ import annotations

import contextvars
import hashlib
import html
import json
import linecache
import logging
import os
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
from typing import Any

_IN_REPORTING: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "_parsense_in_error_reporting", default=False
)

_MAX_TELEGRAM_CHARS = 4096
_TARGET_TELEGRAM_CHARS = 3950
_MAX_PENDING_TASKS = 50

_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "old_pw",
    "new_pw",
    "pwd",
    "passphrase",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "otp",
    "totp",
    "credential",
    "private_key",
    "refresh",
    "access",
    "jwt",
    "session",
    "csrf",
    "claim_code",
    "bot_token",
)

_SENSITIVE_EXACT_KEYS = frozenset(
    {
        "code",
        "mfa_code",
        "otp_code",
        "verification_code",
        "recovery_code",
        "phone",
        "phone_number",
        "email",
        "recipient",
        "recipients",
    }
)

_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"bot\d+:[A-Za-z0-9_\-]{10,}"), "bot[REDACTED]"),
    (
        re.compile(
            r"""(["'](?:[a-z0-9_]*(?:password|passwd|old_pw|new_pw|secret|token|otp|totp|refresh|access|api_key|claim_code)[a-z0-9_]*|code|mfa_code|phone|phone_number|email|recipient)["']\s*:\s*["'])[^"']*(["'])""",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]\2",
    ),
    (
        re.compile(
            r"(^|[?&])([a-z0-9_]*(?:token|access|refresh|api_key|password|passwd|secret|otp)=)[^&\s]+",
            re.IGNORECASE,
        ),
        r"\1\2[REDACTED]",
    ),
    (
        re.compile(r"((?:postgres(?:ql)?|redis|rediss|amqp|amqps)://)[^/\s@]+@", re.IGNORECASE),
        r"\1[REDACTED]@",
    ),
)

_NUM_NORMALIZE_RE = re.compile(r"\b\d+\b")
_UUID_NORMALIZE_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)

_EXECUTOR_LOCK = threading.Lock()
_EXECUTOR: ThreadPoolExecutor | None = None
_PENDING_LOCK = threading.Lock()
_PENDING_COUNT = 0

_MEM_LOCK = threading.Lock()
_MEM_FP_EXPIRY: dict[str, float] = {}
_MEM_FP_SUPPRESSED: dict[str, int] = {}
_MEM_RATE_COUNTS: dict[tuple[str, int], int] = {}
_ERROR_REDIS_CLIENTS: dict[str, Any] = {}


@dataclass(frozen=True)
class ErrorReportingConfig:
    """Resolved runtime configuration for Telegram error reporting."""

    enabled: bool
    bot_token: str
    chat_id: str
    thread_id: int | None
    api_base_url: str
    proxy_url: str
    dedup_sec: int
    max_per_min: int
    timeout_sec: float
    env: str
    service: str
    release: str


def _get_setting_or_env(name: str, default: Any = "") -> Any:
    try:
        from django.conf import settings

        if settings.configured and hasattr(settings, name):
            val = getattr(settings, name)
            if val is not None:
                return val
    except Exception:
        pass
    return os.environ.get(name, default)


def _as_bool(val: Any, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    if val is None or val == "":
        return default
    raw = str(val).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _as_int(val: Any, default: int) -> int:
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def _as_float(val: Any, default: float) -> float:
    try:
        if val is None or str(val).strip() == "":
            return default
        return float(str(val).strip())
    except (TypeError, ValueError):
        return default


def _infer_service_name() -> str:
    argv = " ".join(sys.argv).lower()
    if "parsense.subscriber" in argv:
        return os.environ.get("SUBSCRIBER_CLIENT_ID") or "subscriber"
    if "celery" in argv:
        if "beat" in argv:
            return "celery-beat"
        return "celery-worker"
    if "daphne" in argv:
        return "daphne"
    if "manage.py" in argv:
        return "manage"
    return "backend"


def _infer_env() -> str:
    try:
        from django.conf import settings

        if settings.configured:
            return "development" if getattr(settings, "DEBUG", False) else "production"
    except Exception:
        pass
    return "production"


def get_error_reporting_config() -> ErrorReportingConfig:
    """Resolve current Telegram error reporting configuration from Django settings / env."""
    bot_token = str(_get_setting_or_env("TELEGRAM_ERROR_BOT_TOKEN", "") or "").strip()
    chat_id = str(_get_setting_or_env("TELEGRAM_ERROR_CHAT_ID", "") or "").strip()

    raw_enabled = _get_setting_or_env("TELEGRAM_ERROR_REPORTING_ENABLED", "")
    has_creds = bool(bot_token and chat_id)
    enabled = _as_bool(raw_enabled, has_creds) and has_creds

    raw_thread = _get_setting_or_env("TELEGRAM_ERROR_THREAD_ID", "")
    thread_id = _as_int(raw_thread, 0) or None

    api_base_url = (
        str(_get_setting_or_env("TELEGRAM_API_BASE_URL", "https://api.telegram.org") or "")
        .strip()
        .rstrip("/")
        or "https://api.telegram.org"
    )
    proxy_url = str(_get_setting_or_env("TELEGRAM_PROXY_URL", "") or "").strip()
    dedup_sec = max(0, _as_int(_get_setting_or_env("TELEGRAM_ERROR_DEDUP_SEC", 60), 60))
    max_per_min = max(1, _as_int(_get_setting_or_env("TELEGRAM_ERROR_MAX_PER_MIN", 20), 20))
    timeout_sec = max(0.5, _as_float(_get_setting_or_env("TELEGRAM_ERROR_TIMEOUT_SEC", 5.0), 5.0))

    env = str(_get_setting_or_env("PARSENSE_ENV", "") or "").strip() or _infer_env()
    service = str(_get_setting_or_env("PARSENSE_SERVICE_NAME", "") or "").strip() or _infer_service_name()
    release = (
        str(_get_setting_or_env("PARSENSE_RELEASE", "") or "").strip()
        or str(os.environ.get("PARSENSE_TAG", "") or "").strip()
        or "1.0.0"
    )

    return ErrorReportingConfig(
        enabled=enabled,
        bot_token=bot_token,
        chat_id=chat_id,
        thread_id=thread_id,
        api_base_url=api_base_url,
        proxy_url=proxy_url,
        dedup_sec=dedup_sec,
        max_per_min=max_per_min,
        timeout_sec=timeout_sec,
        env=env,
        service=service,
        release=release,
    )


def _is_sensitive_key(key: str) -> bool:
    low = key.lower().strip()
    return low in _SENSITIVE_EXACT_KEYS or any(part in low for part in _SENSITIVE_KEY_PARTS)


def _truncate_str(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    if max_len <= 3:
        return text[:max_len]
    return text[: max_len - 3] + "..."


def sanitize_text(text: Any, *, max_len: int = 1000) -> str:
    """Redact credentials/tokens from free-form text and enforce length cap."""
    raw = "" if text is None else str(text)
    for pattern, repl in _REDACT_PATTERNS:
        raw = pattern.sub(repl, raw)
    return _truncate_str(raw, max_len)


def sanitize_value(value: Any, *, depth: int = 0, max_str: int = 300) -> Any:
    """Recursively redact sensitive keys/strings and bound size for error context."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, bytes):
        return sanitize_text(value.decode("utf-8", errors="replace"), max_len=max_str)
    if isinstance(value, str):
        return sanitize_text(value, max_len=max_str)
    if depth >= 4:
        return sanitize_text(repr(value), max_len=max_str)

    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 20:
                out["..."] = f"+{len(value) - 20} keys"
                break
            key_str = sanitize_text(str(k), max_len=80)
            if _is_sensitive_key(key_str):
                out[key_str] = "[REDACTED]"
            else:
                out[key_str] = sanitize_value(v, depth=depth + 1, max_str=max_str)
        return out

    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        items = [sanitize_value(item, depth=depth + 1, max_str=max_str) for item in seq[:10]]
        if len(seq) > 10:
            items.append(f"...(+{len(seq) - 10})")
        return items

    return sanitize_text(repr(value), max_len=max_str)


def _to_repo_path(filename: str) -> tuple[str, bool]:
    """Normalize runtime file path to repo-relative `backend/...` and flag in-app frames."""
    norm = filename.replace("\\", "/")
    for marker in ("/backend/", "/app/"):
        if marker in norm:
            tail = norm.split(marker, 1)[1].lstrip("/")
            if tail.startswith(("apps/", "parsense/", "config/")):
                return f"backend/{tail}", True
            return f"backend/{tail}", False

    for prefix in ("apps/", "parsense/", "config/"):
        idx = norm.find(prefix)
        if idx != -1 and "site-packages" not in norm:
            return f"backend/{norm[idx:]}", True

    if "site-packages/" in norm:
        return norm.split("site-packages/", 1)[1], False
    return norm, False


def _build_code_snippet(filename: str, lineno: int, radius: int = 3) -> str:
    """Read ±radius lines around `lineno` with `>>>` marker on the failing line."""
    if not filename or lineno <= 0:
        return ""
    lines: list[str] = []
    start = max(1, lineno - radius)
    for ln in range(start, lineno + radius + 1):
        src_line = linecache.getline(filename, ln)
        if not src_line:
            continue
        clean = sanitize_text(src_line.rstrip("\r\n"), max_len=140)
        prefix = ">>>" if ln == lineno else "   "
        lines.append(f"{prefix} {ln:>4}: {clean}")
    return "\n".join(lines)


def _extract_safe_locals(frame) -> dict[str, str]:
    """Extract compact, redacted non-dunder locals from a traceback frame."""
    if frame is None:
        return {}
    raw_locals = getattr(frame, "f_locals", None)
    if not isinstance(raw_locals, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in raw_locals.items():
        if len(out) >= 8:
            break
        key = str(k)
        if key.startswith("__") or key in {"self", "cls", "request", "response"}:
            continue
        if callable(v) or isinstance(v, type):
            continue
        if type(v).__name__ == "module":
            continue
        if _is_sensitive_key(key):
            out[key] = "[REDACTED]"
            continue
        try:
            if isinstance(v, (dict, list, tuple, set)):
                rendered = json.dumps(sanitize_value(v, depth=1, max_str=60), ensure_ascii=False, default=str)
            else:
                rendered = sanitize_text(repr(v), max_len=80)
        except Exception:
            rendered = "<unprintable>"
        out[key] = _truncate_str(rendered, 80)
    return out


def _format_frame_line(filename: str, lineno: int, func: str, code_line: str = "") -> str:
    repo_path, _ = _to_repo_path(filename)
    head = f"  {repo_path}:{lineno} in {func}()"
    if code_line:
        return f"{head}\n    {sanitize_text(code_line.strip(), max_len=120)}"
    return head


def _extract_exception_info(exc_type, exc_value, exc_tb) -> dict[str, Any]:
    """Extract deepest in-app location, snippet, locals, and compact traceback."""
    frames: list[tuple[Any, str, int, str, str, bool]] = []
    tb = exc_tb
    while tb is not None:
        frame = tb.tb_frame
        lineno = tb.tb_lineno
        filename = frame.f_code.co_filename
        func = frame.f_code.co_name
        repo_path, in_app = _to_repo_path(filename)
        code_line = linecache.getline(filename, lineno).strip()
        frames.append((frame, filename, lineno, func, code_line, in_app))
        tb = tb.tb_next

    primary = None
    for item in reversed(frames):
        if item[5]:
            primary = item
            break
    if primary is None and frames:
        primary = frames[-1]

    if primary is not None:
        p_frame, p_file, p_line, p_func, _, _ = primary
        repo_path, _ = _to_repo_path(p_file)
        snippet = _build_code_snippet(p_file, p_line)
        locals_map = _extract_safe_locals(p_frame)
    else:
        repo_path, p_line, p_func, snippet, locals_map = "unknown", 0, "?", "", {}

    # Compact traceback: keep all in-app frames plus outermost & innermost frames
    selected: list[str] = []
    skipped = 0
    total = len(frames)
    for idx, (_, fname, lno, func, code_line, in_app) in enumerate(frames):
        keep = in_app or idx == 0 or idx >= total - 2
        if keep:
            if skipped:
                selected.append(f"  ... ({skipped} framework frame(s) omitted)")
                skipped = 0
            selected.append(_format_frame_line(fname, lno, func, code_line))
        else:
            skipped += 1
    if skipped:
        selected.append(f"  ... ({skipped} framework frame(s) omitted)")

    # Include direct cause/context header if chained
    cause = getattr(exc_value, "__cause__", None) or getattr(exc_value, "__context__", None)
    cause_line = ""
    if cause is not None and not getattr(exc_value, "__suppress_context__", False):
        cause_line = f"Caused by {type(cause).__name__}: {sanitize_text(str(cause), max_len=160)}\n"

    tb_text = cause_line + "\n".join(selected)
    if not tb_text.strip() and exc_type is not None:
        tb_text = sanitize_text(
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb)),
            max_len=1800,
        )

    return {
        "exc_type": exc_type.__name__ if exc_type is not None else "Exception",
        "exc_msg": sanitize_text(str(exc_value or ""), max_len=500),
        "repo_path": repo_path,
        "lineno": p_line,
        "func": p_func,
        "snippet": snippet,
        "locals": locals_map,
        "traceback": tb_text,
    }


def compute_fingerprint(*parts: Any) -> str:
    """Compute stable 10-char SHA-256 fingerprint for deduplication."""
    normalized: list[str] = []
    for p in parts:
        raw = "" if p is None else str(p)
        raw = _UUID_NORMALIZE_RE.sub("<uuid>", raw)
        raw = _NUM_NORMALIZE_RE.sub("<n>", raw)
        normalized.append(raw.strip())
    digest = hashlib.sha256("|".join(normalized).encode("utf-8")).hexdigest()
    return digest[:10]


def mark_exception_reported(exc: BaseException | None) -> None:
    """Tag exception instance so downstream handlers do not double-send."""
    if exc is None:
        return
    try:
        setattr(exc, "_telegram_reported", True)
    except Exception:
        pass


def is_exception_reported(exc: BaseException | None) -> bool:
    """Return True if this exception instance was already dispatched to Telegram."""
    if exc is None:
        return False
    return bool(getattr(exc, "_telegram_reported", False))


def _redis_client_for_errors():
    import redis

    url = str(_get_setting_or_env("REDIS_URL", "") or os.environ.get("REDIS_URL", "")).strip()
    if not url:
        return None
    with _MEM_LOCK:
        client = _ERROR_REDIS_CLIENTS.get(url)
        if client is None:
            client = redis.Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=0.4,
                socket_timeout=0.4,
            )
            _ERROR_REDIS_CLIENTS[url] = client
        return client


def _check_memory_dedup_and_rate(
    fingerprint: str, cfg: ErrorReportingConfig, *, rate_scope: str = "backend"
) -> tuple[bool, int]:
    now = time.time()
    bucket = int(now // 60)
    with _MEM_LOCK:
        # Prune old buckets/entries
        for k in [k for k in _MEM_RATE_COUNTS if k[1] < bucket - 2]:
            _MEM_RATE_COUNTS.pop(k, None)
        for fp_k in [k for k, exp in _MEM_FP_EXPIRY.items() if exp <= now]:
            _MEM_FP_EXPIRY.pop(fp_k, None)

        if cfg.dedup_sec > 0:
            exp = _MEM_FP_EXPIRY.get(fingerprint, 0.0)
            if exp > now:
                _MEM_FP_SUPPRESSED[fingerprint] = _MEM_FP_SUPPRESSED.get(fingerprint, 0) + 1
                return False, 0

        rate_bucket_key = (rate_scope, bucket)
        cur_rate = _MEM_RATE_COUNTS.get(rate_bucket_key, 0) + 1
        _MEM_RATE_COUNTS[rate_bucket_key] = cur_rate
        if cur_rate > cfg.max_per_min:
            return False, 0

        suppressed = _MEM_FP_SUPPRESSED.pop(fingerprint, 0)
        if cfg.dedup_sec > 0:
            _MEM_FP_EXPIRY[fingerprint] = now + cfg.dedup_sec
        return True, suppressed


def _check_dedup_and_rate_limit(
    fingerprint: str, cfg: ErrorReportingConfig, *, rate_scope: str = "backend"
) -> tuple[bool, int]:
    """Deduplicate by fingerprint (`dedup_sec`) and cap sends (`max_per_min`) per scope."""
    try:
        r = _redis_client_for_errors()
        if r is None:
            return _check_memory_dedup_and_rate(fingerprint, cfg, rate_scope=rate_scope)

        fp_key = f"err_report:fp:{fingerprint}"
        sup_key = f"err_report:fp_sup:{fingerprint}"
        bucket = int(time.time() // 60)
        rate_key = f"err_report:rate:{rate_scope}:{bucket}"

        if cfg.dedup_sec > 0 and r.exists(fp_key):
            r.incr(sup_key)
            r.expire(sup_key, max(cfg.dedup_sec * 4, 300))
            return False, 0

        count = int(r.incr(rate_key))
        if count == 1:
            r.expire(rate_key, 90)
        if count > cfg.max_per_min:
            return False, 0

        if cfg.dedup_sec > 0:
            acquired = r.set(fp_key, "1", nx=True, ex=cfg.dedup_sec)
            if not acquired:
                r.incr(sup_key)
                r.expire(sup_key, max(cfg.dedup_sec * 4, 300))
                return False, 0

        sup_raw = r.getdel(sup_key) if hasattr(r, "getdel") else None
        if sup_raw is None and not hasattr(r, "getdel"):
            sup_raw = r.get(sup_key)
            if sup_raw is not None:
                r.delete(sup_key)
        suppressed = int(sup_raw) if sup_raw else 0
        return True, suppressed
    except Exception:
        return _check_memory_dedup_and_rate(fingerprint, cfg, rate_scope=rate_scope)


def _format_tehran_time(now: datetime | None = None) -> str:
    dt = now or datetime.now(dt_timezone.utc)
    try:
        from apps.common.jalali import format_jalali_datetime

        return format_jalali_datetime(dt) + " IRST"
    except Exception:
        return dt.isoformat()


def _format_context_lines(context: dict[str, Any] | None, locals_map: dict[str, str] | None = None) -> str:
    lines: list[str] = []
    if context:
        cleaned = sanitize_value(context, depth=0, max_str=220)
        if isinstance(cleaned, dict):
            for k, v in cleaned.items():
                if isinstance(v, (dict, list)):
                    v_str = json.dumps(v, ensure_ascii=False, default=str)
                else:
                    v_str = str(v)
                lines.append(f"{k}: {_truncate_str(v_str, 220)}")
    if locals_map:
        pairs = [f"{k}={v}" for k, v in locals_map.items()]
        lines.append(f"locals: {_truncate_str(', '.join(pairs), 360)}")
    return "\n".join(lines)


def _trim_traceback_middle(tb_text: str, max_chars: int) -> str:
    if max_chars <= 40:
        return _truncate_str(tb_text, max(0, max_chars))
    if len(tb_text) <= max_chars:
        return tb_text
    lines = tb_text.splitlines()
    if len(lines) <= 4:
        return _truncate_str(tb_text, max_chars)
    head = "\n".join(lines[:4])
    tail = "\n".join(lines[-4:])
    combined = f"{head}\n  ... (truncated)\n{tail}"
    if len(combined) <= max_chars:
        return combined
    return _truncate_str(tb_text[-max_chars:], max_chars)


def format_telegram_html(payload: dict[str, Any]) -> str:
    """Format an agent-ready Telegram HTML error report strictly <= 4096 chars."""
    level = str(payload.get("level") or "ERROR").upper()
    is_frontend = payload.get("source") == "frontend"
    badge = "🌐" if is_frontend else ("🟠" if level == "CRITICAL" else "🔴")
    service = html.escape(_truncate_str(str(payload.get("service") or "backend"), 40))
    env = html.escape(_truncate_str(str(payload.get("env") or "production"), 24))
    release = html.escape(_truncate_str(str(payload.get("release") or "1.0.0"), 32))

    fp = html.escape(str(payload.get("fingerprint") or "unknown"))
    req_id = html.escape(_truncate_str(str(payload.get("request_id") or "-"), 40))
    ts_str = html.escape(str(payload.get("timestamp") or _format_tehran_time()))
    suppressed = int(payload.get("suppressed") or 0)
    dedup_sec = int(payload.get("dedup_sec") or 60)

    header = f"{badge} <b>[{html.escape(level)}]</b> <code>{service}</code> · <code>{env}</code> · <code>{release}</code>"
    meta = f"<b>FP:</b> <code>{fp}</code> | <b>Req:</b> <code>{req_id}</code> | <b>Time:</b> <code>{ts_str}</code>"
    if suppressed > 0:
        meta += f"\n<i>(+{suppressed} suppressed in last {dedup_sec}s)</i>"

    exc_type = html.escape(_truncate_str(str(payload.get("exc_type") or "Error"), 120))
    exc_msg = html.escape(_truncate_str(sanitize_text(payload.get("exc_msg") or "", max_len=450), 450))
    exc_block = f"<b>Exception:</b>\n<code>{exc_type}: {exc_msg}</code>"

    location = _truncate_str(str(payload.get("location") or "unknown:0"), 180)
    func = _truncate_str(str(payload.get("func") or "?"), 80)
    loc_block = f"<b>Location:</b>\n<code>{html.escape(location)}</code> in <code>{html.escape(func)}()</code>"

    sections = [header, meta, exc_block, loc_block]

    snippet = str(payload.get("snippet") or "").strip()
    if snippet:
        snippet_clean = html.escape(_truncate_str(snippet, 850))
        sections.append(f"<b>Code:</b>\n<pre>{snippet_clean}</pre>")

    source = html.escape(_truncate_str(str(payload.get("source") or "backend"), 32))
    ctx_raw = str(payload.get("context_text") or "").strip()
    if ctx_raw:
        ctx_clean = html.escape(_truncate_str(ctx_raw, 1100))
        sections.append(f"<b>Context ({source}):</b>\n<pre>{ctx_clean}</pre>")

    base_text = "\n\n".join(sections)

    tb_raw = str(payload.get("traceback") or "").strip()
    if tb_raw:
        prefix = "\n\n<b>Traceback:</b>\n<pre>"
        suffix = "</pre>"
        budget = _TARGET_TELEGRAM_CHARS - len(base_text) - len(prefix) - len(suffix)
        if budget > 80:
            # Escape budget conservatively (escaped text can grow slightly for <, >, &)
            raw_budget = max(60, int(budget * 0.85))
            trimmed = _trim_traceback_middle(tb_raw, raw_budget)
            escaped_tb = html.escape(trimmed)
            while len(base_text) + len(prefix) + len(escaped_tb) + len(suffix) > _MAX_TELEGRAM_CHARS and len(trimmed) > 40:
                trimmed = trimmed[: int(len(trimmed) * 0.8)]
                escaped_tb = html.escape(trimmed)
            if len(base_text) + len(prefix) + len(escaped_tb) + len(suffix) <= _MAX_TELEGRAM_CHARS:
                base_text = base_text + prefix + escaped_tb + suffix

    if len(base_text) <= _MAX_TELEGRAM_CHARS:
        return base_text

    # Hard fallback if context/snippet or HTML escaping pushed above 4096
    minimal = "\n\n".join([header, meta, exc_block, loc_block])
    if len(minimal) <= _MAX_TELEGRAM_CHARS:
        return minimal
    compact_msg = html.escape(_truncate_str(sanitize_text(payload.get("exc_msg") or "", max_len=200), 200))
    compact_loc = html.escape(_truncate_str(str(payload.get("location") or "unknown:0"), 80))
    compact = "\n\n".join(
        [
            header,
            meta,
            f"<b>Exception:</b>\n<code>{exc_type}: {compact_msg}</code>",
            f"<b>Location:</b>\n<code>{compact_loc}</code> in <code>{html.escape(func)}()</code>",
        ]
    )
    if len(compact) <= _MAX_TELEGRAM_CHARS:
        return compact
    plain = re.sub(r"<[^>]+>", "", compact)
    return plain[: _MAX_TELEGRAM_CHARS - 3] + "..."


def send_telegram_message(text: str, cfg: ErrorReportingConfig | None = None) -> tuple[bool, str]:
    """Synchronously POST one HTML message to the configured Telegram Bot API endpoint."""
    cfg = cfg or get_error_reporting_config()
    if not cfg.bot_token or not cfg.chat_id:
        return False, "missing_bot_token_or_chat_id"

    url = f"{cfg.api_base_url.rstrip('/')}/bot{cfg.bot_token}/sendMessage"
    body: dict[str, Any] = {
        "chat_id": cfg.chat_id,
        "text": text[:_MAX_TELEGRAM_CHARS],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if cfg.thread_id is not None:
        body["message_thread_id"] = cfg.thread_id

    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        if cfg.proxy_url:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": cfg.proxy_url, "https": cfg.proxy_url})
            )
            resp_ctx = opener.open(req, timeout=cfg.timeout_sec)
        else:
            resp_ctx = urllib.request.urlopen(req, timeout=cfg.timeout_sec)
        with resp_ctx as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return (200 <= resp.status < 300), raw[:200]
    except urllib.error.HTTPError as exc:
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            err_body = str(exc)
        return False, f"http_{exc.code}:{sanitize_text(err_body, max_len=160)}"
    except Exception as exc:
        return False, sanitize_text(repr(exc), max_len=160)


def _get_executor() -> ThreadPoolExecutor:
    global _EXECUTOR
    if _EXECUTOR is None:
        with _EXECUTOR_LOCK:
            if _EXECUTOR is None:
                _EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="tg-err")
    return _EXECUTOR


def _dispatch_payload(payload: dict[str, Any], *, cfg: ErrorReportingConfig, sync: bool = False) -> dict[str, Any]:
    fp = str(payload["fingerprint"])
    if not cfg.enabled:
        return {"sent": False, "reason": "disabled", "fingerprint": fp}

    rate_scope = "frontend" if payload.get("source") == "frontend" else "backend"
    allowed, suppressed = _check_dedup_and_rate_limit(fp, cfg, rate_scope=rate_scope)
    if not allowed:
        return {"sent": False, "reason": "dedup_or_rate_limited", "fingerprint": fp}

    payload["suppressed"] = suppressed
    payload["dedup_sec"] = cfg.dedup_sec
    html_text = format_telegram_html(payload)

    def _run_send() -> tuple[bool, str]:
        global _PENDING_COUNT
        token = _IN_REPORTING.set(True)
        try:
            return send_telegram_message(html_text, cfg)
        finally:
            _IN_REPORTING.reset(token)
            if not sync:
                with _PENDING_LOCK:
                    _PENDING_COUNT = max(0, _PENDING_COUNT - 1)

    if sync:
        ok, detail = _run_send()
        return {"sent": ok, "detail": detail, "fingerprint": fp, "html_len": len(html_text)}

    global _PENDING_COUNT
    with _PENDING_LOCK:
        if _PENDING_COUNT >= _MAX_PENDING_TASKS:
            return {"sent": False, "reason": "queue_full", "fingerprint": fp}
        _PENDING_COUNT += 1

    try:
        _get_executor().submit(_run_send)
    except Exception:
        with _PENDING_LOCK:
            _PENDING_COUNT = max(0, _PENDING_COUNT - 1)
        return {"sent": False, "reason": "executor_error", "fingerprint": fp}

    return {"sent": True, "queued": True, "fingerprint": fp}


def report_exception(
    exc: BaseException,
    *,
    source: str,
    context: dict[str, Any] | None = None,
    request_id: str | None = None,
    level: str = "ERROR",
    sync: bool = False,
    cfg: ErrorReportingConfig | None = None,
) -> dict[str, Any]:
    """Capture a Python exception with file/line/snippet/locals and dispatch to Telegram."""
    if _IN_REPORTING.get():
        return {"sent": False, "reason": "reentrant"}
    if is_exception_reported(exc):
        return {"sent": False, "reason": "already_reported"}

    token = _IN_REPORTING.set(True)
    try:
        cfg = cfg or get_error_reporting_config()
        info = _extract_exception_info(type(exc), exc, exc.__traceback__)
        fp = compute_fingerprint(
            cfg.service,
            source,
            info["exc_type"],
            info["repo_path"],
            info["lineno"],
            info["func"],
        )
        mark_exception_reported(exc)
        payload = {
            "level": level,
            "source": source,
            "service": cfg.service,
            "env": cfg.env,
            "release": cfg.release,
            "fingerprint": fp,
            "request_id": request_id or "-",
            "timestamp": _format_tehran_time(),
            "exc_type": info["exc_type"],
            "exc_msg": info["exc_msg"],
            "location": f"{info['repo_path']}:{info['lineno']}",
            "func": info["func"],
            "snippet": info["snippet"],
            "context_text": _format_context_lines(context, info["locals"]),
            "traceback": info["traceback"],
        }
        return _dispatch_payload(payload, cfg=cfg, sync=sync)
    finally:
        _IN_REPORTING.reset(token)


def report_message(
    title: str,
    message: str,
    *,
    source: str,
    level: str = "ERROR",
    location: str | None = None,
    func: str | None = None,
    snippet: str = "",
    context: dict[str, Any] | None = None,
    request_id: str | None = None,
    fingerprint_parts: tuple[Any, ...] | None = None,
    traceback_text: str = "",
    sync: bool = False,
    cfg: ErrorReportingConfig | None = None,
) -> dict[str, Any]:
    """Report a non-exception error event (500 response, ERROR log record, etc.)."""
    if _IN_REPORTING.get():
        return {"sent": False, "reason": "reentrant"}

    token = _IN_REPORTING.set(True)
    try:
        cfg = cfg or get_error_reporting_config()
        loc = location or "unknown:0"
        fn = func or "?"
        fp_inputs = fingerprint_parts or (cfg.service, source, title, loc, fn, message[:160])
        fp = compute_fingerprint(*fp_inputs)
        payload = {
            "level": level,
            "source": source,
            "service": cfg.service,
            "env": cfg.env,
            "release": cfg.release,
            "fingerprint": fp,
            "request_id": request_id or "-",
            "timestamp": _format_tehran_time(),
            "exc_type": sanitize_text(title, max_len=120),
            "exc_msg": sanitize_text(message, max_len=450),
            "location": loc,
            "func": fn,
            "snippet": snippet,
            "context_text": _format_context_lines(context),
            "traceback": sanitize_text(traceback_text, max_len=1800) if traceback_text else "",
        }
        return _dispatch_payload(payload, cfg=cfg, sync=sync)
    finally:
        _IN_REPORTING.reset(token)


def _extract_js_top_frame(stack: str) -> str:
    for line in stack.splitlines():
        trimmed = line.strip()
        if not trimmed or trimmed.startswith("Error"):
            continue
        if "at " in trimmed or "@" in trimmed or ".tsx" in trimmed or ".ts" in trimmed or ".js" in trimmed:
            return _truncate_str(sanitize_text(trimmed, max_len=160), 160)
    return ""


def report_frontend_error(
    data: dict[str, Any],
    *,
    request_meta: dict[str, Any] | None = None,
    sync: bool = False,
    cfg: ErrorReportingConfig | None = None,
) -> dict[str, Any]:
    """Format and dispatch a sanitized React/browser error report to Telegram."""
    if _IN_REPORTING.get():
        return {"sent": False, "reason": "reentrant"}

    token = _IN_REPORTING.set(True)
    try:
        cfg = cfg or get_error_reporting_config()
        kind = str(data.get("kind") or "window_error")
        name = sanitize_text(data.get("name") or "Error", max_len=120)
        message = sanitize_text(data.get("message") or "", max_len=500)
        stack = sanitize_text(data.get("stack") or "", max_len=2500)
        comp_stack = sanitize_text(data.get("component_stack") or "", max_len=1500)
        route = sanitize_text(data.get("route") or "/", max_len=200)
        top_frame = _extract_js_top_frame(stack) or _extract_js_top_frame(comp_stack) or route

        fp = compute_fingerprint("frontend", kind, name, route, top_frame, message[:120])

        ctx: dict[str, Any] = {
            "kind": kind,
            "route": route,
        }
        if data.get("url"):
            ctx["url"] = sanitize_text(data["url"], max_len=220)
        if data.get("http_status") is not None:
            ctx["http_status"] = data["http_status"]
        if data.get("api_method") or data.get("api_path"):
            ctx["api"] = f"{data.get('api_method', '')} {data.get('api_path', '')}".strip()
        if data.get("viewport"):
            ctx["viewport"] = data["viewport"]
        if request_meta:
            for k, v in request_meta.items():
                if v not in (None, "", []):
                    ctx[k] = v
        if data.get("breadcrumbs"):
            ctx["breadcrumbs"] = data["breadcrumbs"][-5:]

        trace_sections: list[str] = []
        if stack:
            trace_sections.append(stack)
        if comp_stack:
            trace_sections.append("ComponentStack:\n" + comp_stack)

        payload = {
            "level": "ERROR",
            "source": "frontend",
            "service": "frontend",
            "env": cfg.env,
            "release": str(data.get("release") or cfg.release),
            "fingerprint": fp,
            "request_id": str(data.get("request_id") or "-"),
            "timestamp": _format_tehran_time(),
            "exc_type": f"{kind}: {name}",
            "exc_msg": message,
            "location": route,
            "func": top_frame or "browser",
            "snippet": "",
            "context_text": _format_context_lines(ctx),
            "traceback": "\n\n".join(trace_sections),
        }
        return _dispatch_payload(payload, cfg=cfg, sync=sync)
    finally:
        _IN_REPORTING.reset(token)


class TelegramErrorLogHandler(logging.Handler):
    """Logging handler forwarding ERROR/CRITICAL records from any service to Telegram."""

    def __init__(self, level: int = logging.ERROR) -> None:
        super().__init__(level=level)

    def emit(self, record: logging.LogRecord) -> None:
        if _IN_REPORTING.get():
            return
        if record.name.startswith("apps.monitoring.error_reporting"):
            return
        if record.name == "django.security.DisallowedHost":
            return

        try:
            if record.exc_info and record.exc_info[1] is not None:
                exc = record.exc_info[1]
                if is_exception_reported(exc):
                    return
                report_exception(
                    exc,
                    source=f"log:{record.name}",
                    context={
                        "logger": record.name,
                        "log_message": record.getMessage(),
                    },
                    level=record.levelname,
                )
                return

            repo_path, _ = _to_repo_path(record.pathname or "")
            snippet = _build_code_snippet(record.pathname or "", int(record.lineno or 0))
            report_message(
                title=f"Log {record.levelname} ({record.name})",
                message=record.getMessage(),
                source="logging",
                level=record.levelname,
                location=f"{repo_path}:{record.lineno}",
                func=record.funcName or "?",
                snippet=snippet,
                context={"logger": record.name, "process": record.processName, "thread": record.threadName},
                fingerprint_parts=("logging", record.name, repo_path, record.lineno, record.msg),
            )
        except Exception:
            # Never raise out of logging.Handler.emit
            return


def build_http_context(request) -> dict[str, Any]:
    """Build sanitized HTTP request context (zero secrets/raw tokens)."""
    ctx: dict[str, Any] = {
        "method": getattr(request, "method", ""),
        "path": getattr(request, "path", ""),
    }
    resolver_match = getattr(request, "resolver_match", None)
    if resolver_match is not None:
        ctx["view"] = getattr(resolver_match, "view_name", None) or getattr(resolver_match, "route", None)

    get_params = getattr(request, "GET", None)
    if get_params:
        ctx["query"] = sanitize_value(dict(get_params), max_str=120)

    claims = getattr(request, "jwt_claims", None)
    if isinstance(claims, dict):
        if claims.get("org_id"):
            ctx["org_id"] = claims["org_id"]
        if claims.get("roles"):
            ctx["roles"] = claims["roles"]
        if claims.get("support_session"):
            ctx["support_session"] = True
        if claims.get("installer_session"):
            ctx["installer_session"] = True

    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        ctx["user_id"] = getattr(user, "id", None)
        ctx["username"] = getattr(user, "username", None)
        if getattr(user, "is_platform_staff", False):
            ctx["is_platform_staff"] = True

    meta = getattr(request, "META", {}) or {}
    forwarded = meta.get("HTTP_X_FORWARDED_FOR")
    ctx["ip"] = (forwarded.split(",")[0].strip() if forwarded else meta.get("REMOTE_ADDR")) or ""
    if meta.get("HTTP_USER_AGENT"):
        ctx["ua"] = sanitize_text(meta["HTTP_USER_AGENT"], max_len=120)

    # Safe body preview (for POST/PUT/PATCH only, <= 500 chars, sensitive keys redacted)
    if getattr(request, "method", "") in {"POST", "PUT", "PATCH"}:
        try:
            body_bytes = getattr(request, "body", b"") or b""
            if body_bytes:
                raw_body = body_bytes[:2048].decode("utf-8", errors="replace")
                try:
                    parsed = json.loads(raw_body)
                    ctx["body"] = sanitize_value(parsed, max_str=140)
                except ValueError:
                    ctx["body"] = f"<non-json body ({len(body_bytes)} bytes)>"
        except Exception:
            pass
    return ctx


def drf_exception_handler(exc, context):
    """DRF exception handler that preserves standard responses and reports 500s to Telegram."""
    from rest_framework.views import exception_handler

    response = exception_handler(exc, context)
    if response is None or response.status_code >= 500:
        request = context.get("request") if isinstance(context, dict) else None
        view = context.get("view") if isinstance(context, dict) else None
        req_id = getattr(request, "request_id", None) if request is not None else None
        ctx = build_http_context(request) if request is not None else {}
        if view is not None:
            ctx["drf_view"] = type(view).__name__
        report_exception(exc, source="drf", context=ctx, request_id=req_id)
        if request is not None:
            for target in (request, getattr(request, "_request", None)):
                if target is None:
                    continue
                try:
                    setattr(target, "_error_reported", True)
                except Exception:
                    pass
    return response
