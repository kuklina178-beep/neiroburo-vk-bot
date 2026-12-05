"""VKontakte Community API and Bots Long Poll client."""

from __future__ import annotations

import json
import random
from typing import Any, Dict, List, Optional

from http_client import HttpError, get_json, post_form_json

VK_API_BASE = "https://api.vk.com/method"
MAX_VK_MESSAGE_LEN = 3800

SERVICE_BUTTONS = (
    "Фото с Дедом Морозом",
    "Чат-боты",
    "Нейро-песня",
    "Дизайн соцсетей",
    "Обучение",
)


class VKApiError(RuntimeError):
    """Raised when VK API returns an error object or invalid response."""


def _make_button(label: str, color: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "action": {
            "type": "text",
            "label": label,
            "payload": json.dumps(payload, ensure_ascii=False),
        },
        "color": color,
    }


def build_main_keyboard(one_time: bool = False) -> str:
    """Return the main reply keyboard JSON string for VK messages."""
    keyboard = {
        "one_time": one_time,
        "buttons": [
            [
                _make_button("Фото с Дедом Морозом", "primary", {"cmd": "service", "name": "Фото с Дедом Морозом"}),
            ],
            [
                _make_button("Чат-боты", "primary", {"cmd": "service", "name": "Чат-боты"}),
                _make_button("Нейро-песня", "primary", {"cmd": "service", "name": "Нейро-песня"}),
            ],
            [
                _make_button("Дизайн соцсетей", "primary", {"cmd": "service", "name": "Дизайн соцсетей"}),
                _make_button("Обучение", "primary", {"cmd": "service", "name": "Обучение"}),
            ],
            [
                _make_button("Позвать специалиста", "positive", {"cmd": "handoff"}),
                _make_button("Начать заново", "secondary", {"cmd": "reset"}),
            ],
        ],
    }
    return json.dumps(keyboard, ensure_ascii=False)


def split_message_chunks(text: str, limit: int = MAX_VK_MESSAGE_LEN) -> List[str]:
    """Split long text into VK-safe chunks trying to break on newlines or spaces."""
    cleaned = text.strip()
    if not cleaned:
        return [""]
    if len(cleaned) <= limit:
        return [cleaned]

    chunks: List[str] = []
    remaining = cleaned
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit)
        if split_at < limit // 2:
            split_at = remaining.rfind(" ", 0, limit)
        if split_at <= 0:
            split_at = limit
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


class VKClient:
    """Minimal synchronous client for VK Community API and Long Poll."""

    def __init__(self, token: str, group_id: int, api_version: str = "5.199") -> None:
        self.token = token
        self.group_id = group_id
        self.api_version = api_version

    def _call(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 20.0) -> Any:
        payload: Dict[str, Any] = {
            "access_token": self.token,
            "v": self.api_version,
            **(params or {}),
        }
        try:
            data = post_form_json(f"{VK_API_BASE}/{method}", data=payload, timeout=timeout)
        except HttpError as exc:
            raise VKApiError(str(exc)) from exc

        if "error" in data:
            err = data["error"]
            raise VKApiError(f"VK API {method} error {err.get('error_code')}: {err.get('error_msg')}")
        if "response" not in data:
            raise VKApiError(f"VK API {method} returned no 'response' field")
        return data["response"]

    def send_message(self, peer_id: int, text: str, keyboard: Optional[str] = None) -> int:
        """Send text (splitting if needed) to a VK peer_id and return the last message id."""
        chunks = split_message_chunks(text)
        last_id = 0
        for idx, chunk in enumerate(chunks):
            params: Dict[str, Any] = {
                "peer_id": peer_id,
                "message": chunk,
                "random_id": random.randint(1, 2_147_483_647),
            }
            if keyboard and idx == len(chunks) - 1:
                params["keyboard"] = keyboard
            result = self._call("messages.send", params=params)
            if isinstance(result, int):
                last_id = result
        return last_id

    def get_user_info(self, user_id: int) -> Dict[str, Any]:
        """Fetch basic user profile info, returning {} if unavailable."""
        try:
            response = self._call("users.get", params={"user_ids": user_id})
            if isinstance(response, list) and response:
                return dict(response[0])
        except VKApiError:
            return {}
        return {}

    def get_long_poll_server(self) -> Dict[str, Any]:
        """Request Bots Long Poll connection credentials for the community."""
        response = self._call("groups.getLongPollServer", params={"group_id": self.group_id})
        if not isinstance(response, dict):
            raise VKApiError("Unexpected getLongPollServer response")
        return response

    def poll_long_poll(self, server: str, key: str, ts: str, wait: int = 25) -> Dict[str, Any]:
        """Poll the VK Bots Long Poll server for new events."""
        try:
            return get_json(
                server,
                params={"act": "a_check", "key": key, "ts": ts, "wait": wait},
                timeout=float(wait) + 10.0,
            )
        except HttpError as exc:
            raise VKApiError(f"Long Poll failed: {exc}") from exc
