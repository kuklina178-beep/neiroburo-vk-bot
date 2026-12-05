"""Lightweight HTTP helpers supporting requests with a stdlib urllib fallback."""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

try:
    import requests  # type: ignore
    import urllib3  # type: ignore
except ImportError:  # pragma: no cover - covered in environments without requests
    requests = None
    urllib3 = None


class HttpError(RuntimeError):
    """Raised when an HTTP request fails or returns invalid JSON."""


def _clean_params(params: Optional[Dict[str, Any]]) -> Dict[str, str]:
    if not params:
        return {}
    return {str(k): str(v) for k, v in params.items() if v is not None}


def _decode_json_bytes(raw: bytes, context: str) -> Dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HttpError(f"Invalid JSON in {context}: {exc}") from exc
    if not isinstance(data, dict):
        raise HttpError(f"Expected JSON object in {context}, got {type(data).__name__}")
    return data


def get_json(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 35.0,
) -> Dict[str, Any]:
    """Perform a GET request and return the parsed JSON object."""
    cleaned = _clean_params(params)
    if requests is not None:
        try:
            resp = requests.get(url, params=cleaned, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return _decode_json_bytes(resp.content, f"GET {url}")
        except requests.RequestException as exc:
            raise HttpError(f"GET {url} failed: {exc}") from exc

    query = urllib.parse.urlencode(cleaned)
    target_url = f"{url}?{query}" if query else url
    req = urllib.request.Request(target_url, headers=headers or {}, method="GET")
    return _execute_urllib(req, timeout=timeout, context=f"GET {url}")


def _suppress_insecure_warning() -> None:
    if urllib3 is not None:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def post_form_json(
    url: str,
    data: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 20.0,
    verify_ssl: bool = True,
) -> Dict[str, Any]:
    """Perform a form-encoded POST request and return the parsed JSON object."""
    cleaned = _clean_params(data)
    if requests is not None:
        if not verify_ssl:
            _suppress_insecure_warning()
        try:
            resp = requests.post(
                url,
                data=cleaned,
                headers=headers,
                timeout=timeout,
                verify=verify_ssl,
            )
            resp.raise_for_status()
            return _decode_json_bytes(resp.content, f"POST {url}")
        except requests.RequestException as exc:
            raise HttpError(f"POST {url} failed: {exc}") from exc

    encoded = urllib.parse.urlencode(cleaned).encode("utf-8")
    req_headers = {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})}
    req = urllib.request.Request(url, data=encoded, headers=req_headers, method="POST")
    return _execute_urllib(req, timeout=timeout, context=f"POST {url}", verify_ssl=verify_ssl)


def post_json(
    url: str,
    payload: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 30.0,
    verify_ssl: bool = True,
) -> Dict[str, Any]:
    """Perform a JSON POST request and return the parsed JSON object."""
    if requests is not None:
        if not verify_ssl:
            _suppress_insecure_warning()
        try:
            resp = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=timeout,
                verify=verify_ssl,
            )
            resp.raise_for_status()
            return _decode_json_bytes(resp.content, f"POST {url}")
        except requests.RequestException as exc:
            raise HttpError(f"POST {url} failed: {exc}") from exc

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json; charset=utf-8", **(headers or {})}
    req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    return _execute_urllib(req, timeout=timeout, context=f"POST {url}", verify_ssl=verify_ssl)


def _execute_urllib(
    req: urllib.request.Request,
    timeout: float,
    context: str,
    verify_ssl: bool = True,
) -> Dict[str, Any]:
    ssl_ctx = None if verify_ssl else ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
            return _decode_json_bytes(resp.read(), context)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise HttpError(f"{context} failed with HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise HttpError(f"{context} failed: {exc.reason}") from exc
