"""HTTP 请求关联与结构化访问日志。

只记录方法、路由路径、状态码、耗时和安全 Request ID；明确不记录查询参数、
请求体、合同内容、登录口令或会话令牌，避免可观测性反过来制造隐私泄露。
"""
from __future__ import annotations

import json
import re
import uuid

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,128}$")


def resolve_request_id(raw: str | None) -> str:
    """信任合法调用方 Request ID；畸形 / 超长值一律换新，防日志注入。"""
    candidate = (raw or "").strip()
    return candidate if _REQUEST_ID_RE.fullmatch(candidate) else uuid.uuid4().hex


def access_log_line(
    *,
    request_id: str,
    method: str,
    path: str,
    status_code: int,
    duration_ms: float,
) -> str:
    return json.dumps(
        {
            "event": "http_request",
            "request_id": request_id,
            "method": method[:16],
            "path": path[:256],
            "status_code": int(status_code),
            "duration_ms": round(max(0.0, duration_ms), 1),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
