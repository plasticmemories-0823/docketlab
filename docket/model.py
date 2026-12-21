"""A loopback-only OpenAI-compatible text client with per-request accounting."""

from __future__ import annotations

import http.client
import json
from urllib.parse import urlsplit

from bridge.contract import Task


class ContextFull(RuntimeError):
    pass


def complete(task: Task, messages: list[dict], budget: int, timeout: float) -> str:
    endpoint = urlsplit(task.api_base)
    if (
        endpoint.scheme != "http"
        or endpoint.hostname not in {"127.0.0.1", "::1", "localhost"}
        or not endpoint.port
        or endpoint.path.rstrip("/") != "/v1"
        or endpoint.username is not None
        or endpoint.password is not None
        or endpoint.fragment
        or endpoint.query
    ):
        raise ValueError("Expected a loopback /v1 endpoint")
    payload = {
        "model": task.model_id,
        "messages": messages,
        "temperature": 0.0,
        "max_tokens": budget,
        "stream": False,
        "seed": 73,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    # HTTPConnection ignores system proxies. Never follow redirects or load
    # API credentials from the environment.
    conn = http.client.HTTPConnection(endpoint.hostname, endpoint.port, timeout=timeout)
    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(payload, ensure_ascii=False).encode("utf8"),
            {"Content-Type": "application/json", "Accept": "application/json"},
        )
        res = conn.getresponse()
        data = res.read(2_000_001)
        if res.status == 400 and b"context" in data.lower():
            raise ContextFull("The server rejected the context length")
        if res.status != 200 or len(data) > 2_000_000:
            raise RuntimeError(
                f"Local model returned HTTP {res.status} or an oversized response"
            )
        obj = json.loads(data)
        usage = obj["usage"]
        task.record(usage["prompt_tokens"], usage["completion_tokens"])
        content = obj["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise TypeError("Missing model output")
        return content.strip()
    finally:
        conn.close()
